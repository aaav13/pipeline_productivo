# Plan del pipeline

## 1. Infraestructura

**Dónde corre:** VM de Google Cloud de Alex: 8 vCPU, 64 GB de RAM. Jupyter en el puerto 8888. Los datos van en un bucket personal (el baseline con Optuna ya está en `b1`).

**Reglas:**

- **GitHub es la fuente de verdad del código.** En la VM se hace `git pull`. No se edita código a mano en Jupyter.
- **El bucket guarda datos, modelos y reportes.** Al arrancar se copia lo necesario al disco de la VM, porque leer directo del bucket montado es lento.
- **Un solo comando por mes:** `uv run run.py 202007`. Se puede lanzar desde la terminal de Jupyter.
- **Seguridad (pendiente con Alex):** limitar el puerto 8888 en el firewall a nuestras IPs (y a la de la facultad el 10/12) y cambiar la clave al terminar.

**uv** no es un orquestador: es el gestor de entorno y dependencias. `uv.lock` fija las versiones exactas y `uv sync` deja a los tres y a la VM con el mismo entorno. Eso suma en industrialización. El orquestador es `run.py`.

## 2. Base de datos: DuckDB

Un solo archivo (`db/pipeline.duckdb`), sin servidor, lee parquet directo y es lo que se vio en clase.

| Tabla | Contenido |
|---|---|
| `meses_procesados` | período, fecha y hora, estado (ok / error), tiempo total, hash del archivo |
| `historia` | vista sobre `datos/historia/*.parquet` (un parquet por mes) |
| `externos` | índices (IPC, etc.) y cualquier dato que no esté en el dataset |
| `scores` | período, cliente, estrategia, probabilidad, enviar |
| `ganancia` | período, estrategia, ganancia esperada, ganancia realizada (se completa en M+2) |
| `calidad` | período, chequeo, variable, valor, umbral, resultado |
| `alertas` | período, nivel (info / warning / bloqueante), mensaje |
| `tiempos` | período, paso, segundos |

El score además queda en `output/churn_<yyyymm>.csv`, porque es lo que miran.

## 3. Chequeos de calidad (antes y después del FE)

Flujo: `csv → chequeos pre → FE → chequeos post → score`.

| Chequeo | Si falla |
|---|---|
| Falta el mes anterior (te dan 202004 sin 202003) | **Frena** con mensaje claro |
| El mes ya fue procesado | **Frena** (cada archivo se procesa una sola vez) |
| Faltan columnas o cambió el tipo | Frena si es una variable clave; si no, avisa e imputa |
| Clientes duplicados o `numero_de_cliente` nulo | Deduplica y deja alerta |
| % de missings por variable vs. histórico | Alerta. Si es una variable top del modelo, corrige (último valor del cliente) |
| Valores fuera de rango (negativos imposibles, outliers extremos) | Alerta y recorte |
| Drift (PSI) en las top 20–30 variables por importancia | Alerta en el dash |
| Distribución del score y cantidad de envíos vs. meses anteriores | Alerta si cambia mucho |

**Clave:** sacar el ranking de importancia del modelo final para saber en qué variables concentrar los chequeos y las correcciones.

Para probarlo: un script que "rompe" archivos a propósito (meses salteados, columnas borradas, missings, tipos cambiados, valores absurdos, duplicados).

## 4. Estrategias

Al menos 2 corren siempre. Una sola manda la recomendación.

**Base:** E1 + E2 (nuestro experimento de inflación) son obligatorias. Se suman **2–3 estrategias de los experimentos de los compañeros**, a elegir después del relevamiento en `experimentos_companeros.md`. E3 y E4 son ideas propias: entran si llegamos.

| # | Estrategia | Idea | Por qué |
|---|---|---|---|
| E1 | **Estático (baseline)** | Entrenado hasta 201910, nunca se toca | Referencia: muestra cómo se degrada el modelo |
| E2 | **Deltas relativos** | Ganador del experimento: `slog(x_t) − slog(x_{t−k})` (~289M vs ~284M del baseline) | Lo que aprendimos en el experimento colaborativo |
| E3 | **Dinámico** | Mismos hiperparámetros; se reentrena cada mes con ventana móvil de los últimos meses con target, undersampleando a los que continúan | Se adapta a la historia reciente. Hay que medir el tiempo |
| E4 | **La película** | Features del historial de scores del cliente: score del mes anterior, tendencia, meses seguidos en el top | Usa la película en vez de la foto. Un cliente que siempre aparece como baja y no se va es un dato |
| — | Especialistas (opcional) | 2 modelos por segmento (por ejemplo, antigüedad corta vs. larga) | Sugerencia del profe |
| — | De los compañeros | Revisar los experimentos de los otros grupos | Exploración + participación en Zulip |

**Cuál decide: campeón–retador.** Uno manda la recomendación y los otros corren en paralelo. El campeón cambia con una regla explícita sobre la ganancia realizada con retraso (por ejemplo, si un retador le gana 2 meses seguidos). La regla y los cambios quedan en el reporte.

**Punto de corte:** cantidad de envíos fija en la zona plana (3.000–6.500) o ranking por mes; definir con 2019.

**Pendiente:** confirmar si el "baseline con Optuna" de Alex es el mismo del experimento.

## 5. Dash (`dashboards/reporte.html`)

HTML estático generado desde DuckDB en cada mes. Se abre desde el Jupyter de la VM o se copia al bucket.

**Analista de negocio:**

- Semáforo: ¿el mes se procesó OK? ¿Hay alertas?
- Envíos del mes y evolución.
- Ganancia esperada vs. realizada.
- Link al archivo de salida.

**Data scientist:**

- Ganancia realizada por estrategia y por mes; quién es el campeón y por qué.
- Curvas de ganancia y su estabilidad al sumar meses.
- Distribución del score por mes.
- Drift (PSI) y missings en las variables top.
- Tiempos por paso vs. el límite de 15 minutos.
- Historial de alertas.

Llega al 10/12 con 202006 cargado. 202005 y 202006 aparecen con ganancia "pendiente".
