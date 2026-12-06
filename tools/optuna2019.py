"""Optuna sobre el walk-forward de 2019: 100 trials, varias semillas, plata.

Que se optimiza
---------------
La metrica es la ganancia del esquema completo, en pesos, con el corte
deducido (P(BAJA+2) > 2,5%). No AUC. Optimizar AUC seria optimizar el orden de
toda la cartera, y a nosotros nos importa un pedazo chico de la punta: un
modelo puede mejorar el AUC y hacer menos plata.

Cada trial entrena de cero una vez por mes del esquema y por semilla, y suma
la ganancia de los meses. Nunca ve 2020, y `lab.verificar` lo hace cumplir.

Las dos cosas que hacen que esto termine en una tarde
-----------------------------------------------------
1. **Busqueda barata, confirmacion cara.** La busqueda usa los tres meses de
   historia completa y dos semillas. Despues, los mejores trials se vuelven a
   medir con las cinco semillas y los cinco meses. Es la diferencia entre
   "este trial pinta bien" y "este trial es mejor", y cuesta mucho menos que
   correr todo caro desde el principio.
2. **Poda por mes.** Cada mes del esquema se reporta a Optuna apenas termina.
   Un trial que viene peor que la mediana despues del primer mes se corta ahi
   en vez de gastar los otros dos.

Se guarda en sqlite, asi que se puede cortar y retomar: vuelve a arrancar
donde quedo y no repite trials.

    /home/ds/.venv/bin/python tools/optuna2019.py --trials 100
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import optuna

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab2019 as lab                                           # noqa: E402

DB = f"sqlite:///{lab.CACHE}/optuna2019.db"
ESTUDIO = "churn2019_ganancia"
LISTA = Path(__file__).resolve().parent.parent / "docs" / "variables_elegidas.json"
MEJORES = Path(__file__).resolve().parent.parent / "docs" / "params_optuna.json"

SEMILLAS_BUSQUEDA = (800011, 800029)
SEMILLAS_CONFIRMA = lab.SEMILLAS                 # las cinco
MESES_BUSQUEDA = lab.MESES_SCORE_CORTO           # 201908, 201909, 201910
MESES_CONFIRMA = lab.MESES_SCORE                 # los cinco


def variables():
    """Las que sobrevivieron a los canaritos, si ya corrieron; si no, todas."""
    if LISTA.exists():
        d = json.loads(LISTA.read_text())
        if d.get("variables"):
            print(f"recorte de canaritos: {d['n_elegidas']} variables de "
                  f"{d['n_completo']}", flush=True)
            return d["variables"]
        print(f"canaritos midio y decidio NO recortar: van las "
              f"{d['n_completo']} variables", flush=True)
        return None
    print("sin lista de canaritos: van todas las variables", flush=True)
    return None


def espacio(trial):
    """El espacio de busqueda. Los topes de arriba estan puestos para que un
    trial no cueste diez veces lo que otro: con 100 trials eso es la diferencia
    entre terminar hoy y terminar el jueves."""
    p = dict(
        objective="binary", verbosity=-1, max_bin=255, num_threads=8,
        learning_rate=trial.suggest_float("learning_rate", 0.005, 0.3, log=True),
        num_leaves=trial.suggest_int("num_leaves", 8, 256, log=True),
        min_data_in_leaf=trial.suggest_int("min_data_in_leaf", 50, 8000, log=True),
        feature_fraction=trial.suggest_float("feature_fraction", 0.05, 0.9),
        bagging_fraction=trial.suggest_float("bagging_fraction", 0.3, 1.0),
        bagging_freq=1,
        lambda_l1=trial.suggest_float("lambda_l1", 1e-4, 20.0, log=True),
        lambda_l2=trial.suggest_float("lambda_l2", 1e-4, 50.0, log=True),
    )
    return p, trial.suggest_int("rondas", 150, 1200, log=True)


def correr(params, rondas, cols, meses, semillas, trial=None, df=None):
    """Suma la ganancia del esquema. Con `trial`, reporta mes a mes para poder podar."""
    total = 0.0
    for i, (mes, train) in enumerate(lab.esquema(meses)):
        clase, prob = lab.entrenar_y_puntuar(train, mes, cols=cols, params=params,
                                             rondas=rondas, semillas=semillas, df=df)
        total += lab.ganancia(clase, prob > lab.EQUILIBRIO)
        if trial is not None:
            trial.report(total, step=i)
            if trial.should_prune():
                raise optuna.TrialPruned()
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--confirmar", type=int, default=3,
                    help="cuantos de los mejores se vuelven a medir caro")
    args = ap.parse_args()

    lab.tomar_la_vm(f"optuna ({args.trials} trials)", "--forzar" in sys.argv)
    Path(lab.CACHE).mkdir(parents=True, exist_ok=True)
    # variables() devuelve None cuando no hay recorte; lab.columnas lo resuelve
    # a la lista completa. Sin esto, cols queda en None y revienta mas abajo.
    cols = lab.columnas(variables())
    lab.esquema(MESES_BUSQUEDA)          # verifica antes de gastar una hora

    # Los datos se leen UNA vez y se reusan en los 100 trials. Releerlos por
    # trial son 15 segundos cada uno: media hora de VM tirada en leer lo mismo.
    meses = sorted({m for M in MESES_CONFIRMA for m in lab.ventana_de(M)} | set(MESES_CONFIRMA))
    lab.verificar(meses)
    t0 = time.time()
    df = lab.cargar(meses, cols)
    print(f"datos en memoria: {len(df):,} filas x {len(cols)} variables "
          f"en {time.time()-t0:.0f}s", flush=True)

    estudio = optuna.create_study(
        study_name=ESTUDIO, storage=DB, direction="maximize", load_if_exists=True,
        sampler=optuna.samplers.TPESampler(seed=800011, n_startup_trials=15),
        pruner=optuna.pruners.MedianPruner(n_startup_trials=8, n_warmup_steps=1))

    # El default de produccion entra como trial 0: si Optuna no le gana, se queda.
    # La condicion mira trials COMPLETOS, no cualquier trial: si la primera
    # corrida se cayo despues de encolarlo (nos paso), el trial queda en la base
    # como fallado y `estudio.trials` deja de estar vacio, asi que el default no
    # se volveria a encolar nunca. Igual la confirmacion del final lo mide
    # aparte, pero conviene que TPE lo tenga de referencia desde el principio.
    if not [x for x in estudio.trials if x.state.name == "COMPLETE"]:
        estudio.enqueue_trial(dict(
            learning_rate=0.027, num_leaves=31, min_data_in_leaf=200,
            feature_fraction=0.5, bagging_fraction=1.0,
            lambda_l1=1e-4, lambda_l2=1e-4, rondas=500))

    def objetivo(trial):
        p, rondas = espacio(trial)
        t = time.time()
        g = correr(p, rondas, cols, MESES_BUSQUEDA, SEMILLAS_BUSQUEDA, trial, df=df)
        print(f"  trial {trial.number:3d}  {g:>15,.0f}   {time.time()-t:5.0f}s  "
              f"lr={p['learning_rate']:.4f} hojas={p['num_leaves']} "
              f"min={p['min_data_in_leaf']} ff={p['feature_fraction']:.2f} "
              f"rondas={rondas}", flush=True)
        return g

    faltan = max(0, args.trials - len([t for t in estudio.trials
                                       if t.state.name in ("COMPLETE", "PRUNED")]))
    print(f"\n=== busqueda: {faltan} trials, meses {MESES_BUSQUEDA}, "
          f"semillas {SEMILLAS_BUSQUEDA} ===", flush=True)
    if faltan:
        estudio.optimize(objetivo, n_trials=faltan, gc_after_trial=True)

    hechos = [t for t in estudio.trials if t.state.name == "COMPLETE"]
    print(f"\ncompletados {len(hechos)}, podados "
          f"{len([t for t in estudio.trials if t.state.name == 'PRUNED'])}")

    # --- confirmacion: los mejores, caro
    top = sorted(hechos, key=lambda t: -t.value)[: args.confirmar]
    print(f"\n=== confirmacion: {len(top)} mejores con {len(SEMILLAS_CONFIRMA)} "
          f"semillas sobre {MESES_CONFIRMA} ===", flush=True)

    filas = []
    base = dict(learning_rate=0.027, num_leaves=31, min_data_in_leaf=200,
                feature_fraction=0.5, bagging_fraction=1.0,
                lambda_l1=1e-4, lambda_l2=1e-4, rondas=500)
    for nombre, pars in [("default_produccion", base)] + \
                        [(f"trial_{t.number}", t.params) for t in top]:
        rondas = int(pars["rondas"])
        p = {k: v for k, v in pars.items() if k != "rondas"}
        p.update(objective="binary", verbosity=-1, max_bin=255,
                 num_threads=8, bagging_freq=1)
        t0 = time.time()
        g, det = lab.ganancia_del_esquema(MESES_CONFIRMA, cols=cols, params=p,
                                          rondas=rondas, semillas=SEMILLAS_CONFIRMA,
                                          detalle=True, df=df)
        filas.append(dict(nombre=nombre, ganancia=g, techo_modelo=det.techo.sum(),
                          pct_techo=g / det.techo.sum(), enviados=int(det.enviados.sum()),
                          aciertos=int(det.aciertos.sum()), segundos=time.time() - t0,
                          **{f"g_{r.mes}": r.ganancia for r in det.itertuples()}))
        print(f"  {nombre:20s} {g:>15,.0f}  {g/det.techo.sum():5.1%} del techo  "
              f"({time.time()-t0:.0f}s)", flush=True)

    tabla = pd.DataFrame(filas).sort_values("ganancia", ascending=False)
    tabla.to_csv(f"{lab.CACHE}/optuna_confirmacion.csv", index=False)
    print("\n" + tabla.drop(columns=["segundos"]).to_string(index=False))

    gana = tabla.iloc[0]
    g_base = float(tabla.loc[tabla.nombre == "default_produccion", "ganancia"].iloc[0])
    print(f"\nmejor: {gana.nombre}, {gana.ganancia - g_base:+,.0f} "
          f"({gana.ganancia / g_base - 1:+.1%}) contra el default de produccion")

    if gana.nombre == "default_produccion":
        print("Optuna no le gano al default. Se queda el default: no se cambia "
              "nada por una diferencia que no existe.")
    else:
        pars = dict(top[[f"trial_{t.number}" for t in top].index(gana.nombre)].params)
        MEJORES.write_text(json.dumps(
            {"generado_por": "tools/optuna2019.py", "estudio": ESTUDIO,
             "trials_completados": len(hechos),
             "metrica": "ganancia del walk-forward 2019 al corte deducido de 2,5%",
             "meses_busqueda": MESES_BUSQUEDA, "semillas_busqueda": list(SEMILLAS_BUSQUEDA),
             "meses_confirmacion": MESES_CONFIRMA,
             "semillas_confirmacion": list(SEMILLAS_CONFIRMA),
             "ganancia_confirmada": float(gana.ganancia),
             "ganancia_default": g_base,
             "params": pars}, indent=1, ensure_ascii=False))
        print(f"guardado en {MEJORES}")


if __name__ == "__main__":
    main()
