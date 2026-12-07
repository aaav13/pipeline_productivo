"""Banco de pruebas que respeta la consigna: SOLO meses de 2019.

Por que existe este archivo
---------------------------
Los experimentos de `docs/hallazgos.md` §3, §4 y §5 puntuaron meses de 2020.
La consigna reserva 2020 para la corrida en vivo: las estrategias y los
modelos se definen con 201901-201912 y nada mas. Este modulo es el piso comun
para rehacerlos sin salirse de ahi, y para que la busqueda de Optuna corra
sobre el mismo esquema.

El limite que no es obvio
-------------------------
`clase_ternaria` no se observa, se deduce de la presencia: un cliente es
BAJA+2 en el mes m si esta en m, esta en m+1 y no esta en m+2. Entonces la
etiqueta de 201911 necesita 202001, y la de 201912 necesita 202002. **Las dos
estan contaminadas** aunque el mes en si sea de 2019, y el parquet de features
las trae calculadas igual porque se armo con el panel completo.

El ultimo mes con etiqueta legitima es **201910**. `verificar()` lo hace
cumplir: si un experimento pide entrenar o puntuar mas alla, se corta.

El esquema
----------
Walk-forward igual al de produccion (`config.VENTANA_TRAIN = (5, 4, 3)`):

    puntua 201906  entrena [201901, 201902, 201903]
    puntua 201907  entrena [201902, 201903, 201904]
    puntua 201908  entrena [201903, 201904, 201905]
    puntua 201909  entrena [201904, 201905, 201906]
    puntua 201910  entrena [201905, 201906, 201907]

Cinco meses de evaluacion, que son pocos: es el precio de hacerlo bien. Y
201901 arrastra el 61% de sus variables en nulo porque no tiene pasado del
cual sacar lags (de 201903 en adelante se estabiliza en ~16%). Por eso los
experimentos que necesitan la medicion mas limpia usan `MESES_SCORE_CORTO`.
"""
import os
import time

import numpy as np
import pandas as pd
import lightgbm as lgb

FEATS = "/home/ds/datasets/features_201901_202006.parquet"
CACHE = "/home/ds/modelo/lab2019"

# --- negocio (competencia 02) ---
GANANCIA_ACIERTO = 1_072_500
COSTO_ESTIMULO = 27_500
EQUILIBRIO = COSTO_ESTIMULO / (GANANCIA_ACIERTO + COSTO_ESTIMULO)     # 0,025
RETENCION = 0.2

# --- el esquema ---
ULTIMO_MES_ETIQUETABLE = 201910
MESES_SCORE = [201906, 201907, 201908, 201909, 201910]
MESES_SCORE_CORTO = [201908, 201909, 201910]      # los de historia completa
VENTANA = (5, 4, 3)

SEMILLAS = (800011, 800029, 800053, 800077, 800101)
RONDAS = 500
PARAMS = dict(objective="binary", learning_rate=0.027, num_leaves=31,
              min_data_in_leaf=200, feature_fraction=0.5, max_bin=255,
              verbosity=-1, num_threads=8)
FUERA = ("clase_ternaria", "numero_de_cliente", "mes_idx", "foto_mes")


# ------------------------------------------------------------------ el candado
CANDADO = f"{CACHE}/EN_USO"


def tomar_la_vm(nombre: str, forzar: bool = False):
    """Un trabajo pesado a la vez. Somos tres y la VM es una sola.

    Esto no es prolijidad: lo medimos. Con Optuna y los experimentos corriendo
    juntos, la carga llego a 14,6 sobre 8 nucleos y UN entrenamiento paso de
    28 s a 688 s. Veinticuatro veces mas lento, no dos: entre el doble de
    hilos y la memoria, los dos procesos se arruinan mutuamente. Es mas rapido
    correr uno y despues el otro.

    Con --forzar se puede igual, por si el candado quedo viejo.
    """
    os.makedirs(CACHE, exist_ok=True)
    if os.path.exists(CANDADO):
        try:
            pid, quien = open(CANDADO).read().split(None, 1)
            os.kill(int(pid), 0)                      # ¿sigue vivo?
            vivo = True
        except (ValueError, ProcessLookupError, PermissionError, OSError):
            vivo, quien = False, "?"
        if vivo and not forzar:
            raise SystemExit(
                f"La VM esta ocupada con: {quien.strip()} (pid {pid}).\n"
                f"Correr dos trabajos pesados a la vez los hace ~24 veces mas lentos\n"
                f"a los dos. Espera a que termine, o pasa --forzar si el candado quedo viejo.")
        if not vivo:
            print(f"(habia un candado viejo de '{quien.strip()}', lo piso)", flush=True)
    with open(CANDADO, "w") as f:
        f.write(f"{os.getpid()} {nombre}")
    import atexit
    atexit.register(lambda: os.path.exists(CANDADO) and os.remove(CANDADO))


# ------------------------------------------------------------------ calendario
def menos(mes: int, k: int) -> int:
    i = (mes // 100) * 12 + (mes % 100) - 1 - k
    return (i // 12) * 100 + (i % 12) + 1


def ventana_de(mes: int) -> list:
    """Los tres meses con los que se entrena para puntuar `mes`."""
    return sorted(menos(mes, k) for k in VENTANA)


def verificar(*grupos):
    """Corta si algun mes pedido tiene etiqueta que depende de 2020."""
    malos = sorted({m for g in grupos for m in g if m > ULTIMO_MES_ETIQUETABLE})
    if malos:
        raise SystemExit(
            f"ALTO: {malos} tienen etiqueta que se dedujo con meses de 2020.\n"
            f"La consigna permite definir modelos solo con 2019, y la etiqueta de\n"
            f"201911 necesita 202001. El ultimo mes usable es {ULTIMO_MES_ETIQUETABLE}.")


def esquema(meses_score=None) -> list:
    """[(mes_a_puntuar, [meses_de_entrenamiento]), ...] ya verificado."""
    meses_score = meses_score or MESES_SCORE
    pares = [(m, ventana_de(m)) for m in meses_score]
    verificar(meses_score, *[v for _, v in pares])
    return pares


# ------------------------------------------------------------------ mecanica
def sorteo(cli, mes_i, semilla) -> np.ndarray:
    """Un numero en [0,1) por (cliente, mes, semilla). El mismo que produccion.

    Clave: no depende de la posicion de la fila ni de cuantos meses se
    cargaron. Dos corridas que cargan distintos meses tienen que ver
    exactamente los mismos negativos, y asi es.
    """
    u64 = np.uint64
    with np.errstate(over="ignore"):
        x = (cli.astype(u64) * u64(0x9E3779B97F4A7C15)
             ^ (mes_i.astype(u64) + u64(0x165667B19E3779F9))
             ^ (u64(int(semilla)) * u64(0xD6E8FEB86659FD93)))
        x ^= x >> u64(33); x *= u64(0xFF51AFD7ED558CCD)
        x ^= x >> u64(33); x *= u64(0xC4CEB9FE1A85EC53)
        x ^= x >> u64(33)
    return (x >> u64(11)).astype(np.float64) / float(1 << 53)


def desinflar(p, s=RETENCION):
    """Deshace el undersampling: odds_real = s * odds_muestra."""
    p = np.clip(np.asarray(p, dtype="float64"), 1e-12, 1 - 1e-12)
    odds = s * p / (1.0 - p)
    return odds / (1.0 + odds)


def ganancia(clase, enviar) -> float:
    paga = np.asarray(clase) == "BAJA+2"
    e = np.asarray(enviar).astype(bool)
    return float(GANANCIA_ACIERTO * (e & paga).sum() - COSTO_ESTIMULO * (e & ~paga).sum())


def techo_perfecto(clase) -> float:
    """Lo que ganaria un oraculo: manda a todos los BAJA+2 y a nadie mas.

    Es inalcanzable por definicion y sirve de escala absoluta, no de objetivo.
    No es el techo que usaban los experimentos viejos: ojo al comparar.
    """
    return float(GANANCIA_ACIERTO * (np.asarray(clase) == "BAJA+2").sum())


def techo_modelo(clase, prob) -> float:
    """Lo mejor que se podia sacar de ESTE modelo, con el k perfecto del mes.

    Es el techo que importa para juzgar la REGLA DE CORTE: separa "el modelo
    ordena mal" de "cortamos en el lugar equivocado". Es el que usaban los
    experimentos de hallazgos.md, asi que es el comparable.
    """
    return float(curva(clase, prob)[1].max())


techo = techo_perfecto        # nombre viejo, para no romper lo que ya lo usa


def curva(clase, prob, pasos=400):
    """Ganancia acumulada ordenando por probabilidad: sirve para el k optimo."""
    orden = np.argsort(-np.asarray(prob), kind="stable")
    paga = np.asarray(clase)[orden] == "BAJA+2"
    acum = np.cumsum(np.where(paga, GANANCIA_ACIERTO, -COSTO_ESTIMULO))
    ks = np.unique(np.linspace(1, len(acum), pasos).astype(int)) - 1
    return ks + 1, acum[ks]


# ------------------------------------------------------------------ datos
_cols_modelo = None


def columnas(subset=None) -> list:
    """Las columnas de modelo; con `subset`, solo esas (y en ese orden)."""
    global _cols_modelo
    if _cols_modelo is None:
        cabecera = pd.read_parquet(FEATS, filters=[("foto_mes", "==", 201909)],
                                   columns=None).head(0)
        _cols_modelo = [c for c in cabecera.columns if c not in FUERA]
    if subset is None:
        return list(_cols_modelo)
    falta = [c for c in subset if c not in set(_cols_modelo)]
    if falta:
        raise SystemExit(f"columnas que no existen en el parquet: {falta[:5]}")
    return list(subset)


def cargar(meses, cols=None) -> pd.DataFrame:
    """Lee solo los meses y columnas que hacen falta. Leer de mas cuesta minutos."""
    pedidas = None if cols is None else list(dict.fromkeys(
        list(cols) + ["clase_ternaria", "numero_de_cliente", "mes_idx", "foto_mes"]))
    return pd.read_parquet(FEATS, filters=[("foto_mes", "in", sorted(set(meses)))],
                           columns=pedidas).reset_index(drop=True)


# ------------------------------------------------------------------ entrenar
def entrenar_boosters(df, meses_train, cols, params=None, rondas=RONDAS,
                      semillas=SEMILLAS, verboso=False):
    """Entrena un modelo por semilla. Devuelve la lista de boosters.

    Esta separado de la prediccion a proposito: un modelo estatico se entrena
    UNA vez y se usa para puntuar muchos meses. Entrenarlo cinco veces para
    puntuar cinco meses seria tirar veinte minutos de VM por corrida.
    """
    verificar(meses_train)
    params = {**PARAMS, **(params or {})}
    es_train = df.foto_mes.isin(meses_train).to_numpy()
    y = (df.clase_ternaria.to_numpy() == "BAJA+2")      # BAJA+1 no paga: es negativo
    cli, mes_i = df.numero_de_cliente.to_numpy(), df.mes_idx.to_numpy()

    out = []
    for s in semillas:
        t = time.time()
        keep = es_train & (y | (sorteo(cli, mes_i, s) < RETENCION))
        out.append(lgb.train({**params, "seed": int(s)},
                             lgb.Dataset(df.loc[keep, cols], label=y[keep].astype(int)),
                             num_boost_round=rondas))
        if verboso:
            print(f"    semilla {s}  {time.time()-t:.0f}s "
                  f"({keep.sum()} filas, {y[keep].sum()} positivos)", flush=True)
    return out


def predecir(boosters, df, cols, mask=None):
    """Promedia las semillas y desinfla. Devuelve la probabilidad real de BAJA+2."""
    x = df[cols] if mask is None else df.loc[mask, cols]
    return desinflar(np.mean([b.predict(x) for b in boosters], axis=0))


def entrenar_y_puntuar(meses_train, mes_score, cols=None, params=None,
                       rondas=RONDAS, semillas=SEMILLAS, etiqueta=None, df=None):
    """Entrena con `meses_train`, promedia semillas y puntua `mes_score`.

    Devuelve (clase_del_mes, probabilidad_desinflada). Con `etiqueta`, cachea
    la prediccion CRUDA de cada semilla por separado: asi una corrida cortada
    a la mitad retoma sin repetir las semillas que ya hizo, y dos experimentos
    distintos que necesitan el mismo modelo lo entrenan una sola vez.
    """
    verificar(meses_train, [mes_score])
    cols = columnas(cols)
    params = {**PARAMS, **(params or {})}
    if df is None:
        df = cargar(sorted(set(meses_train) | {mes_score}), cols)
    es_train = df.foto_mes.isin(meses_train).to_numpy()
    es_score = (df.foto_mes == mes_score).to_numpy()
    clase = df.clase_ternaria.to_numpy()
    y = (clase == "BAJA+2")                 # BAJA+1 no paga: es negativo
    cli, mes_i = df.numero_de_cliente.to_numpy(), df.mes_idx.to_numpy()

    ps = []
    for s in semillas:
        ruta = f"{CACHE}/{etiqueta}_{s}.npy" if etiqueta else None
        if ruta and os.path.exists(ruta):
            ps.append(np.load(ruta))
            continue
        t = time.time()
        keep = es_train & (y | (sorteo(cli, mes_i, s) < RETENCION))
        m = lgb.train({**params, "seed": int(s)},
                      lgb.Dataset(df.loc[keep, cols], label=y[keep].astype(int)),
                      num_boost_round=rondas)
        p = m.predict(df.loc[es_score, cols]).astype("float32")
        if ruta:
            os.makedirs(CACHE, exist_ok=True)
            np.save(ruta, p)
        ps.append(p)
        if etiqueta:
            print(f"    {etiqueta} semilla {s}  {time.time()-t:.0f}s "
                  f"({keep.sum()} filas, {y[keep].sum()} positivos)", flush=True)
    return clase[es_score], desinflar(np.mean(ps, axis=0))


def ganancia_del_esquema(meses_score=None, cols=None, params=None, rondas=RONDAS,
                         semillas=SEMILLAS, etiqueta=None, detalle=False, df=None):
    """Corre el walk-forward entero y suma la ganancia al umbral deducido.

    Esta es la metrica con la que se compara todo: plata, no AUC.
    """
    filas, total = [], 0.0
    for mes, train in esquema(meses_score):
        clase, prob = entrenar_y_puntuar(
            train, mes, cols=cols, params=params, rondas=rondas, semillas=semillas,
            etiqueta=f"{etiqueta}_{mes}" if etiqueta else None, df=df)
        env = prob > EQUILIBRIO
        g = ganancia(clase, env)
        total += g
        filas.append(dict(mes=mes, enviados=int(env.sum()),
                          baja2=int((clase == "BAJA+2").sum()),
                          aciertos=int((env & (clase == "BAJA+2")).sum()),
                          ganancia=g, techo=techo_modelo(clase, prob),
                          techo_perfecto=techo_perfecto(clase)))
    return (total, pd.DataFrame(filas)) if detalle else total
