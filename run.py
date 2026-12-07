"""Orquestador del pipeline.

Uso:
    uv run run.py 202007

Corre los pasos en orden (ver docs/DAG.md). Si un paso falla, el csv NO se mueve
a backup/, así se puede corregir y volver a correr.

Códigos de salida:
    0  el mes salió completo
    1  una validación cortó la corrida (ErrorBloqueante): el mensaje dice qué dato está mal
    2  error no previsto: queda el traceback y las instrucciones para reintentar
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
    # Si la ingesta escribe el parquet y despues una validacion corta, ese parquet
    # tiene que irse: si no, al reintentar paso01 dice "ya fue procesado".
    habia_historia = ctx.archivo_historia.exists()

    for nombre, paso in PASOS:
        t = time.time()
        try:
            paso(ctx)
        except config.ErrorBloqueante as e:
            log.error("BLOQUEANTE en %s: %s", nombre, e)
            if not habia_historia and ctx.archivo_historia.exists():
                ctx.archivo_historia.unlink()
                log.error("Se saco %s de la historia: el mes no quedo procesado.",
                          ctx.archivo_historia.name)
            log.error("Corrida cortada. El input queda en input/ para corregir y reintentar.")
            return 1
        except Exception:                                   # noqa: BLE001
            # Un error que no previmos. No lo tapamos, pero tampoco dejamos a la
            # persona de guardia con un traceback pelado y nada que hacer.
            log.error("ERROR NO PREVISTO en %s. Traza completa:", nombre, exc_info=True)
            log.error("Esto no es una validacion que fallo: es un bug nuestro o un dato que nunca vimos.")
            log.error("El csv NO se movio a backup/, sigue en input/.")
            log.error("Para reintentar hay que deshacer lo que este paso dejo a medias:")
            log.error("    uv run tools/reiniciar.py %s        # dice que borraria", args.periodo)
            log.error("    uv run tools/reiniciar.py %s --si   # lo borra", args.periodo)
            log.error("y despues 'uv run run.py %s' otra vez.", args.periodo)
            log.error("Si no hay tiempo de arreglarlo: el mes anterior ya tiene su")
            log.error("churn_<mes>.csv en output/, y el reporte explica con que estrategia salio.")
            return 2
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
