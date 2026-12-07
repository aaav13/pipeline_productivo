"""Paso 03 · Feature engineering.

Arma las variables del mes que se procesa y tambien las de los meses con los
que paso05 va a entrenar, porque un lag necesita la historia de atras.

Cuanta historia: lags de 1 y 2 meses y ventanas de 3 sobre el mes mas viejo
que se entrena (M-5) obligan a leer hasta M-8. Por eso la ventana por defecto
es de 9 meses (config.MESES_HISTORIA_FE).

Las features NO ven la clase. La clase se deriva aparte, en paso05, mirando si
el cliente sigue estando en los meses siguientes.

Owner: (completar)
"""
import logging

import pandas as pd

from . import config, fe

log = logging.getLogger("pipeline")


def meses_de_la_ventana(periodo: int) -> list:
    """Del mes que se procesa hacia atras, los que hacen falta para el FE."""
    return sorted(config.menos(periodo, k) for k in range(config.MESES_HISTORIA_FE))


def run(ctx: config.Contexto) -> None:
    meses = meses_de_la_ventana(ctx.periodo)
    faltan = [m for m in meses if not (config.HISTORIA / f"{m}.parquet").exists()]

    if ctx.periodo not in meses or (config.HISTORIA / f"{ctx.periodo}.parquet") in faltan:
        raise config.ErrorBloqueante(f"Falta la historia del propio mes {ctx.periodo}.")

    if faltan:
        # Al principio de la serie no hay historia completa y es esperable:
        # se avisa y se sigue con lo que hay, los lags van a salir NA.
        meses = [m for m in meses if m not in faltan]
        aviso = (f"Faltan {len(faltan)} meses de historia para el FE de {ctx.periodo} "
                 f"({faltan[0]}..{faltan[-1]}): los lags de esos tramos quedan en NA.")
        log.warning(aviso)
        ctx.alertas.append(aviso)

    partes = [pd.read_parquet(config.HISTORIA / f"{m}.parquet") for m in meses]
    panel = pd.concat(partes, ignore_index=True)
    del partes
    log.info("FE: %d meses (%d..%d), %d filas", len(meses), meses[0], meses[-1], len(panel))

    ctx.feats = fe.construir(panel, verbose=False)
    del panel

    n_cols = len(fe.columnas_modelo(ctx.feats))
    del_mes = int((ctx.feats.foto_mes == ctx.periodo).sum())
    log.info("FE: %d variables, %d filas del mes %d", n_cols, del_mes, ctx.periodo)

    if del_mes == 0:
        raise config.ErrorBloqueante(f"El FE no dejo ninguna fila de {ctx.periodo}.")

    ctx.resumen["variables"] = n_cols
    ctx.resumen["clientes_del_mes"] = del_mes
