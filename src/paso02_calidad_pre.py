"""Paso 02 · Calidad pre (sobre el crudo).

TODO: columnas esperadas, tipos, duplicados de numero_de_cliente, % de missings vs. histórico, rangos.
Variables clave faltantes → ErrorBloqueante. El resto → alerta e imputación.

Owner: (completar)
"""
import logging

from . import config

log = logging.getLogger("pipeline")


def run(ctx: config.Contexto) -> None:
    log.info("Calidad pre (sobre el crudo): pendiente de implementar")
