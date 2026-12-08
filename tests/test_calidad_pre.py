"""Prueba las guardas de paso02 con archivos rotos a proposito.

El jueves entran tres meses que nunca vimos, armados por otra gente. paso02 es
lo unico que esta entre ese archivo y seis minutos de pipeline, asi que las
formas tipicas de que un csv venga mal tienen que estar probadas y no
supuestas.

    python3 tests/test_calidad_pre.py
"""
import pathlib
import sys
import tempfile

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from src import config                                   # noqa: E402
from src import paso02_calidad_pre as p2                 # noqa: E402

MES = 202007


def mes_sano(periodo=MES, filas=50):
    return pd.DataFrame({
        "numero_de_cliente": range(filas),
        "foto_mes": [periodo] * filas,
        "mcuentas_saldo": [1000.0] * filas,
        "ctrx_quarter": [5] * filas,
    })


def correr(df, periodo=MES):
    """Escribe el parquet donde paso02 lo va a buscar y lo corre.

    Devuelve (alertas, None) si paso, o (None, mensaje) si corto.
    """
    tmp = pathlib.Path(tempfile.mkdtemp())
    config.HISTORIA = tmp
    config.DB = tmp / "test.duckdb"
    ctx = config.Contexto(periodo=periodo)
    df.to_parquet(tmp / f"{periodo}.parquet")
    try:
        p2.run(ctx)
        return ctx.alertas, None
    except config.ErrorBloqueante as e:
        return None, str(e)


def check(nombre, obtenido, esperado):
    ok = obtenido == esperado
    print(f"  {'ok  ' if ok else 'FALLA'} {nombre}")
    if not ok:
        print(f"        esperaba {esperado!r}, obtuvo {obtenido!r}")
    return ok


def corta_diciendo(nombre, df, pedazo, periodo=MES):
    """Tiene que cortar, y el mensaje tiene que contener `pedazo`."""
    alertas, error = correr(df, periodo)
    if error is None:
        print(f"  FALLA {nombre}: NO corto (alertas: {alertas})")
        return False
    ok = pedazo.lower() in error.lower()
    print(f"  {'ok  ' if ok else 'FALLA'} {nombre}")
    if not ok:
        print(f"        el mensaje no menciona {pedazo!r}: {error}")
    return ok


def main() -> int:
    guardado_h, guardado_db = config.HISTORIA, config.DB
    fallas = 0

    print("Un mes sano pasa")
    alertas, error = correr(mes_sano())
    fallas += not check("no corta", error, None)
    fallas += not check("sin alertas", alertas, [])

    print("\nEl csv con el separador equivocado")
    # duckdb con sep=',' sobre un archivo de punto y coma devuelve UNA columna
    # con todo adentro. Este era el caso que salia por AttributeError.
    una_sola = pd.DataFrame({"numero_de_cliente;foto_mes;mcuentas_saldo": ["1;202007;1000"] * 10})
    fallas += not corta_diciendo("dice que falta numero_de_cliente", una_sola, "numero_de_cliente")
    fallas += not corta_diciendo("y explica lo del separador", una_sola, "separado por comas")

    print("\nFalta una columna clave")
    sin_foto = mes_sano().drop(columns=["foto_mes"])
    fallas += not corta_diciendo("sin foto_mes corta", sin_foto, "foto_mes")

    print("\nEl archivo no es el mes que dice el nombre")
    # Se llama 202007.csv pero adentro dice 202006: el FE lo arma igual y recien
    # falla 35 s despues, en paso03.
    fallas += not corta_diciendo("nombre y foto_mes no coinciden",
                                 mes_sano(periodo=202006), "foto_mes")

    print("\nfoto_mes con un formato que no es yyyymm")
    con_guion = mes_sano()
    con_guion["foto_mes"] = "2020-07"
    fallas += not corta_diciendo("dice que espera 202007", con_guion, "202007")

    print("\nVarios meses en el mismo archivo")
    mezcla = pd.concat([mes_sano(202007, 10), mes_sano(202006, 10)], ignore_index=True)
    fallas += not corta_diciendo("un mes por archivo", mezcla, "un mes por archivo")

    print("\nLo que ya andaba, que tiene que seguir andando")
    fallas += not corta_diciendo("archivo vacio", mes_sano(filas=0), "ni una fila")

    con_clase = mes_sano()
    con_clase["clase_ternaria"] = "CONTINUA"
    fallas += not corta_diciendo("el input no puede traer la clase", con_clase, "clase")

    repetido = mes_sano(filas=10)
    repetido.loc[5, "numero_de_cliente"] = 0
    fallas += not corta_diciendo("clientes repetidos", repetido, "repetidos")

    config.HISTORIA, config.DB = guardado_h, guardado_db
    print(f"\n{'TODO OK' if not fallas else str(fallas) + ' FALLAS'}")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
