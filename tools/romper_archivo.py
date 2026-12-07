"""Fabrica meses de prueba, sanos y rotos, a partir de un mes real.

No tenemos 202007 en adelante: los entrega la cátedra el jueves. Para ensayar,
se toma un mes real (por defecto el csv de 202006), se le cambia el foto_mes y
se lo rompe de una forma conocida. Cada caso dice qué tiene que hacer el
pipeline con él, y tools/bateria_pruebas.py lo verifica.

    uv run tools/romper_archivo.py --base ~/stash2020/csv/202006.csv --caso sucio --mes 202007 --salida /tmp/202007.csv
    uv run tools/romper_archivo.py --lista
"""
import argparse
import sys

import numpy as np
import pandas as pd

SEMILLA = 2026
APAGAR = ["mpayroll", "cpayroll_trx", "mcaja_ahorro", "ctarjeta_debito_transacciones", "mautoservicio"]


def _mes(df, mes):
    df = df.copy()
    df["foto_mes"] = mes
    return df


def sano(df, mes):
    return _mes(df, mes), {}


def vacio(df, mes):
    return _mes(df, mes).iloc[0:0], {}


def punto_y_coma(df, mes):
    return _mes(df, mes), {"sep": ";"}


def falta_columna(df, mes):
    return _mes(df, mes).drop(columns=["ctrx_quarter"]), {}


def duplicados(df, mes):
    d = _mes(df, mes)
    return pd.concat([d, d.head(10)]), {}


def con_clase(df, mes):
    d = _mes(df, mes)
    d["clase_ternaria"] = "CONTINUA"
    return d, {}


def mes_equivocado(df, mes):
    return df.copy(), {}                       # el foto_mes de adentro queda en el mes base


def id_texto(df, mes):
    d = _mes(df, mes).astype({"numero_de_cliente": "object"})
    d.iloc[:5, d.columns.get_loc("numero_de_cliente")] = "X" + d.numero_de_cliente.iloc[:5].astype(str)
    return d, {}


def sucio(df, mes):
    """Todo lo que NO debería cortar, junto: el pipeline tiene que seguir y avisar."""
    rng = np.random.default_rng(SEMILLA)
    d = _mes(df, mes).sample(frac=0.8, random_state=SEMILLA)          # 20% menos clientes
    d = d.astype({"ctrx_quarter": "object", "Visa_msaldototal": "object", "mprestamos_personales": "object"})
    i = rng.choice(len(d), 500, replace=False)
    d.iloc[i, d.columns.get_loc("ctrx_quarter")] = "abc"              # texto en una columna numérica
    j = rng.choice(len(d), 1000, replace=False)
    d.iloc[j, d.columns.get_loc("Visa_msaldototal")] = "NA"           # vacío al estilo R
    d.iloc[:3, d.columns.get_loc("mprestamos_personales")] = "inf"    # infinitos
    d["columna_nueva"] = 1.0                                          # columna que no estaba
    for c in APAGAR:                                                  # columnas apagadas
        if c in d.columns:
            d[c] = 0
    return d, {}


CASOS = {f.__name__: f for f in (sano, vacio, punto_y_coma, falta_columna, duplicados,
                                 con_clase, mes_equivocado, id_texto, sucio)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="csv de un mes real")
    ap.add_argument("--caso", choices=sorted(CASOS))
    ap.add_argument("--mes", type=int, help="foto_mes que va a tener el archivo")
    ap.add_argument("--salida", help="ruta del csv a escribir")
    ap.add_argument("--lista", action="store_true", help="muestra los casos y sale")
    a = ap.parse_args()
    if a.lista:
        for n, f in CASOS.items():
            print(f"{n:16s} {(f.__doc__ or '').strip()}")
        return 0
    df = pd.read_csv(a.base, low_memory=False)
    out, opciones = CASOS[a.caso](df, a.mes)
    out.to_csv(a.salida, index=False, sep=opciones.get("sep", ","))
    print(f"{a.caso}: {len(out)} filas, {len(out.columns)} columnas -> {a.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
