"""Calcula el AUC de los meses que se cerraron antes de que el AUC existiera.

paso06 lo guarda desde ahora, pero los meses ya cerrados tienen la columna en
NULL y en el tablero se verian como un guion. Esto los completa, sin volver a
correr el pipeline: el AUC sale de los scores que ya estan en la base y de las
tres fotos que ya estan en datos/historia.

No toca ninguna otra columna: ni la ganancia, ni el techo, ni los aciertos.

Por defecto solo DICE lo que haria. Para que lo haga de verdad: --si

    python tools/backfill_auc.py
    python tools/backfill_auc.py --si
"""
import argparse
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config                                      # noqa: E402
from src.paso06_target_lag import auc                       # noqa: E402
from src.paso05_score import _clientes                      # noqa: E402

import numpy as np                                          # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--si", action="store_true", help="hacerlo de verdad")
    a = ap.parse_args()

    if not config.DB.exists():
        print("No hay base todavia.")
        return 0

    con = duckdb.connect(str(config.DB))
    if "ganancia" not in {r[0] for r in con.sql("SHOW TABLES").fetchall()}:
        print("No hay tabla ganancia: ningun mes se cerro todavia.")
        return 0
    if "auc" not in {r[0] for r in con.sql("DESCRIBE ganancia").fetchall()}:
        print("La tabla ganancia no tiene columna auc. Corre un mes primero: paso06 la agrega.")
        return 1

    faltan = [r[0] for r in con.sql(
        "SELECT DISTINCT periodo FROM ganancia WHERE auc IS NULL ORDER BY periodo").fetchall()]
    if not faltan:
        print("Todos los meses cerrados ya tienen AUC. No hay nada que hacer.")
        return 0

    print(f"{'CALCULANDO' if a.si else 'ENSAYO (no toca nada; agregar --si)'}: {faltan}\n")

    hechos = 0
    for mes in faltan:
        # Las mismas tres fotos que usa paso06 para cerrar el mes.
        en_m2 = _clientes(mes)
        en_m1 = _clientes(config.menos(mes, -1))
        en_m0 = _clientes(config.menos(mes, -2))
        if en_m2 is None or en_m1 is None or en_m0 is None:
            print(f"  {mes}  SALTEADO: faltan fotos en datos/historia para recalcularlo")
            continue
        se_fue = np.array(sorted((en_m2 & en_m1) - en_m0))

        sc = con.sql(f"SELECT estrategia, numero_de_cliente, probabilidad "
                     f"FROM scores WHERE periodo = {mes}").df()
        if sc.empty:
            print(f"  {mes}  SALTEADO: no quedan scores de ese mes en la base")
            continue

        for est, g in sc.groupby("estrategia"):
            paga = np.isin(g.numero_de_cliente.to_numpy(), se_fue)
            v = auc(g.probabilidad.to_numpy(), paga)
            print(f"  {mes}  {est:<14} AUC {v:.4f}   ({int(paga.sum())} BAJA+2 de {len(g)})")
            if a.si:
                con.sql(f"UPDATE ganancia SET auc = {v} "
                        f"WHERE periodo = {mes} AND estrategia = '{est}'")
            hechos += 1

    con.close()
    print(f"\n{'Listo: ' + str(hechos) + ' filas actualizadas.' if a.si else 'Nada de esto se hizo. Volve a correrlo con --si.'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
