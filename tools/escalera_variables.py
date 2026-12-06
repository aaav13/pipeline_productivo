"""Cuantas variables conviene dejar: la escalera, medida en plata y en tiempo.

Los canaritos dicen cuales variables le ganan al ruido, pero con 60 canaritos
la vara es el MEJOR de los 60, que es una vara altisima: sobreviven unas 35 de
1.280. Eso puede estar bien o puede ser una poda a lo bestia, y la unica forma
de saberlo es medir.

Este script toma el ranking que dejo `canaritos.py` y prueba quedarse con las
primeras N, para varios N. De cada escalon mide dos cosas:

  - la ganancia del walk-forward de 2019, que es lo que importa;
  - cuanto tarda, que es lo que decide si Optuna termina hoy o el jueves.

No busca el maximo. Busca el codo: el escalon mas barato que todavia no pierde
plata. Pagar el doble de tiempo por 0,5% mas de ganancia es un mal negocio
cuando despues hay que correr 100 trials encima.

Corre DESPUES de canaritos.py y pisa docs/variables_elegidas.json con el
escalon elegido.

    /home/ds/.venv/bin/python tools/escalera_variables.py
"""
import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab2019 as lab                                           # noqa: E402

ESCALONES = [40, 80, 150, 300, 600, 1280]
SEMILLAS = (800011, 800029, 800053)
RANKING = Path(lab.CACHE) / "canaritos.csv"
LISTA = Path(__file__).resolve().parent.parent / "docs" / "variables_elegidas.json"
TOLERANCIA = 0.01          # un escalon "no pierde plata" si queda a menos de 1% del mejor


def main():
    if not RANKING.exists():
        raise SystemExit(f"falta {RANKING}: corre antes tools/canaritos.py")
    tabla = pd.read_csv(RANKING)
    todas = lab.columnas()
    print(f"ranking de canaritos: {len(tabla)} variables\n", flush=True)

    filas = []
    for n in ESCALONES:
        n = min(n, len(todas))
        cols = tabla.variable.head(n).tolist() if n < len(todas) else todas
        # el escalon completo reusa el cache que ya dejo canaritos.py
        etiq = "canaritos_full" if n >= len(todas) else f"escalera_{n}"
        t = time.time()
        g, det = lab.ganancia_del_esquema(cols=cols, semillas=SEMILLAS,
                                          etiqueta=etiq, detalle=True)
        seg = time.time() - t
        filas.append(dict(variables=n, ganancia=g, techo=det.techo.sum(),
                          pct_techo=g / det.techo.sum(),   # techo del modelo: el mejor k posible
                          enviados=int(det.enviados.sum()),
                          aciertos=int(det.aciertos.sum()), segundos=seg))
        print(f"  {n:>5} variables: {g:>15,.0f}  {g/det.techo.sum():5.1%} del techo  "
              f"{int(det.enviados.sum()):>6} enviados  {seg:5.0f}s", flush=True)

    r = pd.DataFrame(filas)
    r["vs_mejor"] = r.ganancia / r.ganancia.max() - 1
    r.to_csv(Path(lab.CACHE) / "escalera_variables.csv", index=False)
    print("\n" + r.to_string(index=False))

    # el codo: el escalon mas chico que queda dentro de la tolerancia del mejor
    bien = r[r.vs_mejor >= -TOLERANCIA]
    elegido = int(bien.sort_values("variables").iloc[0].variables)
    fila = r[r.variables == elegido].iloc[0]
    mejor = r.loc[r.ganancia.idxmax()]
    print(f"\ncodo: {elegido} variables. Hace {fila.ganancia:,.0f} "
          f"({fila.vs_mejor:+.2%} contra el mejor escalon, que es "
          f"{int(mejor.variables)} con {mejor.ganancia:,.0f}) y tarda "
          f"{fila.segundos:.0f}s contra {mejor.segundos:.0f}s.")

    cols = tabla.variable.head(elegido).tolist() if elegido < len(todas) else todas
    previo = json.loads(LISTA.read_text()) if LISTA.exists() else {}
    LISTA.write_text(json.dumps(
        {"generado_por": "tools/escalera_variables.py (sobre el ranking de canaritos.py)",
         "regla": f"las {elegido} mejores del ranking de canaritos; es el escalon mas "
                  f"barato que queda a menos de {TOLERANCIA:.0%} del mejor en ganancia",
         "escalones_medidos": r.drop(columns=["techo"]).to_dict("records"),
         "canaritos": previo.get("canaritos"),
         "n_completo": len(todas), "n_elegidas": elegido,
         "variables": cols}, indent=1, ensure_ascii=False))
    print(f"guardado en {LISTA}")


if __name__ == "__main__":
    main()
