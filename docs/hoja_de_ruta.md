# Hoja de ruta

Entrega: **jueves 10/12** (presencial). Video individual: **13/12**.

Estados: ⬜ pendiente · 🔄 en curso · ✅ hecho. **Owner**: quién lo hace y lo puede explicar (completar entre los tres).

## Fase 0 · Setup (jue 3 – vie 4/12)

| Paso | Qué | Owner | Estado |
|---|---|---|---|
| 0.1 | Crear el repo en GitHub con este esqueleto y compartirlo | Alejandro | ⬜ |
| 0.2 | `uv sync` funcionando en las tres laptops y en la VM | todos | ⬜ |
| 0.3 | VM: firewall del 8888 limitado a nuestras IPs, clonar el repo | Alex | ⬜ |
| 0.4 | Subir al bucket el csv.gz y la historia en parquet (201901–202006) | | ⬜ |
| 0.5 | Confirmar qué es el "baseline con Optuna" de `b1` | Alex | ⬜ |

## Fase 1 · Ingesta, calidad y FE (vie 4 – sáb 5/12)

| Paso | Qué | Owner | Estado |
|---|---|---|---|
| 1.1 | `paso01_ingesta`: validar nombre y período, mes anterior presente, no reprocesar, csv → parquet | | 🔄 (esqueleto) |
| 1.2 | Cargar 201901–202006 en `datos/historia/` y en DuckDB | | ⬜ |
| 1.3 | `paso02_calidad_pre`: columnas, tipos, duplicados, missings, rangos | | ⬜ |
| 1.4 | `paso03_fe`: portar `src/fe.py` del experimento (lags + deltas relativos) | | ⬜ |
| 1.5 | `paso04_calidad_post`: PSI y missings en las variables top | | ⬜ |
| 1.6 | Script para "romper" archivos (`tools/romper_archivo.py`) | | ⬜ |

## Fase 2 · Estrategias y scoring (sáb 5 – dom 6/12)

| Paso | Qué | Owner | Estado |
|---|---|---|---|
| 2.1 | Entrenar E1 (estático) con datos hasta 201910 y guardar modelo + metadata | | ⬜ |
| 2.2 | Entrenar E2 (deltas relativos) | | ⬜ |
| 2.3 | Definir el punto de corte (envíos) con 2019 | | ⬜ |
| 2.4 | `paso05_score`: aplicar las N estrategias, campeón → `output/churn_<yyyymm>.csv` | | ⬜ |
| 2.5 | `paso06_target_lag`: calcular el target de M-2 y completar la ganancia realizada | | ⬜ |
| 2.6 | Medir cuánto tarda E3 (reentreno con ventana móvil) en la VM | | ⬜ |

## Fase 3 · Estrategias extra y dash (lun 7 – mar 8/12)

| Paso | Qué | Owner | Estado |
|---|---|---|---|
| 3.1 | E3 dinámico (si entra en el tiempo) | | ⬜ |
| 3.2 | E4 "la película" (features de scores pasados) | | ⬜ |
| 3.3 | Regla campeón–retador | | ⬜ |
| 3.4 | Revisar estrategias de los otros grupos + preguntas en Zulip | todos | ⬜ |
| 3.5 | `paso07_dashboard`: reporte.html con vista negocio y vista DS | | ⬜ |
| 3.6 | Correr 202001–202006 de punta a punta en la VM, con tiempos | | ⬜ |
| 3.7 | Probar con archivos rotos y meses salteados | | ⬜ |

## Fase 4 · Ensayo y entrega (mié 9/12)

| Paso | Qué | Owner | Estado |
|---|---|---|---|
| 4.1 | Simulacro del día de clase: copiar meses de a uno, cada uno de los tres opera una vez | todos | ⬜ |
| 4.2 | README final y DAG actualizado | | ⬜ |
| 4.3 | Preparar respuestas: meses de entrenamiento, estrategias, qué está optimizado | todos | ⬜ |
| 4.4 | Dejar la VM lista: dash con 202006 cargado, `input/` vacío | Alex | ⬜ |

## Después

| Paso | Qué | Owner | Estado |
|---|---|---|---|
| 5.1 | Video individual (5 min) explicando el pipeline para que se pueda reproducir | cada uno | ⬜ |
