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
PROB = 0.0045        # probabilidad media "normal", del orden de la que medimos en 2020


def salida(tasa, prob=PROB):
    """Una salida sintetica: manda a esa fraccion de la cartera, con esa probabilidad media."""
    env = np.zeros(N, dtype=int); env[: int(tasa * N)] = 1
    return (np.full(N, prob), env)


def base(scores=(), ganancias=(), campeon_previo=None):
    """Base de juguete.

    scores:    (periodo, estrategia, tasa) o (periodo, estrategia, tasa, prob)
    ganancias: (periodo, estrategia, ganancia)
    """
    f = pathlib.Path(tempfile.mkdtemp()) / "test.duckdb"
    con = duckdb.connect(str(f))
    con.execute("CREATE TABLE scores (periodo INT, numero_de_cliente BIGINT, estrategia VARCHAR, "
                "probabilidad DOUBLE, enviar INTEGER, campeon BOOLEAN)")
    con.execute("CREATE TABLE ganancia (periodo INT, estrategia VARCHAR, enviados INT, aciertos INT, "
                "ganancia DOUBLE, techo DOUBLE, baja2_total INT)")
    con.execute("CREATE TABLE corridas (periodo INT, campeon VARCHAR)")
    for fila in scores:                    # 1000 filas alcanzan para una mediana
        per, est, tasa = fila[0], fila[1], fila[2]
        prob = fila[3] if len(fila) > 3 else PROB
        for i in range(1000):
            con.execute("INSERT INTO scores VALUES (?,?,?,?,?,?)",
                        [per, i, est, prob, 1 if i < int(tasa * 1000) else 0, False])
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

    # ---------------------------------------------------- arranque y margen

    # 1. Mes 1: no hay nada cerrado. Nadie puede destronar a nadie.
    base()
    est, motivo, vetos, avisos = p5.elegir_campeon(202001, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("sin historial manda el default", est, config.CAMPEON_POR_DEFECTO)
    fallas += not check("  sin vetos", vetos, {})
    fallas += not check("  sin avisos", avisos, {})

    # 2. El caso de 202006 que medimos: el modelo viejo pasa a mandar al 27%.
    base(ganancias=[(202001, E1, 246_510_000), (202001, E2, 249_507_500),
                    (202002, E1, 100_000_000), (202002, E2, 900_000_000)],
         campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(202006, {E1: salida(.032), E2: salida(.27)})
    fallas += not check("veto absoluto por tasa: E2 vetada pese a ganar 3x", est, E1)
    fallas += not check("  y queda registrado", list(vetos), [E2])

    # 3. Veto relativo por tasa: 7% esta por debajo del tope, pero es 2,3x su propia historia.
    base(scores=[(202001, E2, .030), (202002, E2, .031)],
         ganancias=[(202001, E1, 100.0), (202001, E2, 900.0),
                    (202002, E1, 100.0), (202002, E2, 900.0)], campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(202003, {E1: salida(.032), E2: salida(.070)})
    fallas += not check("veto relativo por tasa: 7% contra 3% propio", est, E1)

    # 4. El caso real de 202001: E2 gano por 1,2%. Eso es ruido, no destrona.
    base(ganancias=[(202001, E1, 246_510_000), (202001, E2, 249_507_500),
                    (202002, E1, 246_510_000), (202002, E2, 249_507_500)], campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(202003, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("1,2% de ventaja no destrona (caso 202001)", est, E1)
    fallas += not check("  y lo dice", "empatar no destrona" in motivo, True)

    # 5. Ventaja de verdad, estando sano: ahi si cambia.
    base(ganancias=[(202001, E1, 100_000_000), (202001, E2, 150_000_000),
                    (202002, E1, 100_000_000), (202002, E2, 150_000_000)], campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(202003, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("50% de ventaja si destrona", est, E2)

    # 6. El incumbente se descalibra: lo reemplaza el sano aunque gane menos.
    base(ganancias=[(202001, E1, 900_000_000), (202001, E2, 100_000_000),
                    (202002, E1, 900_000_000), (202002, E2, 100_000_000)], campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(202003, {E1: salida(.30), E2: salida(.030)})
    fallas += not check("incumbente vetado: pasa al sano", est, E2)

    # 7. Las dos se rompen el mismo mes. No hay a quien recurrir: sigue el incumbente y se avisa.
    base(campeon_previo=E2)
    est, motivo, vetos, avisos = p5.elegir_campeon(202003, {E1: salida(.30), E2: salida(.40)})
    fallas += not check("todas vetadas: sigue el incumbente", est, E2)
    fallas += not check("  con las dos vetadas", len(vetos), 2)

    # 8. Un solo mes cerrado: todavia no alcanza para mover nada.
    base(ganancias=[(202001, E1, 100_000_000), (202001, E2, 900_000_000)], campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(202002, {E1: salida(.032), E2: salida(.030)})
    fallas += not check("1 mes cerrado no alcanza", est, E1)

    # ------------------------------------- veto por probabilidad (hallazgos §14.4)

    # 9. El caso real de E2 en 202006. Es el que la regla vieja no podia ver: E2
    #    manda un top-k congelado, asi que su TASA es la misma todos los meses y
    #    ningun veto por tasa se dispara nunca. Lo que se corrio es la
    #    probabilidad: 1,82% contra 0,45% de su propia historia.
    hist_e2 = [(p, E2, .029, .0045) for p in (202001, 202002, 202003, 202004, 202005)]
    hist_e1 = [(p, E1, .031, .0044) for p in (202001, 202002, 202003, 202004, 202005)]
    gan = [(p, E1, 100_000_000) for p in (202001, 202002)] + \
          [(p, E2, 900_000_000) for p in (202001, 202002)]
    base(scores=hist_e2 + hist_e1, ganancias=gan, campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(
        202006, {E1: salida(.031, .0044), E2: salida(.029, .0182)})
    fallas += not check("E2 con top-k congelado y prob 4x: vetada", list(vetos), [E2])
    fallas += not check("  el motivo habla de la probabilidad",
                       "probabilidad media" in vetos.get(E2, ""), True)
    fallas += not check("  y no se la corona aunque gane 9x", est, E1)
    fallas += not check("  el motivo aclara que la comparacion excluyo a la vetada",
                       "quedo afuera por veto" in motivo, True)

    # 9b. Control del caso 9: con la MISMA tasa y la probabilidad normal, no hay veto.
    #     O sea que lo que disparo el veto fue la probabilidad y nada mas.
    base(scores=hist_e2 + hist_e1, ganancias=gan, campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(
        202006, {E1: salida(.031, .0044), E2: salida(.029, .0045)})
    fallas += not check("  control: misma tasa y prob normal, sin veto", vetos, {})
    fallas += not check("  y ahi si destrona", est, E2)

    # 10. Veto absoluto por probabilidad: 3% de media esta arriba del punto de
    #     equilibrio (2,5%), o sea que el modelo dice que conviene estimular al
    #     cliente promedio. Eso es absurdo y no necesita historia para saberlo.
    base(campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(202001, {E1: salida(.032), E2: salida(.030, .03)})
    fallas += not check("veto absoluto por probabilidad, sin historia", list(vetos), [E2])

    # ------------------------------- la asimetria: bajar avisa, no veta (§14.3)

    # 11. El caso real de E1 en 202005: mando 2.610 clientes, probabilidad media
    #     0,21% contra 0,44% de su historia. No se veta, porque en un mes con
    #     menos bajas de verdad eso es lo correcto. Se avisa.
    #     Las ganancias van casi empatadas a proposito (E2 arriba por 2%, como
    #     en el mes real) para que el campeon no se mueva por otro motivo y lo
    #     unico que se este midiendo sea el aviso.
    gan_empate = [(p, E1, 100_000_000) for p in (202001, 202002)] + \
                 [(p, E2, 102_000_000) for p in (202001, 202002)]
    base(scores=hist_e1, ganancias=gan_empate, campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(
        202006, {E1: salida(.017, .0021), E2: salida(.029, .0045)})
    fallas += not check("prob a la mitad: NO veta", vetos, {})
    fallas += not check("  avisa", list(avisos), [E1])
    fallas += not check("  sigue siendo campeona", est, E1)
    fallas += not check("  y el aviso dice cuando se va a saber",
                       str(config.menos(202006, -2)) in avisos.get(E1, ""), True)

    # 12. Una caida moderada no avisa: no queremos un aviso todos los meses.
    base(scores=hist_e1, ganancias=gan_empate, campeon_previo=E1)
    est, motivo, vetos, avisos = p5.elegir_campeon(
        202006, {E1: salida(.025, .0031), E2: salida(.029, .0045)})
    fallas += not check("caida del 30%: ni veto ni aviso", (vetos, avisos), ({}, {}))

    config.DB = guardado
    print(f"\n{'TODO OK' if not fallas else str(fallas) + ' FALLAS'}")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
