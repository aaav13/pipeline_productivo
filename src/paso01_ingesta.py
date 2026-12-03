"""Paso 01 · Ingesta.

- Valida que el período tenga formato yyyymm y que exista input/<yyyymm>.csv.
- Frena si el mes ya fue procesado (cada archivo se procesa una sola vez).
- Frena si falta el mes anterior en la historia (no se puede calcular el FE).
- Convierte el csv a parquet en datos/historia/.

Owner: (completar)
"""
import logging

import duckdb

from . import config

log = logging.getLogger("pipeline")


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

    config.HISTORIA.mkdir(parents=True, exist_ok=True)
    duckdb.sql(
        f"COPY (SELECT * FROM read_csv_auto('{ctx.archivo_input.as_posix()}', header=true, sep=','))"
        f" TO '{ctx.archivo_historia.as_posix()}' (FORMAT parquet)"
    )
    log.info("Ingesta: %s → %s", ctx.archivo_input.name, ctx.archivo_historia.name)
