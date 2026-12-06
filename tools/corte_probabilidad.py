"""El corte no se tunea, se deduce: umbral de probabilidad contra top-k.

La consigna fija el punto de equilibrio: estimular paga mientras
P(BAJA+2) > COSTO_ESTIMULO / (GANANCIA_ACIERTO + COSTO_ESTIMULO) = 2,5%.
No hay nada que elegir ni que validar. Pero para usarlo el modelo tiene
que devolver una probabilidad honesta de BAJA+2, y el de ventana_corrida
no la devuelve, por dos razones:

  1. su objetivo era BAJA+1 o BAJA+2 juntas (BAJA+1 con peso 0,5), y
     BAJA+1 no paga nada: economicamente es un negativo.
  2. el undersampling tira el 80% de los negativos, lo que infla las
     probabilidades. Con tasa de retencion s, odds_real = s * odds_muestra.

Asi que aca el objetivo es BAJA+2 contra todo lo demas, sin pesos, y la
probabilidad se desinfla analiticamente antes de comparar contra 2,5%.

Tambien arregla lo que delato el control de ventana_corrida: el sorteo del
undersampling usaba rng.random(len(df)), que cae sobre filas distintas segun
cuantos meses se cargaron. Ahora el sorteo esta atado al par
(numero_de_cliente, mes_idx), asi que A y B ven exactamente los mismos
negativos y en 201912 tienen que dar identico. Se verifica, no se promete.
"""
import os, time
import numpy as np
import pandas as pd
import lightgbm as lgb

FEATS = "/home/ds/datasets/features_201901_202006.parquet"
SALIDA = "/home/ds/modelo/corte"

GANANCIA_ACIERTO = 1_072_500
COSTO_ESTIMULO = 27_500
EQUILIBRIO = COSTO_ESTIMULO / (GANANCIA_ACIERTO + COSTO_ESTIMULO)   # 0,025
RETENCION = 0.2          # que fraccion de los negativos sobrevive al sorteo

SEMILLAS = (800011, 800029, 800053)
MESES_TEST = [201912, 202001, 202002, 202003, 202004, 202005, 202006]
A_TRAIN, A_VALID = [201907, 201908, 201909], 201910

PARAMS = dict(objective="binary", learning_rate=0.027, num_leaves=31,
              min_data_in_leaf=200, feature_fraction=0.5, max_bin=255,
              verbosity=-1, num_threads=8)
RONDAS = 500
FUERA = ("clase_ternaria", "numero_de_cliente", "mes_idx", "foto_mes")

_UNIVERSO = None


def sorteo(df, semilla):
    """Un numero en [0,1) por (cliente, mes), igual para todos los esquemas.

    No depende de cuantas filas ni cuantos meses se cargaron: ese era el bug.
    """
    global _UNIVERSO
    if _UNIVERSO is None:
        u = pd.read_parquet(FEATS, columns=["numero_de_cliente", "mes_idx"])
        _UNIVERSO = u.sort_values(["numero_de_cliente", "mes_idx"]).reset_index(drop=True)
    idx = pd.MultiIndex.from_frame(_UNIVERSO)
    s = pd.Series(np.random.default_rng(semilla).random(len(_UNIVERSO)), index=idx)
    pedido = pd.MultiIndex.from_frame(df[["numero_de_cliente", "mes_idx"]])
    return s.reindex(pedido).to_numpy()


def desinflar(p, s=RETENCION):
    """Deshace el undersampling: odds_real = s * odds_muestra."""
    p = np.clip(np.asarray(p, dtype="float64"), 1e-12, 1 - 1e-12)
    odds = s * p / (1.0 - p)
    return odds / (1.0 + odds)


def ganancia(clase, enviar):
    paga = np.asarray(clase) == "BAJA+2"
    e = np.asarray(enviar).astype(bool)
    return float(GANANCIA_ACIERTO * (e & paga).sum() - COSTO_ESTIMULO * (e & ~paga).sum())


def curva(clase, prob, pasos=400):
    orden = np.argsort(-np.asarray(prob), kind="stable")
    paga = np.asarray(clase)[orden] == "BAJA+2"
    acum = np.cumsum(np.where(paga, GANANCIA_ACIERTO, -COSTO_ESTIMULO))
    ks = np.unique(np.linspace(1, len(acum), pasos).astype(int)) - 1
    return ks + 1, acum[ks]


def entrenar_y_puntuar(etiqueta, meses_train, meses_puntuar):
    meses = sorted(set(meses_train) | set(meses_puntuar))
    df = pd.read_parquet(FEATS, filters=[("foto_mes", "in", meses)]).reset_index(drop=True)
    cols = [c for c in df.columns if c not in FUERA]
    es_train = df.foto_mes.isin(meses_train).to_numpy()
    clase = df.clase_ternaria.to_numpy()
    y = (clase == "BAJA+2")            # BAJA+1 es negativo: no paga

    ps = []
    for s in SEMILLAS:
        cache = "%s/%s_%d.npy" % (SALIDA, etiqueta, s)
        if os.path.exists(cache):
            ps.append(np.load(cache))
            continue
        t = time.time()
        keep = es_train & (y | (sorteo(df, s) < RETENCION))
        m = lgb.train({**PARAMS, "seed": int(s)},
                      lgb.Dataset(df.loc[keep, cols], label=y[keep].astype(int)),
                      num_boost_round=RONDAS)
        p = m.predict(df[cols]).astype("float32")
        np.save(cache, p)
        ps.append(p)
        print("    semilla %d  %.0fs  (%d filas, %d positivos)"
              % (s, time.time() - t, keep.sum(), y[keep].sum()), flush=True)
    prob = desinflar(np.mean(ps, axis=0))
    return {mes: (clase[(df.foto_mes == mes).to_numpy()], prob[(df.foto_mes == mes).to_numpy()])
            for mes in meses_puntuar}


def menos(mes, k):
    i = (mes // 100) * 12 + (mes % 100) - 1 - k
    return (i // 12) * 100 + (i % 12) + 1


def main():
    os.makedirs(SALIDA, exist_ok=True)
    print("punto de equilibrio: P(BAJA+2) > %.4f  (%.2f%%)" % (EQUILIBRIO, 100 * EQUILIBRIO), flush=True)

    print("\n=== A estatico: entrena %s, top-k elegido en %d ===" % (A_TRAIN, A_VALID), flush=True)
    res_a = entrenar_y_puntuar("A", A_TRAIN, [A_VALID] + MESES_TEST)
    ks, g = curva(*res_a[A_VALID])
    k_a = int(ks[int(np.argmax(g))])
    print("  top-k de A: %d" % k_a, flush=True)

    filas = []
    for mes in MESES_TEST:
        tr = [menos(mes, k) for k in (5, 4, 3)]
        va = menos(mes, 2)
        print("\n=== B para %d: entrena %s, top-k en %d ===" % (mes, tr, va), flush=True)
        res_b = entrenar_y_puntuar("B_%d" % mes, tr, [va, mes])
        ks, g = curva(*res_b[va])
        k_b = int(ks[int(np.argmax(g))])

        if mes == 201912:
            pa, pb = res_a[mes][1], res_b[mes][1]
            iguales = np.allclose(pa, pb, atol=1e-7)
            print("  CONTROL 201912: A y B identicos -> %s  (maxima diferencia %.2e)"
                  % (iguales, float(np.max(np.abs(pa - pb)))), flush=True)

        for etiqueta, (clase, prob), k in (("A_estatico", res_a[mes], k_a),
                                           ("B_reentrena", res_b[mes], k_b)):
            env_k = np.zeros(len(prob), int)
            env_k[np.argsort(-prob, kind="stable")[:k]] = 1
            env_p = (prob > EQUILIBRIO).astype(int)
            kk, gg = curva(clase, prob)
            enviados = env_p.astype(bool)
            filas.append({
                "mes": mes, "esquema": etiqueta,
                "k_topk": k, "g_topk": ganancia(clase, env_k),
                "n_prob": int(env_p.sum()), "g_prob": ganancia(clase, env_p),
                "k_optimo": int(kk[int(np.argmax(gg))]), "g_techo": float(np.max(gg)),
                "baja2": int((clase == "BAJA+2").sum()),
                "p_media_env": float(prob[enviados].mean()) if enviados.any() else float("nan"),
                "tasa_real_env": float((clase[enviados] == "BAJA+2").mean()) if enviados.any() else float("nan"),
            })

    t = pd.DataFrame(filas)
    t.to_csv(SALIDA + "/corte.csv", index=False)

    print("\n\n============ CORTE DEDUCIDO vs CORTE TUNEADO ============")
    print("g_prob  = corta en P(BAJA+2) > 2,5%, sin elegir nada")
    print("g_topk  = corta en el top-k que maximizo la ganancia en el mes de validacion")
    print("g_techo = lo que habria ganado con el k perfecto de ese mes\n")
    m = t.copy()
    m["% del techo (prob)"] = (100 * m.g_prob / m.g_techo).map(lambda v: "%.0f%%" % v)
    m["% del techo (topk)"] = (100 * m.g_topk / m.g_techo).map(lambda v: "%.0f%%" % v)
    for c in ("g_prob", "g_topk", "g_techo"):
        m[c] = m[c].map(lambda v: format(int(v), ",d"))
    print(m[["mes", "esquema", "baja2", "n_prob", "g_prob", "% del techo (prob)",
             "k_topk", "g_topk", "% del techo (topk)", "k_optimo"]].to_string(index=False))

    print("\n-- calibracion: si el umbral sirve, estas dos columnas se parecen --")
    c = t.copy()
    c["p_media_env"] = c.p_media_env.map(lambda v: "%.3f" % v)
    c["tasa_real_env"] = c.tasa_real_env.map(lambda v: "%.3f" % v)
    print(c[["mes", "esquema", "n_prob", "p_media_env", "tasa_real_env"]].to_string(index=False))

    print("\n-- totales de los 7 meses --")
    for e, sub in t.groupby("esquema"):
        print("  %-12s  prob %15s   topk %15s   techo %15s"
              % (e, format(int(sub.g_prob.sum()), ",d"),
                 format(int(sub.g_topk.sum()), ",d"),
                 format(int(sub.g_techo.sum()), ",d")))


if __name__ == "__main__":
    main()
