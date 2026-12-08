"""Prueba la AUC de paso06 contra casos de respuesta conocida.

Se calcula a mano (rangos de Mann-Whitney) porque sklearn no es dependencia
del proyecto. Una formula escrita a mano sin prueba es una formula que nadie
sabe si anda, y de este numero depende lo que se le muestra a la catedra.

    python3 tests/test_auc.py
"""
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from src.paso06_target_lag import auc                       # noqa: E402


def check(nombre, obtenido, esperado, tol=1e-9):
    ok = (np.isnan(obtenido) and np.isnan(esperado)) or abs(obtenido - esperado) < tol
    print(f"  {'ok  ' if ok else 'FALLA'} {nombre}")
    if not ok:
        print(f"        esperaba {esperado}, obtuvo {obtenido}")
    return ok


def main() -> int:
    f = 0
    p = np.array
    b = lambda *v: np.array(v, dtype=bool)                  # noqa: E731

    print("Casos extremos")
    # separacion perfecta: todos los que se van tienen mas probabilidad
    f += not check("orden perfecto = 1", auc(p([.1, .2, .8, .9]), b(0, 0, 1, 1)), 1.0)
    # al reves: el peor orden posible
    f += not check("orden invertido = 0", auc(p([.9, .8, .2, .1]), b(0, 0, 1, 1)), 0.0)
    # todos iguales: no distingue nada, es una moneda
    f += not check("todo empatado = 0.5", auc(p([.5, .5, .5, .5]), b(0, 1, 0, 1)), 0.5)

    print("\nUn caso chico calculado a mano")
    # prob [.1 .4 .35 .8], paga [0 0 1 1]
    # pares (negativo, positivo): (.1,.35) gana, (.1,.8) gana,
    #                             (.4,.35) pierde, (.4,.8) gana  -> 3/4
    f += not check("3 de 4 pares bien ordenados", auc(p([.1, .4, .35, .8]), b(0, 0, 1, 1)), 0.75)

    print("\nEmpates con rango promedio")
    # un positivo empatado con un negativo cuenta medio par
    # prob [.2 .2], paga [0 1] -> el unico par esta empatado -> 0.5
    f += not check("un par empatado = 0.5", auc(p([.2, .2]), b(0, 1)), 0.5)
    # prob [.1 .5 .5], paga [0 0 1]: par (.1,.5) gana, par (.5,.5) empata -> 1.5/2
    f += not check("uno gana y uno empata = 0.75", auc(p([.1, .5, .5]), b(0, 0, 1)), 0.75)

    print("\nSin positivos o sin negativos no hay AUC")
    f += not check("todos negativos = nan", auc(p([.1, .2]), b(0, 0)), float("nan"))
    f += not check("todos positivos = nan", auc(p([.1, .2]), b(1, 1)), float("nan"))

    print("\nA escala, como en la realidad")
    rng = np.random.default_rng(42)
    n = 150_000
    # el 0.35% se va, como en los datos de verdad, y la mayoria empata en casi cero
    paga = rng.random(n) < 0.0035
    prob = np.round(rng.random(n) * 0.1 + paga * 0.05, 4)   # redondeo = muchos empates
    a = auc(prob, paga)
    f += not check("queda entre 0 y 1", 0.0 < a < 1.0, True)
    f += not check("con senal, mejor que una moneda", a > 0.6, True)

    print(f"\n{'TODO OK' if not f else str(f) + ' FALLAS'}")
    return 1 if f else 0


if __name__ == "__main__":
    sys.exit(main())
