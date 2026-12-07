"""Prueba cuándo paso04 corta y cuándo sólo avisa por variables vacías.

Salió de la batería de pruebas (tools/bateria_pruebas.py): en un 202008 armado
desde 202006, dos razones contra el promedio de 3 meses quedaron vacías para
todos los clientes porque la columna origen venía apagada, y paso04 cortaba.
El modelo puntúa igual con vacíos: unas pocas vacías avisan, más de la mitad
corta.

    python3 tests/test_calidad_post.py
"""
import pathlib
import sys
import tempfile

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from src import config                                   # noqa: E402
from src import paso04_calidad_post as p4                # noqa: E402

MES, ANT = 202008, 202007
VARS = [f"v{i}" for i in range(10)]


def feats(vacias=0, filas=500):
    """Dos meses de variables; en el mes nuevo, las primeras `vacias` quedan todas NaN."""
    rng = np.random.default_rng(1)
    partes = []
    for mes in (ANT, MES):
        d = pd.DataFrame(rng.normal(size=(filas, len(VARS))), columns=VARS)
        if mes == MES:
            d[VARS[:vacias]] = np.nan
        d.insert(0, "foto_mes", mes)
        d.insert(0, "numero_de_cliente", range(filas))
        partes.append(d)
    return pd.concat(partes, ignore_index=True)


def correr(df):
    ctx = config.Contexto(periodo=MES)
    ctx.feats = df
    try:
        p4.run(ctx)
        return ctx.alertas, None
    except config.ErrorBloqueante as e:
        return None, str(e)


def check(nombre, ok, detalle=""):
    print(f"  {'ok  ' if ok else 'FALLA'} {nombre}")
    if not ok and detalle:
        print(f"        {detalle}")
    return ok


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp())
    guardado = config.DB, p4.variables_top
    config.DB = tmp / "test.duckdb"
    p4.variables_top = lambda cols: VARS             # sin modelo guardado: las top son estas
    fallas = 0

    print("Ninguna vacía")
    alertas, error = correr(feats(0))
    fallas += not check("no corta", error is None, error)
    fallas += not check("no avisa de vacías", not any("vacias" in a for a in alertas or []), alertas)

    print("\nDos vacías de diez (el caso de 202008)")
    alertas, error = correr(feats(2))
    fallas += not check("no corta", error is None, error)
    fallas += not check("avisa nombrando las variables",
                        any("2 variables importantes quedaron vacias" in a and "v0" in a for a in alertas or []),
                        alertas)

    print("\nCinco de diez: justo la mitad")
    _, error = correr(feats(5))
    fallas += not check("no corta", error is None, error)

    print("\nSeis de diez: más de la mitad")
    _, error = correr(feats(6))
    fallas += not check("corta", error is not None)
    fallas += not check("dice cuántas de cuántas", error is not None and "6 de las 10" in error, error)

    config.DB, p4.variables_top = guardado
    print("\nTODO OK" if not fallas else f"\n{fallas} FALLAS")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
