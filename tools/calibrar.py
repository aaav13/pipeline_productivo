"""Calibrar la probabilidad: alcanza con recalibrar, o hay que reentrenar?

corte_probabilidad.py dejo dos cosas medidas:
  - el umbral deducido (P(BAJA+2) > 2,5%) empata con el top-k tuneado,
    pero solo encima del modelo reentrenado;
  - sobre el modelo estatico revienta en 202006, porque sus probabilidades
    se podrieron: promete 5,4% y la realidad es 1,3%, asi que manda 39.386
    clientes en vez de 4.800.

La pregunta que sigue es economica, no estadistica. Reentrenar cuesta; poner
una curva de calibracion arriba de un modelo viejo no cuesta casi nada. Si
recalibrar mensualmente arregla el estatico, el pipeline productivo puede
reentrenar poco y recalibrar siempre.

Cinco variantes, todas cortando en 2,5%:
  A analitico    estatico, desinflado analitico del undersampling
  A iso fija     estatico, isotonica ajustada UNA VEZ en 201910 (nunca se toca)
  A iso mensual  estatico, isotonica reajustada cada mes en M-2   <- el arreglo barato
  B analitico    reentrenado, desinflado analitico
  B iso mensual  reentrenado, isotonica reajustada cada mes en M-2

M-2 porque la clase de un mes se conoce dos meses despues: es lo ultimo
etiquetado que el operador tendria sobre la mesa ese dia.
"""
import os, time
import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.isotonic import IsotonicRegression

FEATS = "/home/ds/datasets/features_201901_202006.parquet"
SALIDA = "/home/ds/modelo/corte"          # reusa las predicciones ya cacheadas

GANANCIA_ACIERTO = 1_072_500
COSTO_ESTIMULO = 27_500
EQUILIBRIO = COSTO_ESTIMULO / (GANANCIA_ACIERTO + COSTO_ESTIMULO)
RETENCION = 0.2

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
    global _UNIVERSO
    if _UNIVERSO is None:
        u = pd.read_parquet(FEATS, columns=["numero_de_cliente", "mes_idx"])
        _UNIVERSO = u.sort_values(["numero_de_cliente", "mes_idx"]).reset_index(drop=True)
    s = pd.Series(np.random.default_rng(semilla).random(len(_UNIVERSO)),
                  index=pd.MultiIndex.from_frame(_UNIVERSO))
    return s.reindex(pd.MultiIndex.from_frame(df[["numero_de_cliente", "mes_idx"]])).to_numpy()


def desinflar(p, s=RETENCION):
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


def puntuar(etiqueta, meses_train, meses_puntuar):
    """Probabilidad CRUDA (sin desinflar) por mes. Reusa el cache de corte/."""
    meses = sorted(set(meses_train) | set(meses_puntuar))
    df = pd.read_parquet(FEATS, filters=[("foto_mes", "in", meses)]).reset_index(drop=True)
    cols = [c for c in df.columns if c not in FUERA]
    es_train = df.foto_mes.isin(meses_train).to_numpy()
    clase = df.clase_ternaria.to_numpy()
    y = (clase == "BAJA+2")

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
        print("    semilla %d  %.0fs" % (s, time.time() - t), flush=True)
    cruda = np.mean(ps, axis=0)
    return {mes: (clase[(df.foto_mes == mes).to_numpy()], cruda[(df.foto_mes == mes).to_numpy()])
            for mes in meses_puntuar}


def ajustar_iso(clase, p_cruda):
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    iso.fit(np.asarray(p_cruda, dtype="float64"), (np.asarray(clase) == "BAJA+2").astype(float))
    return iso


def menos(mes, k):
    i = (mes // 100) * 12 + (mes % 100) - 1 - k
    return (i // 12) * 100 + (i % 12) + 1


def medir(mes, variante, clase, p_final, techo):
    env = (np.asarray(p_final) > EQUILIBRIO)
    return {"mes": mes, "variante": variante, "n": int(env.sum()),
            "ganancia": ganancia(clase, env), "techo": techo,
            "promete": float(np.asarray(p_final)[env].mean()) if env.any() else np.nan,
            "cumple": float((np.asarray(clase)[env] == "BAJA+2").mean()) if env.any() else np.nan}


def main():
    print("umbral: P(BAJA+2) > %.4f\n" % EQUILIBRIO, flush=True)

    # El estatico necesita puntuar todos los M-2, incluido 201911.
    meses_a = sorted(set([A_VALID, 201911] + MESES_TEST + [menos(m, 2) for m in MESES_TEST]))
    print("=== A estatico: entrena %s, puntua %s ===" % (A_TRAIN, meses_a), flush=True)
    res_a = puntuar("A2", A_TRAIN, meses_a)

    iso_fria = ajustar_iso(*res_a[A_VALID])
    ks, g = curva(*res_a[A_VALID])
    k_a = int(ks[int(np.argmax(g))])
    print("  isotonica fria ajustada en %d; top-k de A: %d" % (A_VALID, k_a), flush=True)

    filas, topk = [], []
    for mes in MESES_TEST:
        tr = [menos(mes, k) for k in (5, 4, 3)]
        va = menos(mes, 2)
        print("\n=== %d  (B entrena %s, calibra en %d) ===" % (mes, tr, va), flush=True)
        res_b = puntuar("B_%d" % mes, tr, [va, mes])

        clase_a, pa = res_a[mes]
        clase_b, pb = res_b[mes]
        techo_a = float(np.max(curva(clase_a, pa)[1]))
        techo_b = float(np.max(curva(clase_b, pb)[1]))

        iso_a_mes = ajustar_iso(*res_a[va])      # modelo viejo, curva nueva
        iso_b_mes = ajustar_iso(*res_b[va])      # modelo nuevo, curva nueva

        filas += [
            medir(mes, "A analitico",   clase_a, desinflar(pa),             techo_a),
            medir(mes, "A iso fija",    clase_a, iso_fria.predict(pa),      techo_a),
            medir(mes, "A iso mensual", clase_a, iso_a_mes.predict(pa),     techo_a),
            medir(mes, "B analitico",   clase_b, desinflar(pb),             techo_b),
            medir(mes, "B iso mensual", clase_b, iso_b_mes.predict(pb),     techo_b),
        ]

        ksb, gb = curva(*res_b[va])
        k_b = int(ksb[int(np.argmax(gb))])
        for et, clase, p, k, techo in (("A", clase_a, pa, k_a, techo_a),
                                       ("B", clase_b, pb, k_b, techo_b)):
            env = np.zeros(len(p), bool)
            env[np.argsort(-p, kind="stable")[:k]] = True
            topk.append({"mes": mes, "variante": "%s top-k tuneado" % et,
                         "n": k, "ganancia": ganancia(clase, env), "techo": techo,
                         "promete": np.nan, "cumple": np.nan})

    t = pd.DataFrame(filas + topk)
    t.to_csv(SALIDA + "/calibracion.csv", index=False)

    print("\n\n================= CALIBRACION =================")
    orden = ["A analitico", "A iso fija", "A iso mensual", "A top-k tuneado",
             "B analitico", "B iso mensual", "B top-k tuneado"]

    print("\n-- ganancia por mes (millones) --")
    g = t.pivot(index="mes", columns="variante", values="ganancia")[orden] / 1e6
    print(g.round(1).to_string())

    print("\n-- clientes estimulados por mes --")
    n = t.pivot(index="mes", columns="variante", values="n")[orden]
    print(n.to_string())

    print("\n-- total de los 7 meses --")
    tot = t.groupby("variante").ganancia.sum().reindex(orden)
    techo_a = t[t.variante == "A analitico"].techo.sum()
    techo_b = t[t.variante == "B analitico"].techo.sum()
    for v in orden:
        techo = techo_a if v.startswith("A") else techo_b
        print("  %-16s %15s   %3.0f%% de su techo" % (v, format(int(tot[v]), ",d"), 100 * tot[v] / techo))
    print("  %-16s %15s" % ("techo A", format(int(techo_a), ",d")))
    print("  %-16s %15s" % ("techo B", format(int(techo_b), ",d")))

    print("\n-- calibracion: promete vs cumple, entre los estimulados (%) --")
    c = t[t.variante.isin(["A analitico", "A iso mensual", "B iso mensual"])].copy()
    for col in ("promete", "cumple"):
        c[col] = (100 * c[col]).round(1)
    print(c.pivot(index="mes", columns="variante", values=["promete", "cumple"]).to_string())


if __name__ == "__main__":
    main()
