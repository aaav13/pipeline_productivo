# Hoja de ruta

**Entrega:** jueves 10/12, presencial (pipeline en vivo + examen). **Video individual:** 13/12.

Estados: ⬜ pendiente · 🔄 en curso · ✅ hecho. Lo marcado *opcional* se recorta primero si no llegamos.

## Decisiones del 07/12

- **El código base es el de Manuel** (rama `hallazgos-y-experimentos`, mergeada a `main`). Lo que había en `main` antes (ingesta con `TRY_CAST`, FE con `delta_log`) quedó guardado en la rama `alejandro-delta-log`.
- **La VM es `pipeline-vm`** (Alejandro, `southamerica-east1-a`), no `desktop-jr`. Cobra mientras está prendida: se apaga al terminar.
- **Las estrategias son `E1_reentrena` y `E2_estatico`**, no las de [plan.md](plan.md). El experimento de inflación entra como parte del FE de las dos (deltas y ratios), no como estrategia propia. Ver [README](../README.md#las-dos-estrategias).

---

## Lo que ya está hecho

Detalle y números en [hallazgos.md](hallazgos.md); el porqué de cada decisión en [DECISIONES.md](DECISIONES.md).

| Bloque | Qué quedó |
|---|---|
| Setup | Repo, Python 3.12 + `uv.lock`, VM `pipeline-vm`, bucket con la historia |
| Pipeline | Los 7 pasos de punta a punta: ingesta, calidad pre (con tests), FE, calidad post (PSI), score con E1 y E2, ganancia real de M-2 y AUC, reporte |
| Campeona | Veto por salud (cuántos manda, con qué probabilidad) y después ganancia con 5% de margen. 25 verificaciones en `tests/test_campeon.py` |
| Modelado | Corte deducido (2,5%), reentreno con M-5..M-3, undersampling 0,2 con desinflado, sin calibración, las 1.280 variables, hiperparámetros por defecto (Optuna no les ganó) |
| Operación | Tablero (`tools/tablero.py`), `tools/reiniciar.py`, errores con instrucciones, hoja del jueves ([EN_CLASE.md](EN_CLASE.md)) |
| Ensayo | 202001–202006 encadenados en `desktop-jr`: 200–215 s por mes en régimen, 379 s el primero (límite 900) |

---

## Lo que falta

### 1. Dejar lista `pipeline-vm` (lunes 7 – martes 8)

Es el camino crítico: sin esto no hay jueves.

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 1.1 | Revisar que la historia de `pipeline-vm` tenga el formato que espera el código de Manuel (se armó con la ingesta vieja; él la siembra con `tools/sembrar_historia.py`). Rearmarla si hace falta | — | ✅ 2019 sola, sin clase, 152 DOUBLE + 2 BIGINT (igual que la ingesta nueva). Los 2020 estaban en parquet: se pasaron a csv en `~/stash2020/csv/` |
| 1.2 | En la VM: `git pull` y `uv sync` | — | ✅ |
| 1.3 | Correr 202001 a 202006 en orden, desde `~/stash2020`, y anotar los tiempos de cada mes | 1.1, 1.2 | ✅ 07/12, ingesta vieja: 317, 181, 180, 185, 188, 188 s (Manuel: 379, 245, 230, 202, 198, 216) |
| 1.4 | Revisar el reporte y las salidas contra el ensayo de Manuel (`hallazgos.md` §14): misma campeona, ganancias parecidas | 1.3 | ✅ Ganancias de 202001–202004 **idénticas al peso** a las de Manuel, misma campeona (E1) los seis meses, E2 vetada en 202006 |
| 1.5 | Medir la VM recién prendida contra la VM quieta (el efecto `apt` de `hallazgos.md` §16) | 1.3 | ⬜ |

### 2. Que funcione en manos de los tres (martes 8)

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 2.1 | `uv sync` funcionando en las tres laptops | — | 🔄 (Alejandro ✅) |
| 2.2 | Manuel y Alex entran a `pipeline-vm` con `gcloud compute ssh` y hacen `sudo -u alejandro -i` (tienen rol Editor en el proyecto) | — | ⬜ |
| 2.3 | Cada uno corre un mes con el tablero siguiendo [EN_CLASE.md](EN_CLASE.md) (devolver 202006 con `reiniciar.py` y volver a correrlo) | 1.3, 2.2 | ⬜ |

### 3. Mejoras al pipeline (lunes 7 – martes 8, *opcionales*)

Se hacen en la laptop, con commit y push; nunca en la VM. Cada una tiene que pasar los tests y no cambiar las decisiones ya tomadas (`tools/repasar_campeon.py`).

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 3.1 | Llevar el `TRY_CAST` de `alejandro-delta-log` al `paso01` de Manuel (un valor roto queda NULL en vez de cortar la ingesta). Decisiones 26 y 27 | — | ✅ |
| 3.2 | Arreglar el falso positivo de PSI en la familia `Finiciomora`: aplicarle `RESTAR_MODA` como al resto de las fechas (`hallazgos.md` §8) | — | ⬜ |
| 3.3 | `tools/romper_archivo.py`: generar archivos rotos (meses salteados, columnas borradas, tipos cambiados, duplicados, valores absurdos) y anotar qué hace el pipeline con cada uno | — | ✅ 07/12: `tools/bateria_pruebas.py`, 12 casos sobre una copia en la VM. 11 bien de entrada; el 12 (202008) encontró que paso04 cortaba por columnas apagadas → DECISIONES 30, y con el arreglo pasa |
| 3.4 | Medir `delta_log` (nuestro experimento de inflación) contra el FE de Manuel en el banco de 2019 (`tools/lab2019.py`). Solo se cambia el FE si gana con margen | — | ⬜ |
| 3.5 | Agregar `optuna` y `scikit-learn` a `pyproject.toml` para poder reproducir los experimentos (el pipeline no las usa) | — | ⬜ |
| 3.6 | Limitar el SSH del firewall a nuestras IPs (hoy el puerto 22 está abierto; entra solo quien tenga clave) | — | ⬜ |

### 4. Compañeros y participación (cuando haya un rato)

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 4.1 | Relevar los experimentos de los compañeros (Zulip, #Experimentos - Lunes) en [experimentos_companeros.md](experimentos_companeros.md) | — | ⬜ |
| 4.2 | Dejar preguntas en los hilos de esos experimentos (puntos de participación) | 4.1 | ⬜ |
| 4.3 | *Opcional:* sumar una estrategia de un compañero como tercer retador. A esta altura, solo si es barata y entra en los 15 minutos | 4.1 | ⬜ |

### 5. Cierre (miércoles 9)

| # | Qué hay que hacer | Necesita | Estado |
|---|---|---|---|
| 5.1 | Simulacro completo con [EN_CLASE.md](EN_CLASE.md): VM apagada → prender → tablero → tres meses seguidos | 1–2 | ⬜ |
| 5.2 | Dejar la VM lista: historia 2019 + 202001–202006, reporte cargado, `input/` vacío, **apagada** | 5.1 | ⬜ |
| 5.3 | Poner al día [plan.md](plan.md) y [DAG.md](DAG.md) (todavía describen las estrategias y los pasos del esqueleto) | — | ⬜ |
| 5.4 | Preparar respuestas para el examen: con qué meses se entrena, por qué dos estrategias, cómo se elige la campeona, qué está optimizado y qué no | — | ⬜ |

### 6. Jueves 10 y después

| # | Qué hay que hacer | Estado |
|---|---|---|
| 6.1 | Entrega en vivo, siguiendo [EN_CLASE.md](EN_CLASE.md). Apagar la VM al terminar | ⬜ |
| 6.2 | Video individual (13/12, 5 min): explicar el pipeline para que se pueda reproducir | ⬜ |

**Pendiente de la cátedra:** usuarios con acceso al repo (seguir Zulip).
