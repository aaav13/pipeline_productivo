"""Prueba la regla campeon-retador con casos armados a mano.

No entrena nada: arma una base de datos de juguete y le pregunta a la regla
que haria. Corre en segundos y es lo unico que nos avisa si alguien afloja el
veto sin darse cuenta.

    python3 tests/test_campeon.py
"""
import sys, tempfile, pathlib
import numpy as np, duckdb

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from src import config
from src import paso05_score as p5

E1, E2 = p5.E1, p5.E2
N = 100_000          # clientes del mes


def salida(tasa):
    """Una salida sintetica que manda a esa fraccion de la cartera."""
    env = np.zeros(N, dtype=int); env[: int(tasa * N)] = 1
    return (np.full(N, 0.01), env)


def base(scores=(), ganancias=(), campeon_previo=None):
    """Base de juguete. scores: (periodo, estrategia, tasa). ganancias: (estrategia, g) x mes."""
    f = pathlib.Path(tempfile.mkdtemp()) / "test.duckdb"
    con = duckdb.connect(str(f))
    con.execute("CREATE TABLE scores (periodo INT, numero_de_cliente BIGINT, estrategia VARCHAR, "
                "probabilidad DOUBLE, enviar INTEGER, campeon BOOLEAN)")
    con.execute("CREATE TABLE ganancia (periodo INT, estrategia VARCHAR, enviados INT, aciertos INT, "
                "ganancia DOUBLE, techo DOUBLE, baja2_total INT)")
    con.execute("CREATE TABLE corridas (periodo INT, campeon VARCHAR)")
    for per, est, tasa in scores:          # 1000 filas alcanzan para una mediana
        for i in range(1000):
            con.execute("INSERT INTO scores VALUES (?,?,?,?,?,?)",
                        [per, i, est, 0.01, 1 if i < int(tasa * 1000) else 0, False])
    for per, est, g in ganancias:
        con.execute("INSERT INTO ganancia VALUES (?,?,?,?,?,?,?)", [per, est, 0, 0, g, 0.0, 0])
    if campeon_previo:
        con.execute("INSERT INTO corridas VALUES (?,?)", [201912, campeon_previo])
    con.close()
    config.DB = f
    return f


def check(nombre, obtenido, esperado):
    ok = obtenido == esperado
    print(f"  {'OK  ' if ok else 'FALLA'} {nombre}")
    if not ok:
        print(f"        esperaba {esperado!r}, obtuvo {obtenido!r}")
    return ok


def main():
    guardado, fallas = config.DB, 0
    print("regla campeon-retador\n")

    # 1. Mes 1: no hay nada cerrado. Nadie puede destronar a nadie.
    base()
    est, motivo, vetos = p5.elegir_campeon(202001, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("sin historial manda el default", est, config.CAMPEON_POR_DEFECTO)
    fallas += not check("  sin vetos", vetos, {})

    # 2. El caso de 202006 que medimos: el modelo viejo pasa a mandar al 27%.
    base(ganancias=[(202001, E1, 246_510_000), (202001, E2, 249_507_500),
                    (202002, E1, 100_000_000), (202002, E2, 900_000_000)],
         campeon_previo=E1)
    est, motivo, vetos = p5.elegir_campeon(202006, {E1: salida(.032), E2: salida(.27)})
    fallas += not check("veto absoluto: E2 vetada pese a ganar 3x", est, E1)
    fallas += not check("  y queda registrado", list(vetos), [E2])

    # 3. Veto relativo: 7% esta por debajo del tope, pero es 2,3x su propia historia.
    base(scores=[(202001, E2, .030), (202002, E2, .031)],
         ganancias=[(202001, E1, 100.0), (202001, E2, 900.0),
                    (202002, E1, 100.0), (202002, E2, 900.0)], campeon_previo=E1)
    est, motivo, vetos = p5.elegir_campeon(202003, {E1: salida(.032), E2: salida(.070)})
    fallas += not check("veto relativo: 7% contra 3% propio", est, E1)

    # 4. El caso real de 202001: E2 gano por 1,2%. Eso es ruido, no destrona.
    base(ganancias=[(202001, E1, 246_510_000), (202001, E2, 249_507_500),
                    (202002, E1, 246_510_000), (202002, E2, 249_507_500)], campeon_previo=E1)
    est, motivo, vetos = p5.elegir_campeon(202003, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("1,2% de ventaja no destrona (caso 202001)", est, E1)
    fallas += not check("  y lo dice", "empatar no destrona" in motivo, True)

    # 5. Ventaja de verdad, estando sano: ahi si cambia.
    base(ganancias=[(202001, E1, 100_000_000), (202001, E2, 150_000_000),
                    (202002, E1, 100_000_000), (202002, E2, 150_000_000)], campeon_previo=E1)
    est, motivo, vetos = p5.elegir_campeon(202003, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("50% de ventaja si destrona", est, E2)

    # 6. El incumbente se descalibra: lo reemplaza el sano aunque gane menos.
    base(ganancias=[(202001, E1, 900_000_000), (202001, E2, 100_000_000),
                    (202002, E1, 900_000_000), (202002, E2, 100_000_000)], campeon_previo=E1)
    est, motivo, vetos = p5.elegir_campeon(202003, {E1: salida(.30), E2: salida(.030)})
    fallas += not check("incumbente vetado: pasa al sano", est, E2)

    # 7. Las dos se rompen el mismo mes. No hay a quien recurrir: sigue el incumbente y se avisa.
    base(campeon_previo=E2)
    est, motivo, vetos = p5.elegir_campeon(202003, {E1: salida(.30), E2: salida(.40)})
    fallas += not check("todas vetadas: sigue el incumbente", est, E2)
    fallas += not check("  con las dos vetadas", len(vetos), 2)

    # 8. Un solo mes cerrado: todavia no alcanza para mover nada.
    base(ganancias=[(202001, E1, 100_000_000), (202001, E2, 900_000_000)], campeon_previo=E1)
    est, motivo, vetos = p5.elegir_campeon(202002, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("1 mes cerrado no alcanza", est, E1)

    config.DB = guardado
    print(f"\n{'TODO OK' if not fallas else str(fallas) + ' FALLAS'}")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
