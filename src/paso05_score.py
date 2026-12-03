"""Paso 05 · Score.

TODO: aplica las N estrategias (modelos en modelos/), guarda todo en la tabla scores
y escribe output/churn_<yyyymm>.csv con la del campeón: numero_de_cliente (int), probabilidad, enviar.

Owner: (completar)
"""
import logging

from . import config

log = logging.getLogger("pipeline")


def run(ctx: config.Contexto) -> None:
    log.info("Score: pendiente de implementar")
