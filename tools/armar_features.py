"""Arma las features del panel completo y las deja en parquet. Mide tiempo y memoria."""
import os, time, resource
import pandas as pd
import fe

PANEL = "/home/ds/datasets/panel_201901_202006.parquet"
OUT = "/home/ds/datasets/features_201901_202006.parquet"


def ram():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576  # GB en linux


t0 = time.time()
df = pd.read_parquet(PANEL)
# a float32: son 154 columnas numericas y el arbol no necesita mas precision
for c in df.columns:
    if c not in ("numero_de_cliente", "foto_mes", "clase_ternaria") and df[c].dtype.kind in "if":
        df[c] = df[c].astype("float32")
print("panel: %d filas x %d columnas | %.0fs | pico %.1f GB"
      % (len(df), df.shape[1], time.time() - t0, ram()), flush=True)

t1 = time.time()
feats = fe.construir(df)
print("features: %.0fs | pico %.1f GB" % (time.time() - t1, ram()), flush=True)

t2 = time.time()
feats.to_parquet(OUT, compression="zstd", index=False)
print("escrito: %d MB | %.0fs" % (os.path.getsize(OUT) / 1048576, time.time() - t2), flush=True)
print("TOTAL %.1f minutos | pico %.1f GB" % ((time.time() - t0) / 60, ram()), flush=True)

cols = fe.columnas_modelo(feats)
print("\n%d columnas para el modelo" % len(cols))
print("\ncontrol de lags por mes calendario: filas con lag1 vacio por mes")
chk = feats.assign(sin_lag1=feats["ctrx_quarter_lag1"].isna()).groupby("foto_mes").sin_lag1.agg(["sum", "size"])
chk["pct"] = (100 * chk["sum"] / chk["size"]).round(2)
print(chk.to_string())
