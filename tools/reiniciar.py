"""Deshace la corrida de un mes, para poder volver a procesarlo.

Por que existe: paso01 se niega a reprocesar un mes, y esta bien que sea asi
(la consigna dice que cada archivo se procesa una sola vez). Pero si una
corrida se corta por la mitad, o si cambiamos un paso y queremos repetir, hay
que deshacer lo que quedo a medias. Hacerlo a mano, apurado y con alguien
mirando, es la mejor forma de borrar lo que no habia que borrar.

Deshace, para el mes indicado:
  - datos/historia/<mes>.parquet
  - output/churn_<mes>.csv
  - el csv vuelve de backup/ a input/
  - las filas de ese periodo en las tablas scores, ganancia, calidad y corridas

NO toca los meses sembrados como historia (201901-201912): esos no son
corridas, son el pasado que la empresa ya tenia. Si no hay un csv en backup/
ni en input/, el mes se considera sembrado y se niega a borrarlo.

Por defecto solo DICE lo que haria. Para que lo haga de verdad: --si

    python tools/reiniciar.py 202003
    python tools/reiniciar.py 202003 --si
    python tools/reiniciar.py 202002:202006 --si
"""
import argparse
import shutil
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config                                     # noqa: E402

TABLAS = ("scores", "ganancia", "calidad", "corridas")


def rango(txt: str) -> list:
    if ":" not in txt:
        return [int(txt)]
    a, b = (int(x) for x in txt.split(":"))
    out, m = [], a
    while m <= b:
        out.append(m)
        m = config.menos(m, -1)
    return out


def plan_de(mes: int) -> tuple:
    """Devuelve (acciones, motivo_de_rechazo)."""
    hist = config.HISTORIA / f"{mes}.parquet"
    sal = config.OUTPUT / f"churn_{mes}.csv"
    back = config.BACKUP / f"{mes}.csv"
    entrada = config.INPUT / f"{mes}.csv"

    if not back.exists() and not entrada.exists():
        return [], (f"{mes} no tiene csv ni en backup/ ni en input/: parece historia "
                    f"sembrada, no una corrida. No se toca.")

    acciones = []
    if back.exists():
        acciones.append(("mover", back, entrada))
    if hist.exists():
        acciones.append(("borrar", hist, None))
    if sal.exists():
        acciones.append(("borrar", sal, None))
    return acciones, None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("meses", help="202003 o 202002:202006")
    ap.add_argument("--si", action="store_true", help="hacerlo de verdad")
    a = ap.parse_args()

    meses = rango(a.meses)
    print(f"{'DESHACIENDO' if a.si else 'ENSAYO (no toca nada; agregar --si)'}: {meses}\n")

    tocados = []
    for mes in meses:
        acciones, rechazo = plan_de(mes)
        if rechazo:
            print(f"  {mes}  SALTEADO: {rechazo}")
            continue
        if not acciones:
            print(f"  {mes}  no hay nada que deshacer")
            continue
        tocados.append(mes)
        for que, origen, destino in acciones:
            if que == "mover":
                print(f"  {mes}  backup/{origen.name} -> input/")
                if a.si:
                    shutil.move(str(origen), str(destino))
            else:
                print(f"  {mes}  borrar {origen.relative_to(config.RAIZ)}")
                if a.si:
                    origen.unlink()

    if tocados and config.DB.exists():
        con = duckdb.connect(str(config.DB))
        existentes = {r[0] for r in con.sql("SHOW TABLES").fetchall()}
        for t in TABLAS:
            if t not in existentes:
                continue
            lista = ", ".join(str(m) for m in tocados)
            n = con.sql(f"SELECT count(*) FROM {t} WHERE periodo IN ({lista})").fetchone()[0]
            if n:
                print(f"  base: borrar {n} filas de {t}")
                if a.si:
                    con.sql(f"DELETE FROM {t} WHERE periodo IN ({lista})")
        con.close()

    if not a.si:
        print("\nNada de esto se hizo. Volvé a correrlo con --si.")
    else:
        print(f"\nListo. Los meses {tocados} se pueden volver a procesar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
