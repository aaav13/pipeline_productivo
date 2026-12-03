"""Paso 03 · Feature engineering.

TODO: portar src/fe.py del experimento: lags y deltas relativos slog(x_t) - slog(x_{t-k})
sobre la historia en parquet. Solo calcula las features del mes nuevo.

Owner: (completar)
"""
import logging

from . import config

log = logging.getLogger("pipeline")


def run(ctx: config.Contexto) -> None:
    log.info("Feature engineering: pendiente de implementar")
