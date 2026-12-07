"""Arma el panel 201901-202006 con clase_ternaria, derivada de la presencia del cliente.

clase_ternaria del mes M:
  BAJA+1  si el cliente no esta en M+1
  BAJA+2  si esta en M+1 pero no en M+2
  CONTINUA en otro caso
Hace falta ver hasta M+2, por eso se leen los meses hasta 202008.
"""
import duckdb, time, os

SRC = "/home/ds/datasets/competencia_02_crudo.csv.gz"
OUT = "/home/ds/datasets/panel_201901_202006.parquet"
REF = "/home/ds/datasets/datos_2019.parquet"

d = duckdb.connect(config={"memory_limit": "40GB"})
t0 = time.time()

d.sql(f"""
CREATE TABLE crudo AS
SELECT * FROM read_csv('{SRC}', header=true, sample_size=-1)
WHERE foto_mes <= 202008
""")
print("crudo leido:", d.sql("select count(*) from crudo").fetchall()[0][0], "filas en",
      round(time.time() - t0), "s", flush=True)

# mes como fecha, para poder sumar meses sin pelear con el 12 -> 01
d.sql("CREATE TABLE pres AS SELECT numero_de_cliente, strptime(foto_mes::VARCHAR,'%Y%m') AS m FROM crudo")
d.sql("CREATE INDEX i ON pres(numero_de_cliente, m)")

d.sql(f"""
COPY (
  SELECT c.* EXCLUDE (foto_mes), c.foto_mes,
         CASE
           WHEN p1.numero_de_cliente IS NULL THEN 'BAJA+1'
           WHEN p2.numero_de_cliente IS NULL THEN 'BAJA+2'
           ELSE 'CONTINUA'
         END AS clase_ternaria
  FROM crudo c
  LEFT JOIN pres p1 ON p1.numero_de_cliente = c.numero_de_cliente
       AND p1.m = strptime(c.foto_mes::VARCHAR,'%Y%m') + INTERVAL 1 MONTH
  LEFT JOIN pres p2 ON p2.numero_de_cliente = c.numero_de_cliente
       AND p2.m = strptime(c.foto_mes::VARCHAR,'%Y%m') + INTERVAL 2 MONTH
  WHERE c.foto_mes <= 202006
) TO '{OUT}' (FORMAT parquet, COMPRESSION zstd)
""")
print("panel escrito:", round(os.path.getsize(OUT) / 1048576), "MB en", round(time.time() - t0), "s", flush=True)

print("\n-- control: el panel nuevo contra datos_2019.parquet (que ya estaba) --")
print(d.sql(f"""
SELECT n.foto_mes,
       n.filas, n.baja1, n.baja2,
       r.baja1 AS ref_baja1, r.baja2 AS ref_baja2,
       (n.baja1 = r.baja1 AND n.baja2 = r.baja2) AS coincide
FROM (SELECT foto_mes, count(*) filas,
             sum((clase_ternaria='BAJA+1')::INT) baja1,
             sum((clase_ternaria='BAJA+2')::INT) baja2
      FROM read_parquet('{OUT}') WHERE foto_mes <= 201912 GROUP BY 1) n
JOIN (SELECT foto_mes,
             sum((clase_ternaria='BAJA+1')::INT) baja1,
             sum((clase_ternaria='BAJA+2')::INT) baja2
      FROM read_parquet('{REF}') GROUP BY 1) r USING (foto_mes)
ORDER BY 1
""").df().to_string(index=False))

print("\n-- los meses de 2020 (los que vamos a puntuar) --")
print(d.sql(f"""
SELECT foto_mes, count(*) filas,
       sum((clase_ternaria='BAJA+1')::INT) baja1,
       sum((clase_ternaria='BAJA+2')::INT) baja2
FROM read_parquet('{OUT}') WHERE foto_mes >= 202001 GROUP BY 1 ORDER BY 1
""").df().to_string(index=False))
