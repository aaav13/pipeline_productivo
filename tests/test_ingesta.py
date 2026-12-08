"""Prueba paso01 con csv rotos a proposito.

La ingesta es lo primero que toca el archivo de la catedra. Tiene que dejar el
mes con los mismos tipos que la historia (ids BIGINT, el resto DOUBLE) aunque
el csv traiga basura, y cortar solo cuando sin ese dato no hay pipeline.

    python3 tests/test_ingesta.py
"""
import pathlib
import sys
import tempfile

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from src import config                                   # noqa: E402
from src import paso01_ingesta as p1                     # noqa: E402

MES = 202007
SANO = ("numero_de_cliente,foto_mes,mcuentas_saldo,ctrx_quarter\n"
        "1,202007,1000.5,5\n"
        "2,202007,,3\n"
        "3,202007,-20,0\n")


def correr(texto, periodo=MES):
    """Escribe input/<periodo>.csv en una carpeta temporal y corre paso01.

    Devuelve (parquet leido, alertas, None) si paso, o (None, None, mensaje) si corto.
    """
    tmp = pathlib.Path(tempfile.mkdtemp())
    config.INPUT, config.HISTORIA, config.BACKUP = tmp / "input", tmp / "historia", tmp / "backup"
    config.INPUT.mkdir()
    config.HISTORIA.mkdir()
    (config.HISTORIA / f"{config.mes_anterior(periodo)}.parquet").write_bytes(b"")
    (config.INPUT / f"{periodo}.csv").write_text(texto, encoding="utf-8")
    ctx = config.Contexto(periodo=periodo)
    try:
        p1.run(ctx)
        return pd.read_parquet(ctx.archivo_historia), ctx.alertas, None
    except config.ErrorBloqueante as e:
        return None, None, str(e)


def check(nombre, ok, detalle=""):
    print(f"  {'ok  ' if ok else 'FALLA'} {nombre}")
    if not ok and detalle:
        print(f"        {detalle}")
    return ok


def main() -> int:
    guardado = config.INPUT, config.HISTORIA, config.BACKUP
    fallas = 0

    print("Un csv sano")
    df, alertas, error = correr(SANO)
    fallas += not check("no corta", error is None, error)
    if df is not None:
        tipos = dict(df.dtypes.astype(str))
        fallas += not check("ids enteros", tipos["numero_de_cliente"] == "int64" and tipos["foto_mes"] == "int64", tipos)
        fallas += not check("el resto decimal, aunque venga entero", tipos["ctrx_quarter"] == "float64", tipos)
        fallas += not check("el vacio queda NaN", df.mcuentas_saldo.isna().sum() == 1)
        fallas += not check("sin alertas", alertas == [], alertas)

    print("\nTexto en una columna numerica")
    df, alertas, error = correr(SANO.replace("1000.5", "abc").replace("-20", "$1.234.5"))
    fallas += not check("no corta", error is None, error)
    if df is not None:
        fallas += not check("la columna sigue siendo numerica", str(df.mcuentas_saldo.dtype) == "float64")
        fallas += not check("los dos valores rotos quedan vacios", df.mcuentas_saldo.isna().sum() == 3)
        fallas += not check("una alerta que nombra la columna",
                            len(alertas) == 1 and "mcuentas_saldo" in alertas[0] and "2 valores" in alertas[0], alertas)

    print("\nNA al estilo R cuenta como vacio, no como roto")
    df, alertas, error = correr(SANO.replace("1000.5", "NA"))
    fallas += not check("sin alertas", error is None and alertas == [], error or alertas)

    print("\nUn id que no es numero")
    _, _, error = correr(SANO.replace("\n2,", "\nX2,"))
    fallas += not check("corta nombrando numero_de_cliente", error is not None and "numero_de_cliente" in error, error)

    print("\nfoto_mes con otro formato")
    _, _, error = correr(SANO.replace("202007", "2020-07"))
    fallas += not check("corta nombrando foto_mes", error is not None and "foto_mes" in error, error)

    print("\nLa clase pasa sin tocar, para que paso02 la vea")
    df, _, error = correr(SANO.replace("ctrx_quarter\n", "ctrx_quarter,clase_ternaria\n")
                          .replace(",5\n", ",5,CONTINUA\n").replace(",3\n", ",3,BAJA+2\n").replace(",0\n", ",0,\n"))
    fallas += not check("no corta en paso01", error is None, error)
    if df is not None:
        fallas += not check("clase_ternaria sigue siendo texto", df.clase_ternaria.iloc[1] == "BAJA+2")

    print("\nSeparador punto y coma")
    df, _, error = correr(SANO.replace(",", ";"))
    fallas += not check("no corta aca (lo explica paso02)", error is None, error)
    if df is not None:
        fallas += not check("queda una sola columna", len(df.columns) == 1, list(df.columns))

    print("\nArchivo que no es un csv")
    df, _, error = correr("\x00\x01\x02 PK zip binario \xff")
    fallas += not check("corta, o pasa sin ids y paso02 lo frena",
                        error is not None or "numero_de_cliente" not in df.columns, error)

    config.INPUT, config.HISTORIA, config.BACKUP = guardado
    print("\nTODO OK" if not fallas else f"\n{fallas} FALLAS")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
