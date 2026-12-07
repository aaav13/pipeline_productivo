"""Canaritos: cuantas de las 1.280 variables le ganan al ruido puro.

La idea es vieja y buena. Se agregan columnas de ruido al dataset --los
canaritos-- y se entrena normal. El modelo les va a dar algo de importancia,
porque con suficientes cortes cualquier columna sirve para memorizar. Esa
importancia es la vara: una variable de verdad que no le gana al mejor
canarito no esta aportando senal, esta aportando ruido con mejor nombre.

Lo que mide y lo que no
-----------------------
Mide si una variable aporta por encima del azar EN ESTA VENTANA Y CON ESTA
SEMILLA. Por eso no se corre una vez: se corre sobre las tres ventanas del
walk-forward y con tres semillas cada una, y una variable se queda si le gano
al ruido en la mayoria de las nueve corridas. Una variable que gana en una
sola corrida gano por azar, que es exactamente lo que estamos filtrando.

Importa para que sirve esto: no es solo prolijidad. Con menos columnas cada
entrenamiento tarda menos, y lo que viene despues (Optuna, 100 trials) cuesta
horas de VM. Cortar el ancho a la mitad es cortar la busqueda a la mitad.

Al final mide lo unico que decide: cuanta plata hace el walk-forward con el
set recortado contra el set completo. Si recortar pierde plata, no se recorta.

    /home/ds/.venv/bin/python tools/canaritos.py
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import lightgbm as lgb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab2019 as lab                                           # noqa: E402

CANARITOS = 60
SEMILLAS = (800011, 800029, 800053)
MESES = lab.MESES_SCORE_CORTO          # 201908, 201909, 201910
SALIDA = Path(lab.CACHE)
LISTA = Path(__file__).resolve().parent.parent / "docs" / "variables_elegidas.json"


def una_corrida(df, meses_train, semilla, cols):
    """Entrena con canaritos y devuelve la importancia de cada columna."""
    rng = np.random.default_rng(semilla + 7)
    nombres = [f"canarito_{i:02d}" for i in range(CANARITOS)]
    ruido = pd.DataFrame(rng.random((len(df), CANARITOS)).astype("float32"),
                         columns=nombres, index=df.index)

    y = (df.clase_ternaria.to_numpy() == "BAJA+2")
    es_train = df.foto_mes.isin(meses_train).to_numpy()
    keep = es_train & (y | (lab.sorteo(df.numero_de_cliente.to_numpy(),
                                       df.mes_idx.to_numpy(), semilla) < lab.RETENCION))

    x = pd.concat([df.loc[keep, cols], ruido.loc[keep]], axis=1)
    m = lgb.train({**lab.PARAMS, "seed": int(semilla)},
                  lgb.Dataset(x, label=y[keep].astype(int)),
                  num_boost_round=lab.RONDAS)
    imp = pd.Series(m.feature_importance("gain"), index=x.columns, dtype="float64")
    return imp.drop(nombres), float(imp[nombres].max())


def main():
    lab.tomar_la_vm("canaritos", "--forzar" in sys.argv)
    SALIDA.mkdir(parents=True, exist_ok=True)
    cols = lab.columnas()
    print(f"{len(cols)} variables de modelo, {CANARITOS} canaritos, "
          f"{len(MESES)} ventanas x {len(SEMILLAS)} semillas\n", flush=True)

    gano = pd.Series(0, index=cols, dtype=int)
    suma = pd.Series(0.0, index=cols, dtype=float)
    corridas = 0

    for mes in MESES:
        train = lab.ventana_de(mes)
        lab.verificar(train, [mes])
        df = lab.cargar(train, cols)
        for s in SEMILLAS:
            t = time.time()
            imp, vara = una_corrida(df, train, s, cols)
            gano += (imp > vara).astype(int)
            suma += imp / max(imp.max(), 1e-9)      # normalizada: las ventanas no son comparables
            corridas += 1
            print(f"  ventana {train} semilla {s}: {int((imp > vara).sum())} "
                  f"le ganan al mejor canarito  ({time.time()-t:.0f}s)", flush=True)
        del df

    tabla = (pd.DataFrame({"variable": cols, "veces_gano": gano.to_numpy(),
                           "importancia": (suma / corridas).to_numpy()})
             .sort_values(["veces_gano", "importancia"], ascending=False))
    tabla.to_csv(SALIDA / "canaritos.csv", index=False)

    print(f"\n-- de {corridas} corridas, en cuantas le gano al ruido --")
    print(tabla.veces_gano.value_counts().sort_index(ascending=False).to_string())

    elegidas = tabla.loc[tabla.veces_gano > corridas // 2, "variable"].tolist()
    print(f"\nsobreviven (mayoria de {corridas}): {len(elegidas)} de {len(cols)}")
    print("las 15 mas importantes:", ", ".join(tabla.variable.head(15)))

    # --- lo unico que decide: plata con el set recortado contra el completo
    print("\n=== walk-forward: recortado contra completo ===", flush=True)
    t = time.time()
    g_corto, det_corto = lab.ganancia_del_esquema(
        cols=elegidas, semillas=SEMILLAS, etiqueta="canaritos_corto", detalle=True)
    print(f"  recortado ({len(elegidas)} vars): {g_corto:>15,.0f}   {time.time()-t:.0f}s")
    t = time.time()
    g_full, det_full = lab.ganancia_del_esquema(
        semillas=SEMILLAS, etiqueta="canaritos_full", detalle=True)
    print(f"  completo  ({len(cols)} vars): {g_full:>15,.0f}   {time.time()-t:.0f}s")
    print(f"  diferencia: {g_corto - g_full:+,.0f}  ({g_corto/g_full - 1:+.1%})")
    print(f"  techo del esquema: {det_full.techo.sum():,.0f}")

    print("\n-- por mes --")
    comp = det_full[["mes", "baja2", "techo"]].copy()
    comp["g_completo"] = det_full.ganancia.to_numpy()
    comp["g_recortado"] = det_corto.ganancia.to_numpy()
    comp["env_completo"] = det_full.enviados.to_numpy()
    comp["env_recortado"] = det_corto.enviados.to_numpy()
    print(comp.to_string(index=False))

    LISTA.write_text(json.dumps(
        {"generado_por": "tools/canaritos.py",
         "corridas": corridas, "canaritos": CANARITOS,
         "regla": f"importancia > el mejor canarito en mas de {corridas // 2} de {corridas} corridas",
         "ventanas": [lab.ventana_de(m) for m in MESES],
         "semillas": list(SEMILLAS),
         "ganancia_walkforward_recortado": g_corto,
         "ganancia_walkforward_completo": g_full,
         "n_completo": len(cols), "n_elegidas": len(elegidas),
         "variables": elegidas}, indent=1, ensure_ascii=False))
    print(f"\nlista guardada en {LISTA}")


if __name__ == "__main__":
    main()
