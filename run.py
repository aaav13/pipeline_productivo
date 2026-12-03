"""Orquestador del pipeline.

Uso:
    uv run run.py 202007

Corre los pasos en orden (ver docs/DAG.md). Si un paso lanza ErrorBloqueante,
la corrida se corta con un mensaje claro y el csv NO se mueve a backup/,
así se puede corregir y volver a correr.
"""
import argparse
import logging
import shutil
import sys
import time

from src import config
from src import (
    paso01_ingesta,
    paso02_calidad_pre,
    paso03_fe,
    paso04_calidad_post,
    paso05_score,
    paso06_target_lag,
    paso07_dashboard,
)

PASOS = [
    ("01_ingesta", paso01_ingesta.run),
    ("02_calidad_pre", paso02_calidad_pre.run),
    ("03_fe", paso03_fe.run),
    ("04_calidad_post", paso04_calidad_post.run),
    ("05_score", paso05_score.run),
    ("06_target_lag", paso06_target_lag.run),
    ("07_dashboard", paso07_dashboard.run),
]


def configurar_log(periodo: int) -> logging.Logger:
    config.LOGS.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(config.LOGS / f"{periodo}.log", encoding="utf-8"),
        ],
    )
    return logging.getLogger("pipeline")


def main() -> int:
    parser = argparse.ArgumentParser(description="Procesa un mes del pipeline de churn.")
    parser.add_argument("periodo", type=int, help="Mes a procesar, formato yyyymm (ej: 202007)")
    args = parser.parse_args()

    log = configurar_log(args.periodo)
    ctx = config.Contexto(periodo=args.periodo)
    t0 = time.time()
    log.info("=== Inicio %s ===", args.periodo)

    for nombre, paso in PASOS:
        t = time.time()
        try:
            paso(ctx)
        except config.ErrorBloqueante as e:
            log.error("BLOQUEANTE en %s: %s", nombre, e)
            log.error("Corrida cortada. El input queda en input/ para corregir y reintentar.")
            return 1
        ctx.tiempos[nombre] = time.time() - t
        log.info("%-16s OK en %5.1f s", nombre, ctx.tiempos[nombre])

    # Todo OK: el input original va a backup/ (cada archivo se procesa una sola vez)
    config.BACKUP.mkdir(parents=True, exist_ok=True)
    shutil.move(str(ctx.archivo_input), str(config.BACKUP / ctx.archivo_input.name))

    total = time.time() - t0
    estado = "dentro" if total <= config.PRESUPUESTO_SEG else "FUERA"
    log.info("=== Fin %s: %.1f s (%s del límite de %d s) ===",
             args.periodo, total, estado, config.PRESUPUESTO_SEG)
    for a in ctx.alertas:
        log.warning("Alerta: %s", a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
