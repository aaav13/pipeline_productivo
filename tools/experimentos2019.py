"""Los tres experimentos de hallazgos.md, rehechos sin tocar 2020.

Las secciones 3, 4 y 5 de docs/hallazgos.md puntuaron meses de 2020, que la
consigna reserva. Esto los rehace dentro de 2019 y dice, conclusion por
conclusion, cual sobrevive. Un experimento que no se puede repetir limpio no
es evidencia, es una anecdota con numeros.

Los tres comparten los mismos modelos, por eso van en un solo archivo: entrenar
es el 95% del costo y entrenar tres veces lo mismo seria tirar media hora.

  1. REENTRENAR. Un modelo congelado en [201901-201903] contra uno que se
     reentrena todos los meses. En 201906 los dos entrenan con los mismos tres
     meses, asi que tienen que dar IDENTICO: ese es el control. De ahi en mas
     el congelado envejece de 3 a 7 meses. En 2020 el derrumbe aparecio a los
     7 meses; aca se puede ver si el acantilado esta en el mismo lugar.

  2. EL CORTE. Cortar en el punto de equilibrio deducido (2,5%) contra cortar
     en el top-k que maximizo la ganancia el mes anterior. Y contra el k
     perfecto, que no se puede saber a tiempo pero marca el techo.

  3. CALIBRACION. Desinflar el undersampling analiticamente contra ajustar una
     isotonica. En 2020 la isotonica fue peor en las cinco variantes.

    /home/ds/.venv/bin/python tools/experimentos2019.py
"""
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab2019 as lab                                           # noqa: E402

SEMILLAS = (800011, 800029, 800053)
MESES_EVAL = lab.MESES_SCORE                   # 201906..201910
A_TRAIN = [201901, 201902, 201903]             # el congelado
CACHE = Path(lab.CACHE) / "exp"
SALIDA = Path(lab.CACHE)


def anterior(m):
    return lab.menos(m, 1)


def indice(mes):
    """yyyymm -> un entero corrido, para poder restar meses."""
    return (mes // 100) * 12 + (mes % 100)


def prob_cacheada(nombre, hacer):
    f = CACHE / f"{nombre}.npy"
    if f.exists():
        return np.load(f)
    p = hacer()
    CACHE.mkdir(parents=True, exist_ok=True)
    np.save(f, p)
    return p


def k_optimo(clase, prob):
    ks, g = lab.curva(clase, prob)
    i = int(np.argmax(g))
    return int(ks[i]), float(g[i])


def manda_topk(prob, k):
    e = np.zeros(len(prob), dtype=bool)
    e[np.argsort(-prob, kind="stable")[:k]] = True
    return e


def main():
    lab.tomar_la_vm("los tres experimentos de 2019", "--forzar" in sys.argv)
    cols = lab.columnas()
    meses_datos = sorted({m for M in MESES_EVAL for m in lab.ventana_de(M)} |
                         {anterior(M) for M in MESES_EVAL} | set(MESES_EVAL))
    lab.verificar(meses_datos)
    print(f"meses cargados: {meses_datos}\n{len(cols)} variables, "
          f"{len(SEMILLAS)} semillas\n", flush=True)

    t = time.time()
    df = lab.cargar(meses_datos, cols)
    clase_de = {m: df.loc[df.foto_mes == m, "clase_ternaria"].to_numpy() for m in meses_datos}
    print(f"datos en memoria: {len(df):,} filas en {time.time()-t:.0f}s", flush=True)

    # ---------------------------------------------------------------- modelos
    probA, probB = {}, {}
    meses_a_puntuar = sorted(set(MESES_EVAL) | {anterior(m) for m in MESES_EVAL})

    print(f"\n=== A congelado: entrena {A_TRAIN} una sola vez ===", flush=True)
    if not all((CACHE / f"A_{m}.npy").exists() for m in meses_a_puntuar):
        bs = lab.entrenar_boosters(df, A_TRAIN, cols, semillas=SEMILLAS, verboso=True)
        for m in meses_a_puntuar:
            probA[m] = prob_cacheada(f"A_{m}",
                                     lambda m=m: lab.predecir(bs, df, cols, df.foto_mes == m))
        del bs
    else:
        probA = {m: np.load(CACHE / f"A_{m}.npy") for m in meses_a_puntuar}

    print("\n=== B reentrenado: un modelo por mes ===", flush=True)
    for M in MESES_EVAL:
        train = lab.ventana_de(M)
        necesita = [anterior(M), M]
        if all((CACHE / f"B_{M}_{m}.npy").exists() for m in necesita):
            for m in necesita:
                probB[(M, m)] = np.load(CACHE / f"B_{M}_{m}.npy")
            continue
        print(f"  {M}: entrena {train}", flush=True)
        bs = lab.entrenar_boosters(df, train, cols, semillas=SEMILLAS, verboso=True)
        for m in necesita:
            probB[(M, m)] = prob_cacheada(
                f"B_{M}_{m}", lambda m=m: lab.predecir(bs, df, cols, df.foto_mes == m))
        del bs

    esquemas = {"A_congelado": lambda M, m: probA[m],
                "B_reentrena": lambda M, m: probB[(M, m)]}

    # ------------------------------------------------- 1. el control, primero
    print("\n\n===== 1. REENTRENAR =====")
    d = np.abs(probA[201906] - probB[(201906, 201906)]).max()
    ok = d == 0.0
    print(f"\nCONTROL 201906 (A y B entrenan los mismos 3 meses): "
          f"maxima diferencia {d:.2e} -> {'identicos' if ok else 'NO IDENTICOS'}")
    if not ok:
        print("  OJO: si no son identicos hay un bug de muestreo, como el que ya tuvimos.")

    filas = []
    for M in MESES_EVAL:
        clase = clase_de[M]
        for nombre, f in esquemas.items():
            p = f(M, M)
            env = p > lab.EQUILIBRIO
            train = A_TRAIN if nombre == "A_congelado" else lab.ventana_de(M)
            antig = indice(M) - indice(max(train))      # meses desde el ultimo dato visto
            filas.append(dict(mes=M, esquema=nombre, antiguedad=antig,
                              baja2=int((clase == "BAJA+2").sum()),
                              enviados=int(env.sum()),
                              aciertos=int((env & (clase == "BAJA+2")).sum()),
                              ganancia=lab.ganancia(clase, env),
                              techo=lab.techo_modelo(clase, p),
                              techo_perfecto=lab.techo_perfecto(clase)))
    r1 = pd.DataFrame(filas)
    r1["pct_techo"] = r1.ganancia / r1.techo
    r1.to_csv(SALIDA / "exp1_reentrenar.csv", index=False)
    print("\n" + r1.to_string(index=False, float_format=lambda x: f"{x:,.3f}"))
    tot = r1.groupby("esquema").ganancia.sum()
    print(f"\ntotal A_congelado {tot['A_congelado']:>15,.0f}")
    print(f"total B_reentrena {tot['B_reentrena']:>15,.0f}")
    print(f"reentrenar aporta {tot['B_reentrena'] - tot['A_congelado']:+,.0f} "
          f"({tot['B_reentrena']/tot['A_congelado'] - 1:+.1%})")
    th = r1.groupby("esquema")[["techo", "techo_perfecto"]].sum()
    print("\ntecho del modelo (el mejor k posible) y techo de un oraculo:")
    print(th.to_string(float_format=lambda x: f"{x:,.0f}"))

    # ------------------------------------------------------------- 2. el corte
    print("\n\n===== 2. EL CORTE: deducido contra tuneado =====")
    filas = []
    for M in MESES_EVAL:
        clase, prev = clase_de[M], clase_de[anterior(M)]
        for nombre, f in esquemas.items():
            p, p_prev = f(M, M), f(M, anterior(M))
            k_val, _ = k_optimo(prev, p_prev)                 # k elegido el mes anterior
            k_perf, g_perf = k_optimo(clase, p)               # el k que no se puede saber
            env_p = p > lab.EQUILIBRIO
            env_k = manda_topk(p, min(k_val, len(p)))
            filas.append(dict(
                mes=M, esquema=nombre, baja2=int((clase == "BAJA+2").sum()),
                n_umbral=int(env_p.sum()), g_umbral=lab.ganancia(clase, env_p),
                k_tuneado=k_val, g_tuneado=lab.ganancia(clase, env_k),
                k_perfecto=k_perf, g_perfecto=g_perf,
                prob_media_env=float(p[env_p].mean()) if env_p.any() else np.nan,
                tasa_real_env=float((clase[env_p] == "BAJA+2").mean()) if env_p.any() else np.nan))
    r2 = pd.DataFrame(filas)
    r2["pct_umbral"] = r2.g_umbral / r2.g_perfecto
    r2["pct_tuneado"] = r2.g_tuneado / r2.g_perfecto
    r2.to_csv(SALIDA / "exp2_corte.csv", index=False)
    print("\n" + r2.drop(columns=["prob_media_env", "tasa_real_env"])
          .to_string(index=False, float_format=lambda x: f"{x:,.3f}"))
    print("\n-- si el umbral esta bien calibrado, estas dos columnas se parecen --")
    print(r2[["mes", "esquema", "n_umbral", "prob_media_env", "tasa_real_env"]]
          .to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    s2 = r2.groupby("esquema")[["g_umbral", "g_tuneado", "g_perfecto"]].sum()
    print("\n-- totales --\n" + s2.to_string(float_format=lambda x: f"{x:,.0f}"))

    # -------------------------------------------------------- 3. calibracion
    print("\n\n===== 3. CALIBRACION: analitica contra isotonica =====")
    filas = []
    for nombre, f in esquemas.items():
        # isotonica FIJA: se ajusta una vez, en el primer mes de validacion
        m0 = anterior(MESES_EVAL[0])
        iso_fija = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(
            f(MESES_EVAL[0], m0), (clase_de[m0] == "BAJA+2").astype(float))
        for M in MESES_EVAL:
            clase, mprev = clase_de[M], anterior(M)
            p, p_prev = f(M, M), f(M, mprev)
            iso_mes = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(
                p_prev, (clase_de[mprev] == "BAJA+2").astype(float))
            for var, pp in (("analitica", p),
                            ("iso_fija", iso_fija.predict(p)),
                            ("iso_mensual", iso_mes.predict(p))):
                env = pp > lab.EQUILIBRIO
                filas.append(dict(mes=M, esquema=nombre, variante=var,
                                  enviados=int(env.sum()),
                                  ganancia=lab.ganancia(clase, env)))
    r3 = pd.DataFrame(filas)
    r3.to_csv(SALIDA / "exp3_calibracion.csv", index=False)
    print("\n-- ganancia por mes (millones) --")
    print((r3.pivot_table(index="mes", columns=["esquema", "variante"],
                          values="ganancia") / 1e6).round(1).to_string())
    print("\n-- clientes estimulados por mes --")
    print(r3.pivot_table(index="mes", columns=["esquema", "variante"],
                         values="enviados").astype(int).to_string())
    s3 = r3.groupby(["esquema", "variante"]).ganancia.sum().sort_values(ascending=False)
    print("\n-- total de los 5 meses --")
    for (e, v), g in s3.items():
        print(f"  {e:12s} {v:12s} {g:>15,.0f}")

    print("\nlistos: exp1_reentrenar.csv, exp2_corte.csv, exp3_calibracion.csv "
          f"en {SALIDA}")


if __name__ == "__main__":
    main()
