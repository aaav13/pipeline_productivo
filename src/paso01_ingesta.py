"""Paso 01 · Ingesta.

- Valida que el período tenga formato yyyymm y que exista input/<yyyymm>.csv.
- Frena si el mes ya fue procesado (cada archivo se procesa una sola vez).
- Frena si falta el mes anterior en la historia (no se puede calcular el FE).
- Convierte el csv a parquet en datos/historia/, con tipos fijos.

Los tipos NO se adivinan del csv: los ids van a BIGINT y todo lo demás a DOUBLE,
con TRY_CAST. Si la cátedra mete texto en una columna numérica ('abc', '1.234,5'),
adivinar convertiría la columna entera en texto y el FE fallaría minutos después;
con TRY_CAST el valor roto queda NULL y la corrida sigue, con una alerta que dice
qué columna y cuántos valores. Así el mes nuevo queda con los mismos tipos que la
historia de 2019.

Lo que sí corta: un numero_de_cliente o foto_mes que no es número (sin ids no hay
recomendación) y un archivo que no se puede leer. Las columnas de clase pasan sin
tocar, para que paso02 las vea y corte.

Owner: (completar)
"""
import logging

import duckdb

from . import config

log = logging.getLogger("pipeline")

CLAVES = ("numero_de_cliente", "foto_mes")
NULOS = ["", "NA", "NULL", "null", "None"]   # vacíos legítimos: no cuentan como rotos


def _es_clase(c: str) -> bool:
    return "clase" in c.lower() or "target" in c.lower()


def _q(c: str) -> str:
    return '"' + c.replace('"', '""') + '"'


def _tipo(c: str) -> str:
    return "BIGINT" if c in CLAVES else "DOUBLE"


def run(ctx: config.Contexto) -> None:
    p = ctx.periodo
    anio, mes = divmod(p, 100)
    if not (2019 <= anio <= 2030 and 1 <= mes <= 12):
        raise config.ErrorBloqueante(f"Período inválido: {p}. Formato esperado yyyymm.")

    if not ctx.archivo_input.exists():
        raise config.ErrorBloqueante(f"No existe {ctx.archivo_input}. ¿Se copió a input/?")

    if (config.BACKUP / ctx.archivo_input.name).exists() or ctx.archivo_historia.exists():
        raise config.ErrorBloqueante(f"{p} ya fue procesado. Cada archivo se procesa una sola vez.")

    if p != config.PRIMER_PERIODO:
        anterior = config.mes_anterior(p)
        if not (config.HISTORIA / f"{anterior}.parquet").exists():
            raise config.ErrorBloqueante(
                f"Falta {anterior} en la historia: no se puede procesar {p} sin el mes anterior."
            )

    con = duckdb.connect()
    try:
        con.sql(f"CREATE TABLE crudo AS SELECT * FROM read_csv('{ctx.archivo_input.as_posix()}', "
                f"header=true, sep=',', all_varchar=true, nullstr={NULOS})")
    except duckdb.Error as e:
        raise config.ErrorBloqueante(
            f"No se pudo leer {ctx.archivo_input.name} como csv separado por comas: {e}") from None
    cols = [r[0] for r in con.sql("DESCRIBE crudo").fetchall()]
    convertir = [c for c in cols if not _es_clase(c)]

    # Cuántos valores no vacíos no se pudieron convertir, por columna (una sola pasada).
    rotos = {}
    if convertir:
        conteo = ", ".join(f"count(*) FILTER (WHERE {_q(c)} IS NOT NULL AND "
                           f"TRY_CAST({_q(c)} AS {_tipo(c)}) IS NULL)" for c in convertir)
        fila = con.sql(f"SELECT {conteo} FROM crudo").fetchall()[0]
        rotos = {c: n for c, n in zip(convertir, fila) if n}

    for c in CLAVES:
        if c in rotos:
            ej = [r[0] for r in con.sql(
                f"SELECT DISTINCT {_q(c)} FROM crudo WHERE {_q(c)} IS NOT NULL AND "
                f"TRY_CAST({_q(c)} AS BIGINT) IS NULL LIMIT 3").fetchall()]
            raise config.ErrorBloqueante(
                f"{c} trae {rotos[c]} valores que no son números enteros (ej: {ej}). "
                f"Sin {c} no se puede armar la recomendación.")

    for c, n in sorted(rotos.items(), key=lambda x: -x[1])[:10]:
        ej = con.sql(f"SELECT {_q(c)} FROM crudo WHERE {_q(c)} IS NOT NULL AND "
                     f"TRY_CAST({_q(c)} AS DOUBLE) IS NULL LIMIT 1").fetchall()[0][0]
        ctx.alertas.append(f"'{c}': {n} valores no numéricos quedaron vacíos (ej: '{ej}').")
    if len(rotos) > 10:
        ctx.alertas.append(f"... y {len(rotos) - 10} columnas más con valores no numéricos.")
    ctx.resumen["valores_no_numericos"] = int(sum(rotos.values()))

    seleccion = ", ".join(_q(c) if _es_clase(c) else f"TRY_CAST({_q(c)} AS {_tipo(c)}) AS {_q(c)}"
                          for c in cols)
    config.HISTORIA.mkdir(parents=True, exist_ok=True)
    con.sql(f"COPY (SELECT {seleccion} FROM crudo) TO '{ctx.archivo_historia.as_posix()}' (FORMAT parquet)")
    con.close()
    log.info("Ingesta: %s → %s (%d columnas, %d con valores no numéricos)",
             ctx.archivo_input.name, ctx.archivo_historia.name, len(cols), len(rotos))
