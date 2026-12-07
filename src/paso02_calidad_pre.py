"""Paso 02 · Calidad sobre el archivo crudo.

Revisa el mes que acaba de entrar ANTES de gastar tiempo en construir
variables. La idea es simple: si el archivo esta roto, conviene enterarse en
el segundo 2 y no en el minuto 6.

Que corta la corrida (ErrorBloqueante):
  - el archivo no tiene filas
  - falta numero_de_cliente o foto_mes (sin eso no hay pipeline)
  - el foto_mes de adentro no es el mes del nombre del archivo
  - faltan columnas que si estaban el mes pasado
  - hay numero_de_cliente repetido (no se puede recomendar dos veces al mismo)
  - viene una columna de clase (el input no puede traerla)

Que solo avisa (alerta, la corrida sigue):
  - aparecieron columnas nuevas
  - la cantidad de clientes cambio mucho contra el mes anterior
  - una columna paso a estar mucho mas vacia que el mes pasado
  - hay infinitos

La diferencia no es cosmetica: cortar es caro, y una alerta que nadie mira es
inutil. Corta solo lo que hace imposible producir una recomendacion correcta.

Owner: (completar)
"""
import logging

import duckdb
import numpy as np
import pandas as pd

from . import config

log = logging.getLogger("pipeline")

SALTO_FILAS = 0.15        # +-15% de clientes contra el mes anterior
SALTO_MISSING = 0.20      # una columna que se vacia 20 puntos mas que el mes pasado


def _guardar(periodo, chequeos):
    config.DB.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(config.DB))
    con.sql("CREATE TABLE IF NOT EXISTS calidad ("
            "periodo INTEGER, paso VARCHAR, chequeo VARCHAR, valor DOUBLE, detalle VARCHAR)")
    con.sql(f"DELETE FROM calidad WHERE periodo = {periodo} AND paso = '02_pre'")
    df = pd.DataFrame(chequeos)
    if not df.empty:
        con.sql("INSERT INTO calidad SELECT * FROM df")
    con.close()


def run(ctx: config.Contexto) -> None:
    actual = pd.read_parquet(ctx.archivo_historia)
    chequeos = [{"periodo": ctx.periodo, "paso": "02_pre", "chequeo": "filas",
                 "valor": float(len(actual)), "detalle": ""}]

    if actual.empty:
        raise config.ErrorBloqueante(f"{ctx.archivo_input.name} no tiene ni una fila.")

    clase = [c for c in actual.columns if "clase" in c.lower() or "target" in c.lower()]
    if clase:
        raise config.ErrorBloqueante(
            f"El input trae columnas de clase {clase}. La consigna dice que viene sin clase: "
            f"si entra, el modelo estaria mirando la respuesta.")

    # Las dos columnas sin las cuales no hay pipeline. Se chequean ANTES que nada
    # porque todo lo que sigue las usa por nombre: sin esto, un csv con el
    # separador equivocado (que duckdb lee como UNA sola columna) salia por un
    # AttributeError pelado en vez de decir que falta numero_de_cliente.
    faltan_clave = [c for c in ("numero_de_cliente", "foto_mes") if c not in actual.columns]
    if faltan_clave:
        raise config.ErrorBloqueante(
            f"Al archivo le faltan columnas que no son opcionales: {faltan_clave}. "
            f"Trae {len(actual.columns)} columnas y la primera es '{actual.columns[0]}'. "
            f"Si trae una sola, el csv no esta separado por comas.")

    # El nombre del archivo y lo que el archivo dice ser tienen que coincidir.
    # Si no, el FE arma el panel igual y recien falla 35 s despues, en paso03.
    try:
        meses_adentro = sorted(int(m) for m in actual.foto_mes.dropna().unique())
    except (TypeError, ValueError):
        crudos = sorted(map(str, actual.foto_mes.dropna().unique()))[:5]
        raise config.ErrorBloqueante(
            f"La columna foto_mes no trae numeros yyyymm sino {crudos}. "
            f"Se espera 202007, no '2020-07' ni 'jul-2020'.") from None
    if meses_adentro != [ctx.periodo]:
        raise config.ErrorBloqueante(
            f"El archivo se llama {ctx.periodo}.csv pero su columna foto_mes dice "
            f"{meses_adentro[:5]}. Se procesa un mes por archivo, y tiene que ser el del nombre.")

    repetidos = int(actual.numero_de_cliente.duplicated().sum())
    chequeos.append({"periodo": ctx.periodo, "paso": "02_pre", "chequeo": "clientes_repetidos",
                     "valor": float(repetidos), "detalle": ""})
    if repetidos:
        raise config.ErrorBloqueante(
            f"Hay {repetidos} numero_de_cliente repetidos: no se puede entregar una sola "
            f"recomendacion por cliente.")

    anterior_arch = config.HISTORIA / f"{config.mes_anterior(ctx.periodo)}.parquet"
    if not anterior_arch.exists():
        log.info("Calidad pre: no hay mes anterior, se chequea solo el mes suelto.")
        _guardar(ctx.periodo, chequeos)
        return

    anterior = pd.read_parquet(anterior_arch)

    faltan = [c for c in anterior.columns if c not in actual.columns]
    nuevas = [c for c in actual.columns if c not in anterior.columns]
    chequeos.append({"periodo": ctx.periodo, "paso": "02_pre", "chequeo": "columnas_faltantes",
                     "valor": float(len(faltan)), "detalle": ", ".join(faltan[:10])})
    if faltan:
        raise config.ErrorBloqueante(
            f"Faltan {len(faltan)} columnas que si estaban en "
            f"{config.mes_anterior(ctx.periodo)}: {faltan[:10]}")
    if nuevas:
        ctx.alertas.append(f"Columnas nuevas que no estaban el mes pasado: {nuevas[:10]}")

    salto = len(actual) / max(1, len(anterior)) - 1
    if abs(salto) > SALTO_FILAS:
        ctx.alertas.append(f"La cantidad de clientes cambio {salto:+.0%} contra "
                           f"{config.mes_anterior(ctx.periodo)} ({len(anterior):,} -> {len(actual):,}).")

    # columnas que se vaciaron de golpe: sintoma tipico de un archivo mal armado
    comunes = [c for c in actual.columns if c in anterior.columns]
    na_hoy = actual[comunes].isna().mean()
    na_ayer = anterior[comunes].isna().mean()
    empeoraron = (na_hoy - na_ayer).sort_values(ascending=False)
    empeoraron = empeoraron[empeoraron > SALTO_MISSING]
    for col, d in empeoraron.head(10).items():
        ctx.alertas.append(f"'{col}' paso de {na_ayer[col]:.0%} a {na_hoy[col]:.0%} de vacios "
                           f"(+{d:.0%}).")
    chequeos.append({"periodo": ctx.periodo, "paso": "02_pre", "chequeo": "columnas_mas_vacias",
                     "valor": float(len(empeoraron)), "detalle": ", ".join(map(str, empeoraron.index[:10]))})

    num = actual.select_dtypes(include=[np.number])
    infinitos = int(np.isinf(num.to_numpy(dtype="float64", na_value=0.0)).sum())
    chequeos.append({"periodo": ctx.periodo, "paso": "02_pre", "chequeo": "infinitos",
                     "valor": float(infinitos), "detalle": ""})
    if infinitos:
        ctx.alertas.append(f"Hay {infinitos} valores infinitos en columnas numericas.")

    _guardar(ctx.periodo, chequeos)
    log.info("Calidad pre: %d filas, %d columnas, %d alertas",
             len(actual), len(actual.columns), len(ctx.alertas))
