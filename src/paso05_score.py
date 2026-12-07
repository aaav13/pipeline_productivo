"""Paso 05 · Score.

Corre dos estrategias y entrega UNA sola recomendacion por cliente.

  E1_reentrena  Se reentrena todos los meses con los 3 ultimos meses
                ETIQUETADOS ([M-5, M-4, M-3]) y corta donde la consigna dice
                que deja de pagar: P(BAJA+2) > 2,5%. No hay nada que tunear.

  E2_estatico   Un unico modelo entrenado en 201907-201909, congelado, con un
                top-k fijo elegido en 201910. Se entrena una sola vez y queda
                en modelos/. Es el retador, y sabemos por que pierde: sus
                probabilidades se pudren con el tiempo (docs/hallazgos.md §4).

La clase NUNCA viene en el input. Se deriva mirando la historia: un cliente es
BAJA+2 en el mes m si esta en m, esta en m+1 y ya no esta en m+2. Por eso el
mes mas nuevo que se puede entrenar es M-3.

Las probabilidades se desinflan antes de compararlas contra el umbral: el
undersampling tira el 80% de los negativos y eso infla las probabilidades unas
5 veces. Sin desinflar, el umbral manda 39.000 clientes en vez de 4.800.

Owner: (completar)
"""
import json
import logging

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

from . import config, fe

log = logging.getLogger("pipeline")

E1, E2 = "E1_reentrena", "E2_estatico"
E2_DIR = config.MODELOS / "e2_estatico"
E2_TRAIN, E2_VALID = [201907, 201908, 201909], 201910


# --------------------------------------------------------------- clase y ganancia

def _clientes(mes: int) -> set:
    arch = config.HISTORIA / f"{mes}.parquet"
    if not arch.exists():
        return None
    return set(pd.read_parquet(arch, columns=["numero_de_cliente"]).numero_de_cliente)


def baja2(feats: pd.DataFrame, meses: list) -> np.ndarray:
    """True donde el cliente es BAJA+2: esta en m, esta en m+1, no esta en m+2."""
    y = np.zeros(len(feats), dtype=bool)
    for m in meses:
        en1, en2 = _clientes(config.menos(m, -1)), _clientes(config.menos(m, -2))
        if en1 is None or en2 is None:
            raise config.ErrorBloqueante(
                f"Para etiquetar {m} hacen falta {config.menos(m, -1)} y {config.menos(m, -2)} "
                f"en la historia, y no estan.")
        fila = (feats.foto_mes == m).to_numpy()
        cli = feats.numero_de_cliente.to_numpy()
        y |= fila & np.isin(cli, list(en1)) & ~np.isin(cli, list(en2))
    return y


def desinflar(p, s=config.RETENCION):
    p = np.clip(np.asarray(p, dtype="float64"), 1e-12, 1 - 1e-12)
    odds = s * p / (1.0 - p)
    return odds / (1.0 + odds)


def ganancia_esperada(prob, enviar) -> float:
    p = np.asarray(prob)[np.asarray(enviar).astype(bool)]
    return float((p * config.GANANCIA_ACIERTO - (1 - p) * config.COSTO_ESTIMULO).sum())


# --------------------------------------------------------------- entrenamiento

def sorteo(cli, mes_i, semilla) -> np.ndarray:
    """Un numero en [0,1) por (cliente, mes, semilla), sin mirar las otras filas.

    Tiene que salir del contenido de la fila y no de su posicion. Si depende de
    la posicion, dos corridas que cargaron distintos meses undersamplean
    negativos distintos y dejan de ser comparables: nos paso, y lo cazo el
    control de tools/ventana_corrida.py (docs/hallazgos.md §3).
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


def _entrenar(feats, meses_train, cols, semillas):
    y = baja2(feats, meses_train)
    es_train = feats.foto_mes.isin(meses_train).to_numpy()
    cli = feats.numero_de_cliente.to_numpy()
    mes_i = feats.mes_idx.to_numpy()
    modelos = []
    for s in semillas:
        keep = es_train & (y | (sorteo(cli, mes_i, s) < config.RETENCION))
        modelos.append(lgb.train({**config.PARAMS_LGB, "seed": int(s)},
                                 lgb.Dataset(feats.loc[keep, cols], label=y[keep].astype(int)),
                                 num_boost_round=config.RONDAS))
    return modelos


def _predecir(modelos, X) -> np.ndarray:
    return desinflar(np.mean([m.predict(X) for m in modelos], axis=0))


def _curva_k(y, prob):
    orden = np.argsort(-prob, kind="stable")
    acum = np.cumsum(np.where(y[orden], config.GANANCIA_ACIERTO, -config.COSTO_ESTIMULO))
    return int(np.argmax(acum)) + 1


def _cargar_o_entrenar_e2(feats, cols):
    """El estatico se entrena una sola vez y queda guardado."""
    meta = E2_DIR / "meta.json"
    if meta.exists():
        info = json.loads(meta.read_text())
        modelos = [lgb.Booster(model_file=str(E2_DIR / f"{s}.txt")) for s in info["semillas"]]
        return modelos, info["k"], info["cols"]

    log.info("E2: no existe todavia, se entrena una sola vez con %s", E2_TRAIN)
    if not set(E2_TRAIN + [E2_VALID]).issubset(set(feats.foto_mes.unique())):
        raise config.ErrorBloqueante(
            f"Para entrenar E2 hacen falta {E2_TRAIN} y {E2_VALID} en la ventana del FE. "
            f"Entrenalo una vez corriendo un mes temprano, o con tools/sembrar_historia.py.")

    modelos = _entrenar(feats, E2_TRAIN, cols, config.SEMILLAS)
    val = (feats.foto_mes == E2_VALID).to_numpy()
    k = _curva_k(baja2(feats, [E2_VALID])[val], _predecir(modelos, feats.loc[val, cols]))

    E2_DIR.mkdir(parents=True, exist_ok=True)
    for s, m in zip(config.SEMILLAS, modelos):
        m.save_model(str(E2_DIR / f"{s}.txt"))
    meta.write_text(json.dumps({"semillas": list(config.SEMILLAS), "k": k, "cols": cols,
                                "train": E2_TRAIN, "valid": E2_VALID}, indent=1))
    log.info("E2: entrenado y guardado. top-k congelado = %d (elegido en %d)", k, E2_VALID)
    return modelos, k, cols


# --------------------------------------------------------------- campeon-retador

def _historia(periodo: int) -> dict:
    """Como se venia portando cada estrategia antes de este mes.

    Devuelve, por estrategia, la MEDIANA entre meses de:
      tasa  que fraccion de la cartera mandaba
      prob  que probabilidad media le ponia a la cartera

    Las dos cosas y no una, porque hay una falla que la tasa no puede ver: una
    estrategia de top-k fijo manda siempre la misma cantidad, asi que su tasa
    es constante por construccion y la descalibracion solo se nota en la
    probabilidad (docs/hallazgos.md §14.4). Mediana y no promedio para que un
    mes roto no corra la referencia contra la que se mide el siguiente.
    """
    if not config.DB.exists():
        return {}
    try:
        con = duckdb.connect(str(config.DB), read_only=True)
        d = con.sql(f"SELECT estrategia, median(tasa) tasa, median(prob) prob FROM ("
                    f"  SELECT estrategia, periodo, avg(enviar) tasa, avg(probabilidad) prob "
                    f"  FROM scores WHERE periodo < {periodo} "
                    f"  GROUP BY estrategia, periodo) GROUP BY estrategia").df()
        con.close()
    except Exception:
        return {}
    return {r.estrategia: {"tasa": float(r.tasa), "prob": float(r.prob)}
            for r in d.itertuples()}


def _ganancias_cerradas() -> pd.DataFrame:
    if not config.DB.exists():
        return pd.DataFrame()
    try:
        con = duckdb.connect(str(config.DB), read_only=True)
        d = con.sql("SELECT estrategia, sum(ganancia) g, count(*) n "
                    "FROM ganancia GROUP BY estrategia").df()
        con.close()
        return d
    except Exception:
        return pd.DataFrame()


def _incumbente(periodo: int) -> str:
    """El campeon del mes pasado. Un retador tiene que destronarlo, no empatarle."""
    if not config.DB.exists():
        return config.CAMPEON_POR_DEFECTO
    try:
        con = duckdb.connect(str(config.DB), read_only=True)
        d = con.sql(f"SELECT campeon FROM corridas WHERE periodo < {periodo} "
                    f"ORDER BY periodo DESC LIMIT 1").df()
        con.close()
        if not d.empty and d.campeon.iloc[0] not in ("", "—"):
            return str(d.campeon.iloc[0])
    except Exception:
        pass
    return config.CAMPEON_POR_DEFECTO


def elegir_campeon(periodo: int, salidas: dict) -> tuple:
    """Quien manda la recomendacion de este mes. Devuelve (estrategia, motivo, vetos, avisos).

    El orden importa y es al reves de lo que uno haria:

      1. Quien esta SANO. Un modelo cuyas probabilidades se corrieron no puede
         ser campeon, gane lo que gane. Se descarta antes de comparar nada.
         La senal es inequivoca: medimos un modelo que paso de mandar 4.800
         clientes a mandar 39.386 (docs/hallazgos.md §4).

         Se mira por dos lados, porque cada uno ve una falla que el otro no:

           CUANTOS manda  -- tasa absoluta y contra su propia historia. Es el
             sintoma de una estrategia que corta por umbral, como E1.
           CON QUE PROBABILIDAD lo dice -- media absoluta y contra su propia
             historia. Es el unico sintoma visible en una estrategia de top-k
             congelado, como E2, que manda la misma cantidad todos los meses
             por construccion y por eso NUNCA podria ser vetada por la tasa
             (docs/hallazgos.md §14.4).

         Y es asimetrico a proposito: la probabilidad que SUBE de mas veta, la
         que BAJA de mas solo avisa. Mandar de mas cuesta plata; mandar de
         menos deja plata sobre la mesa. Ademas en 202002 la tasa base de
         verdad se cayo un 60% (§14.3), y ahi bajar la probabilidad es lo
         correcto: vetarlo seria castigar al modelo por tener razon.

      2. Entre los sanos, quien gana por MARGEN. La diferencia de ganancia
         entre dos modelos en un mes es ruido: en 202001 fueron 1,2%. Con dos
         modelos empatados dentro del ruido, la respuesta correcta no es
         elegir uno, es no moverse.

    O sea: la pregunta no es "quien gano mas el mes pasado" sino "en quien se
    puede confiar todavia".
    """
    hist = _historia(periodo)
    sanos, vetos, avisos = [], {}, {}
    for est, (prob, env) in salidas.items():
        tasa = float(np.mean(env))
        pmed = float(np.mean(prob))
        previa = hist.get(est, {})
        t_previa, p_previa = previa.get("tasa"), previa.get("prob")

        if tasa > config.VETO_TASA_ABSOLUTA:
            vetos[est] = f"manda al {tasa:.1%} de la cartera (tope {config.VETO_TASA_ABSOLUTA:.0%})"
        elif t_previa and tasa > config.VETO_FACTOR * t_previa:
            vetos[est] = (f"manda al {tasa:.1%}, {tasa/t_previa:.1f} veces lo que venia "
                          f"mandando ({t_previa:.1%})")
        elif pmed > config.VETO_PROB_ABSOLUTA:
            vetos[est] = (f"probabilidad media {pmed:.2%}, arriba del punto de equilibrio "
                          f"({config.VETO_PROB_ABSOLUTA:.1%}): dice que conviene estimular "
                          f"al cliente promedio")
        elif p_previa and pmed > config.VETO_FACTOR * p_previa:
            vetos[est] = (f"probabilidad media {pmed:.2%}, {pmed/p_previa:.1f} veces su propia "
                          f"historia ({p_previa:.2%})")
        else:
            sanos.append(est)
            # Mandar de menos no veta: avisa. Por que, en config.AVISO_PROB_BAJA.
            if p_previa and pmed < config.AVISO_PROB_BAJA * p_previa:
                veces = p_previa / max(pmed, 1e-12)
                avisos[est] = (f"probabilidad media {pmed:.2%}, {veces:.1f} veces MENOS que su "
                               f"historia ({p_previa:.2%}), y manda {int(env.sum())} clientes. "
                               f"Puede ser un mes con menos bajas de verdad o el modelo "
                               f"apagandose: se sabe cuando cierre {config.menos(periodo, -2)}")

    incumbente = _incumbente(periodo)

    if not sanos:
        return incumbente, "TODAS las estrategias vetadas por calibracion; sigue el incumbente", vetos, avisos
    if incumbente not in sanos:
        elegido = sorted(sanos)[0]
        return elegido, f"el incumbente {incumbente} quedo vetado", vetos, avisos

    g = _ganancias_cerradas()
    if g.empty or int(g.n.min()) < config.MESES_PARA_CAMBIAR_CAMPEON:
        cerrados = 0 if g.empty else int(g.n.min())
        cuantos = ("todavia no hay ningun mes cerrado" if cerrados == 0
                   else f"solo hay {cerrados} mes cerrado" if cerrados == 1
                   else f"solo hay {cerrados} meses cerrados")
        return incumbente, (f"{cuantos}, hacen falta {config.MESES_PARA_CAMBIAR_CAMPEON} "
                            f"para dejar que los datos manden"), vetos, avisos

    # De aca en adelante se compara SOLO entre las sanas. Si una quedo afuera
    # por veto, el motivo lo dice: "el mejor" sin decir entre quienes se presta
    # a que alguien lea que gano una comparacion que en realidad no se hizo.
    afuera = (f" (comparando solo entre las sanas; {', '.join(sorted(vetos))} quedo afuera "
              f"por veto)") if vetos else ""

    g = g[g.estrategia.isin(sanos)]
    if g.empty:
        return incumbente, "ninguna estrategia sana tiene ganancia cerrada", vetos, avisos

    mejor = g.sort_values("g", ascending=False).iloc[0]
    if mejor.estrategia == incumbente:
        return incumbente, (f"sigue siendo el mejor en {int(mejor.n)} meses "
                            f"cerrados{afuera}"), vetos, avisos

    base = g[g.estrategia == incumbente]
    if base.empty:
        return str(mejor.estrategia), "el incumbente no tiene ganancia cerrada", vetos, avisos

    ventaja = mejor.g / base.g.iloc[0] - 1
    if ventaja < config.MARGEN_CAMPEON:
        return incumbente, (f"{mejor.estrategia} gana por {ventaja:+.1%}, menos que el margen "
                            f"de {config.MARGEN_CAMPEON:.0%}: empatar no destrona{afuera}"), vetos, avisos
    return str(mejor.estrategia), (f"destrona a {incumbente} por {ventaja:+.1%} en "
                                   f"{int(mejor.n)} meses cerrados{afuera}"), vetos, avisos


# --------------------------------------------------------------- paso

def run(ctx: config.Contexto) -> None:
    if ctx.feats is None:
        raise config.ErrorBloqueante("paso05 necesita las features de paso03.")

    feats = ctx.feats
    cols = fe.columnas_modelo(feats)
    del_mes = (feats.foto_mes == ctx.periodo).to_numpy()
    X = feats.loc[del_mes, cols]
    clientes = feats.numero_de_cliente.to_numpy()[del_mes]

    salidas = {}

    # --- E1: se reentrena con los ultimos 3 meses etiquetados
    meses_tr = config.meses_entrenamiento(ctx.periodo)
    log.info("E1: entrena %s con %d semillas", meses_tr, len(config.SEMILLAS))
    m1 = _entrenar(feats, meses_tr, cols, config.SEMILLAS)
    p1 = _predecir(m1, X)
    salidas[E1] = (p1, (p1 > config.UMBRAL).astype(int))

    # --- E2: congelado, top-k fijo
    m2, k2, cols2 = _cargar_o_entrenar_e2(feats, cols)
    p2 = _predecir(m2, feats.loc[del_mes, cols2])
    env2 = np.zeros(len(p2), dtype=int)
    env2[np.argsort(-p2, kind="stable")[:k2]] = 1
    salidas[E2] = (p2, env2)

    # --- quien manda este mes
    campeon, motivo, vetos, avisos = elegir_campeon(ctx.periodo, salidas)
    ctx.campeon = campeon
    log.info("Campeon de %d: %s (%s)", ctx.periodo, campeon, motivo)
    for est, razon in vetos.items():
        ctx.alertas.append(f"Veto a '{est}': {razon}. No puede ser campeon este mes.")
        log.warning("Veto a %s: %s", est, razon)
    for est, razon in avisos.items():
        ctx.alertas.append(f"Ojo con '{est}': {razon}. Sigue habilitada.")
        log.warning("Ojo con %s: %s", est, razon)

    # --- el archivo que usa marketing
    prob, env = salidas[campeon]
    config.OUTPUT.mkdir(parents=True, exist_ok=True)
    destino = config.OUTPUT / f"churn_{ctx.periodo}.csv"
    pd.DataFrame({"numero_de_cliente": clientes.astype("int64"),
                  "probabilidad": np.round(prob, 6),
                  "enviar": env,
                  "estrategia": campeon}).to_csv(destino, index=False)
    log.info("Salida: %s  (%d clientes, %d a estimular)", destino.name, len(env), int(env.sum()))

    # --- todo queda guardado para el reporte acumulativo
    config.DB.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(config.DB))
    con.sql("CREATE TABLE IF NOT EXISTS scores ("
            "periodo INTEGER, estrategia VARCHAR, numero_de_cliente BIGINT, "
            "probabilidad DOUBLE, enviar INTEGER, campeon BOOLEAN)")
    con.sql(f"DELETE FROM scores WHERE periodo = {ctx.periodo}")
    for nombre, (p, e) in salidas.items():
        df = pd.DataFrame({"periodo": ctx.periodo, "estrategia": nombre,
                           "numero_de_cliente": clientes.astype("int64"),
                           "probabilidad": p, "enviar": e, "campeon": nombre == campeon})
        con.sql("INSERT INTO scores SELECT * FROM df")
        ctx.resumen[f"envios_{nombre}"] = int(e.sum())
        ctx.resumen[f"ganancia_esperada_{nombre}"] = ganancia_esperada(p, e)
    con.close()

    ctx.resumen["campeon"] = campeon
    ctx.resumen["motivo_campeon"] = motivo
    ctx.resumen["vetadas"] = ", ".join(vetos) if vetos else "—"
    ctx.resumen["avisadas"] = ", ".join(avisos) if avisos else "—"
    # Antes habia aca una alarma suelta que avisaba si una estrategia mandaba a
    # mas del 12% de la cartera. Se saco porque es exactamente la misma
    # condicion que el veto absoluto de elegir_campeon (VETO_TASA_ABSOLUTA), y
    # reportaba el mismo problema dos veces con dos redacciones distintas.
