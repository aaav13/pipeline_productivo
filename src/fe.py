"""Features. Toma el panel y devuelve una fila de salida por fila de entrada.

Lo que tiene de distinto al codigo de Emmanuel:

  Los lags se arman por MES CALENDARIO, no por posicion de fila.
  Su codigo (y casi todos) hace groupby(cliente).shift(k), que toma la fila
  anterior del cliente. Si al cliente le falta un mes, esa fila anterior es la
  de DOS meses atras y el lag1 trae un valor que no corresponde, sin avisar.
  Con el panel 2019 completo casi no se nota; con los meses rotos que promete
  la catedra, se nota en todos lados.

  La solucion es barata: se completa la grilla (cliente x mes) con filas vacias
  antes de correr el shift. Sobre una grilla completa, la fila anterior ES el
  mes anterior. Despues se tiran las filas de relleno.
"""
import numpy as np
import pandas as pd

CLAVE = ("numero_de_cliente", "foto_mes", "clase_ternaria", "mes_idx")

# Empiezan con c pero no son conteos: edades (crecen solas) y banderas.
NO_MAGNITUD = {
    "cliente_edad", "cliente_antiguedad",
    "cliente_vip", "cdescubierto_preacordado", "ccajas_transacciones", "cmobile_app_trx",
}
RESTAR_MODA = ["Visa_fultimo_cierre", "Master_fultimo_cierre"]
SUFIJOS_HISTORIA = ("_lag1", "_delta1", "_lag2", "_delta2",
                    "_ratiolag1", "_ratioavg3", "_avg3", "_min3", "_max3", "_ratiomax3")


def mes_idx(foto_mes):
    """Meses corridos desde 201901. Sirve para restar meses sin pelear con el 12 -> 01."""
    a, m = foto_mes // 100, foto_mes % 100
    return (a - 2019) * 12 + (m - 1)


def es_magnitud(c):
    """Montos (m*) y conteos (c*), del cliente o de sus tarjetas."""
    nombre = c.split("_", 1)[1] if c.startswith(("Visa_", "Master_")) else c
    return nombre[:1] in ("m", "c") and c not in NO_MAGNITUD


def razon(num, den):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den == 0, np.nan, num / den)


def percentil_cero_fijo(x, mes):
    """Percentil dentro del mes conservando el signo y el cero.

    Los positivos se ordenan entre si en (0, 100], los negativos en [-100, 0),
    y el cero queda en 0. Es lo que vuelve comparable un mes de pandemia con uno
    normal: no importa cuanto cayo el nivel, importa el lugar del cliente.
    """
    pos = x.where(x > 0).groupby(mes).rank(pct=True)
    neg = (-x).where(x < 0).groupby(mes).rank(pct=True)
    return (100 * (pos.fillna(0) - neg.fillna(0))).where(x.notna())


def _ventana(x, l1, l2):
    v = np.stack([x, l1, l2])
    prom = razon(np.nansum(v, axis=0).round(2), (~np.isnan(v)).sum(axis=0))
    maxi = np.fmax.reduce(v)
    return {"ratiolag1": razon(x, l1), "ratioavg3": razon(x, prom), "avg3": prom,
            "min3": np.fmin.reduce(v), "max3": maxi, "ratiomax3": razon(x, maxi)}


def _tendencia(x, l1, l2):
    """Pendiente por cuadrados minimos de los ultimos tres valores, con los que haya."""
    y = np.stack([l2, l1, x], axis=1).astype("float64")
    t = np.array([1.0, 2.0, 3.0])
    ok = ~np.isnan(y)
    n = ok.sum(1)
    y0 = np.where(ok, y, 0.0)
    sx, sy = (ok * t).sum(1), y0.sum(1)
    sxy, sxx = (y0 * t).sum(1), (ok * t * t).sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        pend = (n * sxy - sx * sy) / (n * sxx - sx * sx)
        prom = sy / n
    pend[n < 2] = np.nan
    prom[n < 2] = np.nan
    return pend, prom


def historia_de_resumen(c):
    """Historia derivada del detalle del resumen de tarjeta: no entra.

    Esas variables son la foto del ultimo resumen y dependen de que dia cierra,
    que se corre con el calendario. Entran crudas, sin lags ni ventana.
    """
    return c.startswith(("Visa_", "Master_")) and c.endswith(SUFIJOS_HISTORIA)


def construir(df, percentil=(), rotas=None, verbose=True):
    rotas = rotas or {}
    df = df.copy()
    df["mes_idx"] = mes_idx(df["foto_mes"].to_numpy())

    base = [c for c in df.columns if c not in CLAVE]

    for col, meses in rotas.items():                      # roto en un mes -> NA en ese mes
        if col in df.columns:
            df[col] = df[col].where(~df.foto_mes.isin(meses))

    for col in percentil:
        if col in df.columns:
            df[col] = percentil_cero_fijo(df[col], df.foto_mes)

    for col in RESTAR_MODA:
        if col in df.columns:
            moda = df.groupby("foto_mes")[col].transform(lambda v: v.mode().iloc[0] if len(v.mode()) else np.nan)
            df[col] = df[col] - moda

    # --- lags por mes calendario: grilla completa, shift, y se tiran los rellenos
    df = df.sort_values(["numero_de_cliente", "mes_idx"], kind="stable").reset_index(drop=True)
    clientes = df["numero_de_cliente"].unique()
    meses = np.arange(df["mes_idx"].min(), df["mes_idx"].max() + 1)
    grilla = pd.MultiIndex.from_product([clientes, meses], names=["numero_de_cliente", "mes_idx"])
    g = df.set_index(["numero_de_cliente", "mes_idx"])[base].reindex(grilla)
    if verbose:
        print("   grilla completa: %d filas (el panel tiene %d)" % (len(g), len(df)), flush=True)

    nuevas = {}
    por_cliente = g.groupby(level="numero_de_cliente", sort=False)
    lags = {}
    for k in (1, 2):
        lag = por_cliente.shift(k).reindex(pd.MultiIndex.from_arrays(
            [df.numero_de_cliente, df.mes_idx]))                 # vuelve a las filas reales
        lags[k] = lag
        for c in base:
            nuevas[f"{c}_lag{k}"] = lag[c].to_numpy("float32")
            nuevas[f"{c}_delta{k}"] = (df[c].to_numpy("float32") - lag[c].to_numpy("float32"))
    del g, por_cliente

    # --- ventana de 3 y tendencia, sobre el valor y sus dos lags
    for c in base:
        x = df[c].to_numpy("float64")
        l1, l2 = lags[1][c].to_numpy("float64"), lags[2][c].to_numpy("float64")
        if es_magnitud(c):
            for k, v in _ventana(x, l1, l2).items():
                nuevas[f"{c}_{k}"] = v.astype("float32")
        if not c.startswith(("Visa_", "Master_")):
            pend, prom = _tendencia(x, l1, l2)
            nuevas[f"{c}_tend3"] = pend.astype("float32")
            if f"{c}_avg3" not in nuevas:
                nuevas[f"{c}_avg3p"] = prom.astype("float32")
    del lags

    nuevas = {k: v for k, v in nuevas.items() if not historia_de_resumen(k)}
    out = pd.concat([df, pd.DataFrame(nuevas, index=df.index)], axis=1)
    if verbose:
        print("   %d columnas de entrada -> %d de salida" % (len(df.columns), len(out.columns)), flush=True)
    return out


def columnas_modelo(feats):
    """Las columnas que entran al modelo.

    foto_mes queda AFUERA a proposito: es el numero del mes, y si entra el
    modelo aprende el mes en vez de aprender al cliente. Ya se nos colo una
    vez en tools/entrenar_ab.py.
    """
    fuera = ("clase_ternaria", "numero_de_cliente", "mes_idx", "foto_mes")
    return [c for c in feats.columns if c not in fuera]
