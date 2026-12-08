"""Compara dos modelos que solo se diferencian en los meses con los que aprenden.

  A  entrena con 201907-201909, elige el corte en 201910   -> nunca vio la pandemia
  B  entrena con 202001-202003, elige el corte en 202004   -> la vio

Los dos se miden con la ganancia REAL en 202005 y 202006, que ninguno vio.

Guarda las predicciones de cada semilla apenas termina: si la VM se apaga,
al relanzar sigue por la que falta.
"""
import json, os, sys, time
import numpy as np
import pandas as pd
import lightgbm as lgb

FEATS = "/home/ds/datasets/features_201901_202006.parquet"
SALIDA = "/home/ds/modelo/corridas"

GANANCIA_ACIERTO = 1_072_500
COSTO_ESTIMULO = 27_500
PESO_BAJA1 = 0.5
UNDERSAMPLING = 0.2
SEMILLAS = (800011, 800029, 800053)
TEST = [202005, 202006]

PARAMS = dict(objective="binary", learning_rate=0.027, num_leaves=31,
              min_data_in_leaf=200, feature_fraction=0.5, max_bin=255,
              verbosity=-1, num_threads=8)
RONDAS = 500

ESQUEMAS = {
    "A_estatico":   dict(train=[201907, 201908, 201909], valid=201910),
    "B_pandemia":   dict(train=[202001, 202002, 202003], valid=202004),
}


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


def cargar(meses):
    df = pd.read_parquet(FEATS, filters=[("foto_mes", "in", list(meses))])
    return df.reset_index(drop=True)


def main():
    os.makedirs(SALIDA, exist_ok=True)
    resultados = {}

    for nombre, cfg in ESQUEMAS.items():
        meses = list(cfg["train"]) + [cfg["valid"]] + TEST
        t0 = time.time()
        df = cargar(meses)
        cols = [c for c in df.columns
                if c not in ("clase_ternaria", "numero_de_cliente", "mes_idx")]
        print("\n=== %s === %d filas, %d columnas | carga %.0fs"
              % (nombre, len(df), len(cols), time.time() - t0), flush=True)

        es_train = df.foto_mes.isin(cfg["train"]).to_numpy()
        clase = df.clase_ternaria.to_numpy()
        positivo = np.isin(clase, ["BAJA+1", "BAJA+2"])

        preds = {}
        for s in SEMILLAS:
            cache = "%s/%s_%d.npy" % (SALIDA, nombre, s)
            if os.path.exists(cache):
                preds[s] = np.load(cache)
                print("  semilla %d: ya estaba" % s, flush=True)
                continue
            t = time.time()
            rng = np.random.default_rng(s)
            keep = es_train & (positivo | (rng.random(len(df)) < UNDERSAMPLING))
            y = positivo[keep].astype(int)
            w = np.where(clase[keep] == "BAJA+1", PESO_BAJA1, 1.0)
            m = lgb.train({**PARAMS, "seed": int(s)},
                          lgb.Dataset(df.loc[keep, cols], label=y, weight=w),
                          num_boost_round=RONDAS)
            p = m.predict(df[cols]).astype("float32")
            np.save(cache, p)
            preds[s] = p
            print("  semilla %d: %d filas de train, %.1f min"
                  % (s, keep.sum(), (time.time() - t) / 60), flush=True)

        prob = np.mean([preds[s] for s in SEMILLAS], axis=0)

        v = (df.foto_mes == cfg["valid"]).to_numpy()
        ks, g = curva(clase[v], prob[v])
        corte = int(ks[int(np.argmax(g))])
        print("  corte elegido en %d: %d clientes (ganancia %s)"
              % (cfg["valid"], corte, format(int(np.max(g)), ",d")), flush=True)

        resultados[nombre] = {"corte": corte, "valid": cfg["valid"],
                              "ganancia_valid": float(np.max(g)), "meses": {}}
        for mes in TEST:
            k = (df.foto_mes == mes).to_numpy()
            p_mes, c_mes = prob[k], clase[k]
            env = np.zeros(len(p_mes), int)
            env[np.argsort(-p_mes, kind="stable")[:corte]] = 1
            g_fijo = ganancia(c_mes, env)
            kk, gg = curva(c_mes, p_mes)
            resultados[nombre]["meses"][mes] = {
                "ganancia_al_corte": g_fijo,
                "corte_optimo": int(kk[int(np.argmax(gg))]),
                "ganancia_optima": float(np.max(gg)),
                "baja2": int((c_mes == "BAJA+2").sum()),
            }
        del df, preds, prob

    print("\n\n================ RESULTADO ================")
    filas = []
    for nombre, r in resultados.items():
        for mes, m in r["meses"].items():
            filas.append({"modelo": nombre, "mes": mes, "corte_usado": r["corte"],
                          "ganancia": m["ganancia_al_corte"],
                          "corte_optimo": m["corte_optimo"],
                          "ganancia_optima": m["ganancia_optima"],
                          "baja2_del_mes": m["baja2"]})
    t = pd.DataFrame(filas)
    for c in ("ganancia", "ganancia_optima"):
        t[c] = t[c].map(lambda v: format(int(v), ",d"))
    print(t.to_string(index=False))
    json.dump(resultados, open(SALIDA + "/resultados.json", "w"), indent=2)


if __name__ == "__main__":
    main()
