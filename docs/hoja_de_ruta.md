# Hoja de ruta

**Entrega:** jueves 10/12, presencial (pipeline en vivo + examen). **Video individual:** 13/12.

Las tareas están **en el orden en que hay que hacerlas**. La columna "Necesita" dice qué tiene que estar listo antes. Lo marcado como *extra* suma puntos pero se recorta primero si no llegamos.

Estados: ⬜ pendiente · 🔄 en curso · ✅ hecho

**Ritmo sugerido:** bloques 1–2 el viernes, 3–4 el sábado, 5 el domingo, 6 de lunes a martes y 7 el miércoles.

---

## 1. Setup

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 1.1 | Repo en GitHub con el esqueleto y compartido con los tres | — | ✅ |
| 1.2 | `uv sync` funcionando en las tres laptops | 1.1 | ⬜ |
| 1.3 | Definir y dejar lista la VM en la nube: clonar el repo, `uv sync`, acceso seguro (firewall limitado a nuestras IPs) | 1.1 | ⬜ |
| 1.4 | Definir el bucket: qué se guarda ahí (historia, modelos, reportes) y cómo se copia a la VM | 1.3 | ⬜ |

## 2. Investigación de estrategias

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 2.1 | **Investigar los experimentos de los compañeros** (Zulip, #Experimentos - Lunes) y completar `docs/experimentos_companeros.md` | — | ⬜ |
| 2.2 | Hacer preguntas en Zulip en los hilos de esos experimentos (puntos de participación) | 2.1 | ⬜ |
| 2.3 | Confirmar qué es el "baseline con Optuna" que está en el bucket `b1` (¿el mismo del experimento?) | — | ⬜ |
| 2.4 | **Elegir 2–3 estrategias de los compañeros** para sumar a las nuestras (ganancia, originalidad, que entre en 15 min, esfuerzo) | 2.1 | ⬜ |

## 3. Datos

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 3.1 | Cargar 201901–202006 en `datos/historia/` (un parquet por mes) y subirlo al bucket | 1.4 | ⬜ |
| 3.2 | Base DuckDB con las tablas: `meses_procesados`, `scores`, `ganancia`, `calidad`, `alertas`, `tiempos` | — | ⬜ |
| 3.3 | `paso02_calidad_pre`: columnas, tipos, duplicados, missings, rangos | 3.1 | ⬜ |
| 3.4 | `paso03_fe`: portar `fe.py` del experimento (lags + deltas relativos) | 3.1 | ⬜ |

## 4. Modelos base

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 4.1 | Entrenar **E1 estático** con datos hasta 201910 y guardar modelo + metadata | 3.4 | ⬜ |
| 4.2 | Entrenar **E2 deltas relativos** (nuestro experimento de inflación) | 3.4 | ⬜ |
| 4.3 | Definir el punto de corte (cantidad de envíos) con 2019 | 4.1 | ⬜ |
| 4.4 | Sacar el ranking de importancia de variables (sirve para los chequeos de calidad) | 4.1 | ⬜ |

## 5. Pipeline de punta a punta

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 5.1 | `paso05_score`: aplicar las estrategias, el campeón escribe `output/churn_<yyyymm>.csv` | 4.1, 4.2, 3.2 | ⬜ |
| 5.2 | `paso06_target_lag`: calcular el target de M-2 y la ganancia realizada | 5.1 | ⬜ |
| 5.3 | Implementar las estrategias de los compañeros elegidas | 2.4, 5.1 | ⬜ |
| 5.4 | Regla campeón–retador (cuándo una estrategia pasa a mandar la recomendación) | 5.2 | ⬜ |
| 5.5 | `paso07_dashboard` v1: semáforo, envíos, ganancia por estrategia, alertas, tiempos | 3.2 | ⬜ |
| 5.6 | **Primera corrida 202001–202006 en la VM**, midiendo tiempos | 5.1–5.5 | ⬜ |

**Hito:** al terminar este bloque, el pipeline corre los 6 meses en la VM y genera salida + dash, aunque sea básico.

## 6. Probar, romper y pulir

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 6.1 | `tools/romper_archivo.py`: meses salteados, columnas borradas, missings, tipos cambiados, duplicados, valores absurdos | 3.3 | ⬜ |
| 6.2 | `paso04_calidad_post`: PSI y missings en las variables top | 4.4 | ⬜ |
| 6.3 | Probar el pipeline con muchos archivos rotos y anotar qué pasa | 6.1 | ⬜ |
| 6.4 | Si algún paso se pasa de tiempo, optimizar o mover trabajo al entrenamiento | 5.6 | ⬜ |
| 6.5 | Dash v2: vista negocio vs. vista data scientist, curvas de ganancia, drift, estabilidad | 5.5 | ⬜ |
| 6.6 | *Extra:* correcciones automáticas en variables top (imputar con el último valor del cliente) | 6.2 | ⬜ |
| 6.7 | *Extra:* E3 dinámico (reentreno con ventana móvil, mismos hiperparámetros) | 6.4 | ⬜ |
| 6.8 | *Extra:* E4 "la película" (features de scores pasados) | 5.1 | ⬜ |

## 7. Ensayo general

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 7.1 | Simulacro del día de clase: copiar meses de a uno; **cada uno de los tres opera una vez** | todo lo anterior | ⬜ |
| 7.2 | README final + DAG + DECISIONES completos | 7.1 | ⬜ |
| 7.3 | Preparar respuestas: con qué meses entrenamos, qué estrategias y por qué, qué está optimizado | 7.1 | ⬜ |
| 7.4 | Dejar la VM lista: historia hasta 202006, dash cargado, `input/` vacío | 7.1 | ⬜ |

## 8. Después del 10/12

| # | Qué hay que hacer | Estado |
|---|---|---|
| 8.1 | Video individual (5 min, Michelina) explicando el pipeline para que se pueda reproducir | ⬜ |

**Pendiente de la cátedra:** fecha límite y usuarios con acceso al repo (seguir Zulip).

---

## Camino crítico

`VM + bucket` → `historia en parquet` → `FE` → `E1/E2 entrenados` → `score` → `corrida 202001–202006` → `simulacro`

Si algo de esta cadena se atrasa, se corre todo lo demás. Lo que queda fuera (dash v2, extras) se recorta primero.
