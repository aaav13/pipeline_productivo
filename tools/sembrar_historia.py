"""Prepara la VM para correr el pipeline de verdad.

Hace dos cosas, las dos desde el crudo de la catedra:

  1. Llena datos/historia/<mes>.parquet con 201901..201912.
     Es "el pasado que la empresa ya tiene". El pipeline no lo procesa: lo
     consulta. Son exactamente los meses que la consigna permite para definir
     estrategias y modelos.

  2. Escribe input/<mes>.csv para los meses que SI se van a procesar
     (202001..202006 por defecto), con el mismo formato que entrega la
     catedra: separador coma, con encabezado, sin clase alguna.

Correr una sola vez, en la VM:
    /home/ds/.venv/bin/python tools/sembrar_historia.py
"""
import argparse
import sys
import time
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config                                    # noqa: E402

CRUDO = "/home/ds/datasets/competencia_02_crudo.csv.gz"
# El panel ya es el crudo pasado a parquet. Leerlo es mucho mas rapido que
# descomprimir 711 MB una vez por mes. Trae clase_ternaria agregada, que se
# saca aca: el input del pipeline no puede traer clase alguna.
PANEL = "/home/ds/datasets/panel_201901_202006.parquet"


def _fuente(ruta: str) -> tuple:
    """Devuelve (expresion FROM, lista de columnas sin las de clase)."""
    if ruta.endswith(".parquet"):
        origen = f"read_parquet(\'{ruta}\')"
    else:
        origen = f"read_csv(\'{ruta}\', header=true, sample_size=-1)"
    cols = duckdb.sql(f"SELECT * FROM {origen} LIMIT 0").columns
    sin_clase = [c for c in cols if "clase" not in c.lower() and "target" not in c.lower()]
    quitadas = [c for c in cols if c not in sin_clase]
    if quitadas:
        print(f"   (se quitan del input: {quitadas})")
    seleccion = ", ".join(f'"{c}"' for c in sin_clase)
    return origen, seleccion


def meses_entre(desde: int, hasta: int) -> list:
    out, m = [], desde
    while m <= hasta:
        out.append(m)
        m = config.menos(m, -1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fuente", default=None,
                    help="parquet o csv.gz de origen; por defecto el panel si existe")
    ap.add_argument("--historia", default="201901:201912", help="meses que van a datos/historia/")
    ap.add_argument("--input", default="202001:202006", help="meses que van a input/ como csv")
    a = ap.parse_args()

    fuente = a.fuente or (PANEL if Path(PANEL).exists() else CRUDO)
    if not Path(fuente).exists():
        print(f"No encuentro la fuente en {fuente}", file=sys.stderr)
        return 1
    print(f"fuente: {fuente}")
    origen, seleccion = _fuente(fuente)

    h0, h1 = (int(x) for x in a.historia.split(":"))
    i0, i1 = (int(x) for x in a.input.split(":"))
    historia, entrada = meses_entre(h0, h1), meses_entre(i0, i1)

    config.HISTORIA.mkdir(parents=True, exist_ok=True)
    config.INPUT.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    print(f"-- historia: {len(historia)} meses ({h0}..{h1}) --", flush=True)
    for m in historia:
        destino = config.HISTORIA / f"{m}.parquet"
        if destino.exists():
            print(f"   {m}  ya estaba")
            continue
        duckdb.sql(f"COPY (SELECT {seleccion} FROM {origen} WHERE foto_mes = {m}) "
                   f"TO '{destino.as_posix()}' (FORMAT parquet)")
        print(f"   {m}  {destino.stat().st_size / 1e6:6.1f} MB", flush=True)

    print(f"\n-- input: {len(entrada)} meses ({i0}..{i1}) --", flush=True)
    for m in entrada:
        destino = config.INPUT / f"{m}.csv"
        if destino.exists():
            print(f"   {m}  ya estaba")
            continue
        duckdb.sql(f"COPY (SELECT {seleccion} FROM {origen} WHERE foto_mes = {m}) "
                   f"TO '{destino.as_posix()}' (FORMAT csv, HEADER, DELIMITER ',')")
        print(f"   {m}  {destino.stat().st_size / 1e6:6.1f} MB", flush=True)

    # Control: el crudo no tiene clase. Si la tuviera, el pipeline estaria haciendo trampa.
    un_mes = duckdb.sql(f"SELECT * FROM read_csv('{(config.INPUT / (str(entrada[0]) + '.csv')).as_posix()}',"
                        f" header=true) LIMIT 0").columns
    sospechosas = [c for c in un_mes if "clase" in c.lower() or "target" in c.lower()]
    print("\ncontrol: columnas de clase en el input ->",
          sospechosas if sospechosas else "ninguna, como tiene que ser")

    print(f"\nlisto en {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
