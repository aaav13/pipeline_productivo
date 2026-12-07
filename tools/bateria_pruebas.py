"""Batería de pruebas de punta a punta, con meses fabricados y rotos a propósito.

Corre `run.py` de verdad, caso por caso, sobre una COPIA del proyecto (nunca
sobre el que se usa el jueves) y verifica, para cada caso:
  - el código de salida (0 pasó, 1 cortó una validación, 2 error no previsto)
  - que el mensaje diga lo que tiene que decir
  - si cortó: que el mes NO haya quedado en la historia (si queda, el reintento
    choca con "ya fue procesado")
  - si pasó: las alertas que tenía que levantar

Uso, en la VM, parado en la copia:
    cp -r ~/pipeline_productivo ~/prueba_pipeline && cd ~/prueba_pipeline && uv sync
    uv run tools/bateria_pruebas.py --base ~/stash2020/csv/202006.csv
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from src import config                                     # noqa: E402

# (nombre, caso de romper_archivo, mes, comando previo, rc esperado, textos que tienen que aparecer)
PLAN = [
    ("vacio",          "vacio",          202007, None, 1, []),
    ("punto_y_coma",   "punto_y_coma",   202007, None, 1, ["separado por comas"]),
    ("falta_columna",  "falta_columna",  202007, None, 1, ["ctrx_quarter"]),
    ("duplicados",     "duplicados",     202007, None, 1, ["repetidos"]),
    ("con_clase",      "con_clase",      202007, None, 1, ["clase"]),
    ("mes_equivocado", "mes_equivocado", 202007, None, 1, ["foto_mes"]),
    ("id_texto",       "id_texto",       202007, None, 1, ["numero_de_cliente"]),
    ("salteado",       "sano",           202009, None, 1, ["Falta 202008"]),
    ("sucio",          "sucio",          202007, None, 0, ["no numéricos", "Columnas nuevas", "clientes cambio", "infinitos"]),
    ("reproceso",      "sano",           202007, None, 1, ["ya fue procesado"]),
    ("reintento",      "sano",           202007, "reiniciar", 0, []),
    ("siguiente",      "sano",           202008, None, 0, ["Target con retraso: 202006 queda cerrado"]),
]


def correr(cmd):
    t = time.time()
    r = subprocess.run(cmd, cwd=RAIZ, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr, time.time() - t


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="csv del mes real del que se fabrican los demás")
    a = ap.parse_args()
    if (RAIZ / "..").resolve() == Path.home() and RAIZ.name == "pipeline_productivo":
        print("Esto rompe meses a propósito: correlo en una COPIA, no en ~/pipeline_productivo.")
        return 1

    filas, fallas = [], 0
    for nombre, caso, mes, previo, rc_esp, textos in PLAN:
        if previo == "reiniciar":
            correr([sys.executable, "tools/reiniciar.py", str(mes), "--si"])
            (config.INPUT / f"{mes}.csv").unlink(missing_ok=True)
        destino = config.INPUT / f"{mes}.csv"
        correr([sys.executable, "tools/romper_archivo.py", "--base", a.base, "--caso", caso,
                "--mes", str(mes), "--salida", str(destino)])
        rc, salida, seg = correr([sys.executable, "run.py", str(mes)])
        faltan = [t for t in textos if t.lower() not in salida.lower()]
        quedo = (config.HISTORIA / f"{mes}.parquet").exists()
        ok = rc == rc_esp and not faltan
        if rc_esp == 1 and nombre != "reproceso" and quedo:
            ok, faltan = False, faltan + ["el mes quedó en la historia después del corte"]
        if rc != 0:
            destino.unlink(missing_ok=True)            # el csv roto no se queda para el caso siguiente
        motivo = next((l.split("BLOQUEANTE en", 1)[1].strip() for l in salida.splitlines()
                       if "BLOQUEANTE en" in l), "")
        filas.append((nombre, mes, rc_esp, rc, round(seg), "ok" if ok else "FALLA", motivo[:110], faltan))
        fallas += not ok
        print(f"{'ok   ' if ok else 'FALLA'} {nombre:15s} {mes} rc={rc} (esperado {rc_esp}) {seg:5.0f}s  {motivo[:90]}"
              + (f"\n        falta: {faltan}" if faltan else ""), flush=True)
        if rc == 2:
            print("\n".join("        " + l for l in salida.splitlines()[-15:]))

    print(f"\n{len(PLAN) - fallas} de {len(PLAN)} casos bien.")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
