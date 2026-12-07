"""Paso 06 · Target con retraso: cuanto ganamos de verdad.

El dia que se puntua un mes no se puede saber cuanto se gano. La clase de un
mes se cierra dos meses despues: un cliente es BAJA+2 en M-2 si estaba en M-2,
estaba en M-1 y ya no esta en M. Recien al procesar M tenemos las tres fotos.

Entonces este paso no mira el mes que se acaba de procesar: mira M-2, busca a
quien habiamos recomendado estimular, y cuenta.

    ganancia = 1.072.500 x aciertos - 27.500 x estimulos errados

Se calcula para TODAS las estrategias, no solo para la que mando. Esa es la
unica forma de saber si el retador lo hubiera hecho mejor, que es de lo que se
alimenta la regla campeon-retador (DECISIONES 11).

Tambien se guarda el techo: lo que se habria ganado con el corte perfecto de
ese mes. La distancia entre lo ganado y el techo es plata perdida por elegir
mal el corte, y separarla de la plata perdida por ordenar mal es justamente lo
que nos dejo ver que el corte es la parte fragil (docs/hallazgos.md §3).

Owner: (completar)
"""
import logging

import duckdb
import numpy as np
import pandas as pd

from . import config
from .paso05_score import _clientes

log = logging.getLogger("pipeline")


def auc(prob: np.ndarray, paga: np.ndarray) -> float:
    """AUC por rangos (Mann-Whitney). Sin sklearn, que no es dependencia.

    Mide SOLO el orden: si agarras a los que se van antes que a los que se
    quedan. No mira el corte. Por eso es el complemento de la ganancia, que
    si lo mira: un modelo puede ordenar bien (AUC alto) y perder plata por
    cortar mal, y es justo la distincion que hacia falta (hallazgos §3).

    Los empates llevan rango promedio. No es un detalle: la mayoria de los
    clientes tiene probabilidad casi cero, y sin promediarlos el AUC se infla.
    """
    n1 = int(paga.sum())
    n0 = int(len(paga)) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    _, inv, cnt = np.unique(prob, return_inverse=True, return_counts=True)
    fin = np.cumsum(cnt)
    rangos = ((fin - cnt) + fin + 1) / 2.0        # rango promedio de cada grupo
    suma = float(rangos[inv][paga].sum())
    return (suma - n1 * (n1 + 1) / 2) / (n1 * n0)


def run(ctx: config.Contexto) -> None:
    cerrado = config.menos(ctx.periodo, 2)      # el mes que recien ahora se puede evaluar

    if not config.DB.exists():
        log.info("Target con retraso: todavia no hay base, no hay nada que cerrar.")
        return

    con = duckdb.connect(str(config.DB))
    try:
        sc = con.sql(f"SELECT estrategia, numero_de_cliente, probabilidad, enviar "
                     f"FROM scores WHERE periodo = {cerrado}").df()
    except Exception:
        sc = pd.DataFrame()

    if sc.empty:
        log.info("Target con retraso: %d no fue puntuado por este pipeline, no hay nada que cerrar.",
                 cerrado)
        con.close()
        return

    # las tres fotos que hacen falta
    en_m2 = _clientes(cerrado)
    en_m1 = _clientes(config.menos(cerrado, -1))
    en_m0 = _clientes(config.menos(cerrado, -2))
    if en_m1 is None or en_m0 is None:
        log.info("Target con retraso: faltan fotas para cerrar %d.", cerrado)
        con.close()
        return

    se_fue = np.array(sorted((en_m2 & en_m1) - en_m0))
    log.info("Target con retraso: %d queda cerrado. BAJA+2 reales: %d de %d clientes.",
             cerrado, len(se_fue), len(en_m2))

    con.sql("CREATE TABLE IF NOT EXISTS ganancia ("
            "periodo INTEGER, estrategia VARCHAR, enviados INTEGER, aciertos INTEGER, "
            "ganancia DOUBLE, techo DOUBLE, baja2_total INTEGER, auc DOUBLE)")
    # Las bases de antes de que existiera el AUC no tienen la columna. Agregarla
    # en vez de recrear la tabla: los meses ya cerrados no se vuelven a cerrar.
    if "auc" not in {r[0] for r in con.sql("DESCRIBE ganancia").fetchall()}:
        con.sql("ALTER TABLE ganancia ADD COLUMN auc DOUBLE")
    con.sql(f"DELETE FROM ganancia WHERE periodo = {cerrado}")

    filas = []
    for est, g in sc.groupby("estrategia"):
        paga = np.isin(g.numero_de_cliente.to_numpy(), se_fue)
        env = g.enviar.to_numpy().astype(bool)
        aciertos = int((env & paga).sum())
        gan = (config.GANANCIA_ACIERTO * aciertos
               - config.COSTO_ESTIMULO * int((env & ~paga).sum()))

        orden = np.argsort(-g.probabilidad.to_numpy(), kind="stable")
        techo = float(np.max(np.cumsum(np.where(paga[orden], config.GANANCIA_ACIERTO,
                                                -config.COSTO_ESTIMULO))))
        a = auc(g.probabilidad.to_numpy(), paga)
        filas.append({"periodo": cerrado, "estrategia": est, "enviados": int(env.sum()),
                      "aciertos": aciertos, "ganancia": float(gan), "techo": techo,
                      "baja2_total": len(se_fue), "auc": a})
        log.info("   %-14s envio %6d, acerto %4d, gano %15s  (%3.0f%% del techo, AUC %.4f)",
                 est, int(env.sum()), aciertos, format(int(gan), ",d"),
                 100 * gan / techo if techo else 0, a)

    df = pd.DataFrame(filas)
    con.sql("INSERT INTO ganancia (periodo, estrategia, enviados, aciertos, "
            "ganancia, techo, baja2_total, auc) SELECT periodo, estrategia, enviados, "
            "aciertos, ganancia, techo, baja2_total, auc FROM df")
    con.close()

    ctx.resumen["mes_cerrado"] = cerrado
    ctx.resumen["baja2_reales"] = len(se_fue)

    # Si la que mando no fue la mejor, que quede dicho: es la senal que alimenta
    # el cambio de campeon.
    if len(df) > 1:
        orden = df.sort_values("ganancia", ascending=False)
        mejor, peor = orden.iloc[0], orden.iloc[-1]
        dif = mejor.ganancia - peor.ganancia
        if dif > 0:
            ctx.alertas.append(
                f"En {cerrado} la mejor estrategia fue {mejor.estrategia}, por "
                f"$ {format(int(dif), ',d')} sobre {peor.estrategia}.")
