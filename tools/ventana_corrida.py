"""Ventana corrida: el estatico contra el que se reentrena, mes a mes.

Para cada mes M que se puntua:
  A  siempre el mismo modelo: entrena 201907-201909, corte elegido en 201910.
  B  se reentrena: entrena [M-5, M-4, M-3], corte elegido en M-2.

Por que M-2 y no M-1: la clase del mes X se conoce recien cuando llega X+2.
Parado en M, lo ultimo etiquetado que existe es M-2. B no usa nada que el
operador real no tendria sobre la mesa ese dia.

En M=201912 los dos esquemas coinciden por construccion: sirve de control.
foto_mes NO entra como variable.
"""
import json, os, time
import numpy as np
import pandas as pd
import lightgbm as lgb

FEATS = "/home/ds/datasets/features_201901_202006.parquet"
SALIDA = "/home/ds/modelo/ventana"

GANANCIA_ACIERTO = 1_072_500
COSTO_ESTIMULO = 27_500
PESO_BAJA1 = 0.5
UNDERSAMPLING = 0.2
SEMILLAS = (800011, 800029, 800053)
MESES_TEST = [201912, 202001, 202002, 202003, 202004, 202005, 202006]
A_TRAIN, A_VALID = [201907, 201908, 201909], 201910

PARAMS = dict(objective="binary", learning_rate=0.027, num_leaves=31,
              min_data_in_leaf=200, feature_fraction=0.5, max_bin=255,
              verbosity=-1, num_threads=8)
RONDAS = 500
FUERA = ("clase_ternaria", "numero_de_cliente", "mes_idx", "foto_mes")


def menos(mes, k):
    i = (mes // 100) * 12 + (mes % 100) - 1 - k
    return (i // 12) * 100 + (i % 12) + 1


def ganancia(clase, enviar):
    acierto = np.asarray(clase) == "BAJA+2"
    e = np.asarray(enviar).astype(bool)
    return float(GANANCIA_ACIERTO * (e & acierto).sum() - COSTO_ESTIMULO * (e & ~acierto).sum())


def curva(clase, prob, pasos=400):
    orden = np.argsort(-np.asarray(prob), kind="stable")
    paga = np.asarray(clase)[orden] == "BAJA+2"
    acum = np.cumsum(np.where(paga, GANANCIA_ACIERTO, -COSTO_ESTIMULO))
    ks = np.unique(np.linspace(1, len(acum), pasos).astype(int)) - 1
    return ks + 1, acum[ks]


def entrenar_y_puntuar(etiqueta, meses_train, meses_puntuar):
    """Devuelve {mes: (clase, prob promedio de las semillas)}."""
    df = pd.read_parquet(FEATS, filters=[("foto_mes", "in", sorted(set(meses_train) | set(meses_puntuar)))])
    df = df.reset_index(drop=True)
    cols = [c for c in df.columns if c not in FUERA]
    es_train = df.foto_mes.isin(meses_train).to_numpy()
    clase = df.clase_ternaria.to_numpy()
    positivo = np.isin(clase, ["BAJA+1", "BAJA+2"])

    ps = []
    for s in SEMILLAS:
        cache = "%s/%s_%d.npy" % (SALIDA, etiqueta, s)
        if os.path.exists(cache):
            ps.append(np.load(cache))
            continue
        t = time.time()
        rng = np.random.default_rng(s)
        keep = es_train & (positivo | (rng.random(len(df)) < UNDERSAMPLING))
        y = positivo[keep].astype(int)
        w = np.where(clase[keep] == "BAJA+1", PESO_BAJA1, 1.0)
        m = lgb.train({**PARAMS, "seed": int(s)},
                      lgb.Dataset(df.loc[keep, cols], label=y, weight=w), num_boost_round=RONDAS)
        p = m.predict(df[cols]).astype("float32")
        np.save(cache, p)
        ps.append(p)
        print("    semilla %d  %.0fs" % (s, time.time() - t), flush=True)
    prob = np.mean(ps, axis=0)
    return {mes: (clase[(df.foto_mes == mes).to_numpy()], prob[(df.foto_mes == mes).to_numpy()])
            for mes in meses_puntuar}


def main():
    os.makedirs(SALIDA, exist_ok=True)
    filas = []

    print("=== A estatico: entrena %s, corte en %d ===" % (A_TRAIN, A_VALID), flush=True)
    res_a = entrenar_y_puntuar("A", A_TRAIN, [A_VALID] + MESES_TEST)
    ks, g = curva(*res_a[A_VALID])
    corte_a = int(ks[int(np.argmax(g))])
    print("  corte de A: %d" % corte_a, flush=True)

    for mes in MESES_TEST:
        print("\n=== B para %d: entrena %s, corte en %d ==="
              % (mes, [menos(mes, k) for k in (5, 4, 3)], menos(mes, 2)), flush=True)
        tr = [menos(mes, k) for k in (5, 4, 3)]
        va = menos(mes, 2)
        res_b = entrenar_y_puntuar("B_%d" % mes, tr, [va, mes])
        ks, g = curva(*res_b[va])
        corte_b = int(ks[int(np.argmax(g))])

        for etiqueta, (clase, prob), corte in (("A_estatico", res_a[mes], corte_a),
                                               ("B_reentrena", res_b[mes], corte_b)):
            env = np.zeros(len(prob), int)
            env[np.argsort(-prob, kind="stable")[:corte]] = 1
            kk, gg = curva(clase, prob)
            filas.append({"mes": mes, "modelo": etiqueta, "corte": corte,
                          "ganancia": ganancia(clase, env),
                          "corte_optimo": int(kk[int(np.argmax(gg))]),
                          "ganancia_optima": float(np.max(gg)),
                          "baja2": int((clase == "BAJA+2").sum())})

    t = pd.DataFrame(filas)
    t.to_csv(SALIDA + "/ventana.csv", index=False)
    print("\n\n================ VENTANA CORRIDA ================")
    piv = t.pivot(index="mes", columns="modelo", values="ganancia")
    piv["B vs A"] = (piv["B_reentrena"] / piv["A_estatico"] - 1).map(lambda v: "%+.0f%%" % (100 * v))
    for c in ("A_estatico", "B_reentrena"):
        piv[c] = piv[c].map(lambda v: format(int(v), ",d"))
    print(piv.to_string())
    print("\n-- detalle --")
    for c in ("ganancia", "ganancia_optima"):
        t[c] = t[c].map(lambda v: format(int(v), ",d"))
    print(t.to_string(index=False))


if __name__ == "__main__":
    main()
