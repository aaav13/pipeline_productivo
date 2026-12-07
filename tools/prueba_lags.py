import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import pandas as pd
import fe

df = pd.DataFrame({
    "numero_de_cliente": [1, 1, 2, 2, 2],
    "foto_mes":          [202001, 202003, 202001, 202002, 202003],   # al cliente 1 le falta 202002
    "ctrx_quarter":      [10.0, 30.0, 10.0, 20.0, 30.0],
})
out = fe.construir(df, verbose=False)
print(out[["numero_de_cliente", "foto_mes", "ctrx_quarter",
           "ctrx_quarter_lag1", "ctrx_quarter_delta1"]].to_string(index=False))

fila = out[(out.numero_de_cliente == 1) & (out.foto_mes == 202003)].iloc[0]
assert pd.isna(fila.ctrx_quarter_lag1),   "el lag1 deberia ser NaN: al cliente 1 le falta 202002"
assert pd.isna(fila.ctrx_quarter_delta1), "el delta1 deberia ser NaN"
c2 = out[(out.numero_de_cliente == 2) & (out.foto_mes == 202003)].iloc[0]
assert c2.ctrx_quarter_lag1 == 20.0 and c2.ctrx_quarter_delta1 == 10.0, "el cliente 2 esta completo"

# y el salto de anio, que es donde se rompe restar 1 a 202001
d2 = pd.DataFrame({"numero_de_cliente": [9, 9], "foto_mes": [201912, 202001], "ctrx_quarter": [5.0, 8.0]})
o2 = fe.construir(d2, verbose=False)
assert o2.iloc[1].ctrx_quarter_lag1 == 5.0, "diciembre a enero tiene que ser lag1"

print("\nOK: lag1 en NaN cuando falta el mes, correcto cuando no, y el salto de anio anda.")
