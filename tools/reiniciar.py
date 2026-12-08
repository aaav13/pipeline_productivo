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
  - las filas de ese periodo en scores, calidad, corridas, alertas, tiempos y entrada
  - la ganancia que ESA corrida cerró, que es la de dos meses antes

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

# Qué periodo deja cada tabla al procesar el mes M. Casi todas guardan M, pero
# paso06 guarda la ganancia de M-2 (el mes que recién se cierra). Borrar la de M
# dejaba viva la de M-2, y al rehacer M la regla de campeón la veía ANTES de que
# esa corrida la calculara.
TABLAS = {"scores": 0, "ganancia": 2, "calidad": 0, "corridas": 0,
          "alertas": 0, "tiempos": 0, "entrada": 0}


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

    # Primero se arma el plan ENTERO, sin tocar nada, archivos y base incluidas.
    # El orden importa: antes esto consultaba la base DESPUES de mover y borrar
    # archivos, asi que un error ahi dejaba el mes a medio deshacer -- el csv de
    # vuelta en input/, el parquet borrado y las filas todavia en la base.
    tocados, plan_archivos = [], []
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
            plan_archivos.append((mes, que, origen, destino))
            if que == "mover":
                print(f"  {mes}  backup/{origen.name} -> input/")
            else:
                print(f"  {mes}  borrar {origen.relative_to(config.RAIZ)}")

    plan_base = []
    if tocados and config.DB.exists():
        con = duckdb.connect(str(config.DB))
        existentes = {r[0] for r in con.sql("SHOW TABLES").fetchall()}
        for t, atras in TABLAS.items():
            if t not in existentes:
                continue
            lista = ", ".join(str(config.menos(m, atras)) for m in tocados)
            n = con.sql(f"SELECT count(*) FROM {t} WHERE periodo IN ({lista})").fetchall()[0][0]
            if n:
                print(f"  base: borrar {n} filas de {t}" + (f" (periodos {lista})" if atras else ""))
                plan_base.append((t, lista))
        if a.si:
            for t, lista in plan_base:
                con.sql(f"DELETE FROM {t} WHERE periodo IN ({lista})")
        con.close()

    # Recien ahora se toca el disco, con el plan completo ya impreso.
    if a.si:
        for mes, que, origen, destino in plan_archivos:
            if que == "mover":
                shutil.move(str(origen), str(destino))
            else:
                origen.unlink()

    if not a.si:
        print("\nNada de esto se hizo. Volvé a correrlo con --si.")
    else:
        print(f"\nListo. Los meses {tocados} se pueden volver a procesar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
