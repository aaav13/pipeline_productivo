"""Completa el reporte para los meses procesados antes de que existiera.

El reporte guarda por mes sus alertas, sus tiempos y el análisis del archivo de
entrada. Los meses que corrieron antes de eso no los tienen: este script los
reconstruye (alertas y tiempos desde logs/<mes>.log, la entrada desde la
historia) y regenera dashboards/reporte.html. No reentrena ni puntúa nada.

    uv run tools/backfill_reporte.py
"""
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config                                    # noqa: E402
from src import paso07_dashboard as p7                     # noqa: E402

OK = re.compile(r"\|\s*(\d\d_\w+)\s+OK en\s+([\d.]+) s")
ALERTA = re.compile(r"\|\s*WARNING\s*\|\s*Alerta: (.*)$")


def del_log(periodo: int):
    """Alertas y tiempos de la ÚLTIMA corrida que quedó en el log del mes."""
    arch = config.LOGS / f"{periodo}.log"
    if not arch.exists():
        return [], {}
    lineas = arch.read_text(encoding="utf-8", errors="replace").splitlines()
    inicios = [i for i, l in enumerate(lineas) if "=== Inicio" in l]
    lineas = lineas[inicios[-1]:] if inicios else lineas
    tiempos = {m.group(1): float(m.group(2)) for l in lineas if (m := OK.search(l))}
    alertas = [REDACCION.get(m.group(1), m.group(1)) for l in lineas if (m := ALERTA.search(l))]
    return alertas, tiempos


# Alertas que cambiaron de texto: los logs viejos tienen la redacción anterior.
REDACCION = {
    "Calidad post sin modelo de referencia: es la primera corrida.":
        "Este mes no se midió el drift (PSI): las variables a vigilar se eligen con el modelo de E2, "
        "que se entrena recién en esta primera corrida. Desde el mes siguiente se mide normalmente.",
}


def main() -> int:
    con = duckdb.connect(str(config.DB))
    meses = [r[0] for r in con.sql("SELECT periodo FROM corridas ORDER BY periodo").fetchall()]
    for p in meses:
        alertas, tiempos = del_log(p)
        p7.guardar_mes(con, p, alertas, tiempos, p7.resumen_entrada(p))
        print(f"{p}: {len(alertas)} alertas, {len(tiempos)} pasos con tiempo")
    n = p7.generar(con)
    con.close()
    print(f"reporte regenerado con {n} meses: {config.DASHBOARDS / 'reporte.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
