# Pipeline productivo de churn · DMEyF 2026 (comisión lunes)

Segunda competencia. Grupo: **Alejandro · Manuel Marasco · Alexander Arias**.

El pipeline toma un mes nuevo de clientes (`input/<yyyymm>.csv`), lo valida, le calcula las features, lo puntúa con varias estrategias y genera:

- `output/churn_<yyyymm>.csv`: la recomendación para marketing (`numero_de_cliente`, `probabilidad`, `enviar`).
- `dashboards/reporte.html`: el reporte acumulativo, que se actualiza con cada mes.

Límite: **15 minutos por mes**, desde que se copia el input hasta que están la salida y el reporte.

## Cómo se corre

```bash
# una sola vez, en cualquier máquina (laptop o VM)
uv sync

# cada mes: copiar el archivo a input/ y correr
cp /ruta/202007.csv input/
uv run run.py 202007
```

`run.py` corre los pasos en orden. Si uno falla con un error bloqueante (por ejemplo, falta el mes anterior), se corta y avisa. Si todo sale bien, el csv original se mueve a `backup/`.

## Estructura

```
run.py              orquestador: corre los pasos en orden y mide tiempos
pyproject.toml      dependencias (uv); uv.lock fija las versiones exactas
src/                un archivo por paso del DAG (ver docs/DAG.md)
input/              acá se copia <yyyymm>.csv
backup/             el csv original, una vez procesado
output/             churn_<yyyymm>.csv
dashboards/         reporte.html
db/                 pipeline.duckdb: historia, scores, métricas, alertas
datos/historia/     un parquet por mes (201901 en adelante)
datos/externos/     índices y cualquier dato que no esté en el dataset
modelos/            modelos entrenados + metadata
logs/               un log por mes procesado
docs/               consigna, plan, hoja de ruta, DAG y decisiones
```

Los datos, la base y los modelos **no van a git** (pesan). Viven en el bucket y se bajan a la VM.

## Documentación

| Documento | Qué tiene |
|---|---|
| [docs/hoja_de_ruta.md](docs/hoja_de_ruta.md) | **Qué falta, quién lo hace y para cuándo** |
| [docs/plan.md](docs/plan.md) | Arquitectura, base de datos, chequeos, estrategias y dash |
| [docs/DAG.md](docs/DAG.md) | Los pasos de punta a punta y quién es owner de cada uno |
| [docs/contexto_y_fechas.md](docs/contexto_y_fechas.md) | Fechas, qué evalúan y comentarios del profe |
| [docs/consigna_original.md](docs/consigna_original.md) | La consigna de la cátedra, textual |
| [docs/DECISIONES.md](docs/DECISIONES.md) | Registro de decisiones y por qué |

## Estado

Esqueleto armado. Los pasos todavía son stubs: ver la hoja de ruta.
