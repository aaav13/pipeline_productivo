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


_df_costo = None


def costo_de_un_entrenamiento(cols):
    """Cuanto tarda UN entrenamiento con esas columnas. Siempre sin cache."""
    global _df_costo
    train = lab.ventana_de(lab.MESES_SCORE[-1])
    if _df_costo is None:
        _df_costo = lab.cargar(train, lab.columnas())
    t = time.time()
    lab.entrenar_boosters(_df_costo, train, list(cols), semillas=(999983,))
    return time.time() - t


def main():
    lab.tomar_la_vm("escalera de variables", "--forzar" in sys.argv)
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
        g, det = lab.ganancia_del_esquema(cols=cols, semillas=SEMILLAS,
                                          etiqueta=etiq, detalle=True)
        # El costo se mide aparte, con UN entrenamiento sin cache. Cronometrar
        # el walk-forward entero daria el tiempo de leer archivos en los
        # escalones ya calculados, que es justo lo que no queremos comparar.
        seg = costo_de_un_entrenamiento(cols)
        filas.append(dict(variables=n, ganancia=g,
                          techo_modelo=det.techo.sum(),
                          techo_perfecto=det.techo_perfecto.sum(),
                          pct_techo=g / det.techo.sum(),
                          enviados=int(det.enviados.sum()),
                          aciertos=int(det.aciertos.sum()),
                          seg_por_entrenamiento=seg))
        print(f"  {n:>5} variables: {g:>15,.0f}  {g/det.techo.sum():5.1%} del techo del modelo  "
              f"{int(det.enviados.sum()):>6} enviados  {seg:5.1f}s por entrenamiento", flush=True)

    r = pd.DataFrame(filas)
    r["vs_mejor"] = r.ganancia / r.ganancia.max() - 1
    r.to_csv(Path(lab.CACHE) / "escalera_variables.csv", index=False)
    print("\n" + r.to_string(index=False))

    # el codo: el escalon mas chico que queda dentro de la tolerancia del mejor
    bien = r[r.vs_mejor >= -TOLERANCIA]
    elegido = int(bien.sort_values("variables").iloc[0].variables)
    fila = r[r.variables == elegido].iloc[0]
    mejor = r.loc[r.ganancia.idxmax()]
    print(f"\nescalon elegido: {elegido} variables. Hace {fila.ganancia:,.0f} "
          f"({fila.vs_mejor:+.2%} contra el mejor, que es {int(mejor.variables)} "
          f"con {mejor.ganancia:,.0f}) y cuesta "
          f"{fila.seg_por_entrenamiento:.1f}s por entrenamiento contra "
          f"{mejor.seg_por_entrenamiento:.1f}s.")
    if elegido >= len(todas):
        print("O sea: NO conviene recortar. Ningun escalon mas barato queda dentro "
              f"de {TOLERANCIA:.0%} del completo, asi que el recorte se paga con plata.")

    cols = tabla.variable.head(elegido).tolist() if elegido < len(todas) else todas
    previo = json.loads(LISTA.read_text()) if LISTA.exists() else {}
    LISTA.write_text(json.dumps(
        {"generado_por": "tools/escalera_variables.py (sobre el ranking de canaritos.py)",
         "regla": f"las {elegido} mejores del ranking de canaritos; es el escalon mas "
                  f"barato que queda a menos de {TOLERANCIA:.0%} del mejor en ganancia",
         "recorta": elegido < len(todas),
         "escalones_medidos": r.to_dict("records"),
         "canaritos": previo.get("canaritos"),
         "n_completo": len(todas), "n_elegidas": elegido,
         "nota": None if elegido < len(todas) else
                 ("Se entrena con TODAS las variables. La lista va vacia a proposito: "
                  "listar las 1.280 no agrega informacion. El ranking completo de "
                  f"canaritos esta en {Path(lab.CACHE) / 'canaritos.csv'}"),
         # lista vacia = no hay recorte, usar todas
         "variables": cols if elegido < len(todas) else []},
        indent=1, ensure_ascii=False))
    print(f"guardado en {LISTA}")


if __name__ == "__main__":
    main()
