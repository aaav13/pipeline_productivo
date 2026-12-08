"""Rejuega la regla de campeona sobre los meses ya corridos.

Para que existe: cuando se toca `elegir_campeon` hay que poder contestar "¿esto
cambia alguna decision que ya tomamos?" sin volver a entrenar nada. Las
probabilidades y los envios de cada mes estan guardados en la tabla `scores`,
asi que se puede volver a preguntarle a la regla con exactamente lo que vio.

Lo importante es no hacer trampa con el tiempo. Para rejugar el mes M se arma
una copia de la base con SOLO lo que existia cuando ese mes corrio de verdad:

  scores    los meses anteriores a M (la historia de tasas y probabilidades)
  ganancia  hasta M-3, que es lo ultimo que paso06 pudo cerrar
  corridas  los meses anteriores a M (de ahi sale el incumbente)

Si se le da la base completa, el mes M ve ganancias del futuro y la respuesta
no significa nada.

    uv run tools/repasar_campeon.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

import duckdb
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config                                     # noqa: E402
from src import paso05_score as p5                         # noqa: E402


def meses_corridos(db: Path) -> list:
    con = duckdb.connect(str(db), read_only=True)
    m = [int(x) for x in con.sql("SELECT DISTINCT periodo FROM scores ORDER BY periodo").df().periodo]
    con.close()
    return m


def salidas_de(db: Path, mes: int) -> dict:
    """Lo que las estrategias dijeron ese mes, tal como quedo guardado."""
    con = duckdb.connect(str(db), read_only=True)
    d = con.sql(f"SELECT estrategia, probabilidad, enviar FROM scores "
                f"WHERE periodo = {mes} ORDER BY estrategia, numero_de_cliente").df()
    con.close()
    return {est: (g.probabilidad.to_numpy(), g.enviar.to_numpy())
            for est, g in d.groupby("estrategia")}


def base_como_estaba(db: Path, mes: int, destino: Path) -> Path:
    """Copia de la base con solo lo que existia cuando el mes corrio."""
    shutil.copy(db, destino)
    con = duckdb.connect(str(destino))
    con.sql(f"DELETE FROM scores   WHERE periodo >= {mes}")
    con.sql(f"DELETE FROM corridas WHERE periodo >= {mes}")
    # paso06 del mes anterior cerro M-3: eso es lo ultimo que esta regla pudo ver.
    con.sql(f"DELETE FROM ganancia WHERE periodo > {config.menos(mes, 3)}")
    con.close()
    return destino


def main() -> int:
    db = config.DB
    if not db.exists():
        print(f"No hay base en {db}. Hay que correr al menos un mes primero.")
        return 1

    meses = meses_corridos(db)
    print(f"base: {db}")
    print(f"meses con scores guardados: {meses}\n")

    guardado = config.DB
    tmp = Path(tempfile.mkdtemp())
    cambios = 0
    try:
        for mes in meses:
            salidas = salidas_de(db, mes)
            config.DB = base_como_estaba(db, mes, tmp / f"{mes}.duckdb")
            campeon, motivo, vetos, avisos = p5.elegir_campeon(mes, salidas)

            # lo que quedo registrado cuando corrio de verdad
            con = duckdb.connect(str(db), read_only=True)
            d = con.sql(f"SELECT campeon, motivo FROM corridas WHERE periodo = {mes}").df()
            con.close()
            antes = str(d.campeon.iloc[0]) if not d.empty else "(sin registro)"

            igual = campeon == antes
            cambios += not igual
            print(f"{mes}  campeona: {campeon:<13} {'=' if igual else '!= ' + antes}")
            print(f"        motivo: {motivo}")
            for est, razon in vetos.items():
                print(f"        VETO a {est}: {razon}")
            for est, razon in avisos.items():
                print(f"        OJO con {est}: {razon}")
            tasas = {e: f"{np.mean(v[1]):.2%}" for e, v in salidas.items()}
            probs = {e: f"{np.mean(v[0]):.3%}" for e, v in salidas.items()}
            print(f"        tasas {tasas}  probs {probs}\n")
    finally:
        config.DB = guardado
        shutil.rmtree(tmp, ignore_errors=True)

    if cambios:
        print(f"ATENCION: la regla cambia {cambios} decision(es) ya tomada(s).")
        print("Eso no esta mal por si mismo, pero hay que poder explicar cada una.")
    else:
        print("Ninguna decision ya tomada cambia: la regla nueva coincide con lo que se hizo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
