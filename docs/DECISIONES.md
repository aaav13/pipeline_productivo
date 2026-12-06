# Registro de decisiones

Cada decisión de arquitectura o de modelado, con el motivo. Las que salen de un experimento citan la sección de [hallazgos.md](hallazgos.md). Sirve para contestar las preguntas del 10/12 y para el video.

| # | Fecha | Decisión | Por qué | Estado |
|---|---|---|---|---|
| 1 | 03/12 | Corre en la VM de Google Cloud (8 vCPU, 64 GB) | Entorno estándar, recomendado por la cátedra; margen para los 15 min | Decidido |
| 2 | 03/12 | Orquestador = `run.py` con un archivo por paso | Simple, se lee de punta a punta, fácil reemplazar un paso | Decidido |
| 3 | 03/12 | Entorno con `uv` (`pyproject.toml` + `uv.lock`) | Mismo entorno en las tres laptops y en la VM | Decidido |
| 4 | 03/12 | Base de datos: DuckDB en un archivo | Sin servidor, lee parquet directo, visto en clase | Propuesto |
| 5 | 03/12 | Historia en parquet, un archivo por mes | Más rápido y liviano que csv | Decidido |
| 6 | 03/12 | Código en GitHub, datos y modelos en el bucket | Los datos no entran en git; nadie edita código en la VM | Propuesto |
| 7 | 03/12 | El csv se mueve a `backup/` solo si el mes terminó OK | Si falla, se corrige y se vuelve a correr | Propuesto |
| 8 | 03/12 | Esquema campeón–retador para elegir la recomendación | Una sola recomendación, el resto se compara en el reporte | Propuesto |
| 9 | 06/12 | Reentrenar cada mes con los 3 últimos meses **etiquetados** (`M-5, M-4, M-3`) | Medido: un modelo de 2019 empata 6 meses y después se cae de un acantilado (techo 75 vs 205 millones en 202006). `hallazgos.md` §3 | Decidido |
| 10 | 06/12 | Punto de corte **deducido**, no tuneado: `P(BAJA+2) > 2,5%` | Es el punto de equilibrio de la consigna (27.500/1.100.000). Empata con el top-k tuneado (1.253 vs 1.235 millones) sin gastar un mes en validación. `hallazgos.md` §4 | Decidido |
| 11 | 06/12 | Campeón-retador en dos pasos: **primero veto por salud** (una estrategia que manda a más del 12% de la cartera, o al doble de lo que venía mandando, no puede ser campeona gane lo que gane), **después ganancia con margen** del 5% sobre el incumbente, con `MESES_PARA_CAMBIAR_CAMPEON` meses cerrados | El orden es al revés de lo intuitivo y es a propósito. En 202001 la diferencia entre las dos estrategias fue de 1,2% (§10): eso es ruido, y con dos modelos empatados la respuesta correcta no es elegir uno, es no moverse. Lo que **no** es ruido es que un modelo pase de mandar 4.800 clientes a mandar 39.386 (§4): esa señal llega antes que la ganancia, que tarda dos meses. La regla anterior habría coronado a E2_estatico en 202005 por esos 1,2%, justo un mes antes de su derrumbe. `src/paso05_score.elegir_campeon`, probada en `tests/test_campeon.py` (12 verificaciones) | Implementada |
| 12 | 06/12 | Objetivo = BAJA+2 contra el resto, sin pesos | El umbral deducido necesita una probabilidad honesta, y BAJA+1 no paga nada. **Abierto**: con BAJA+1 como medio positivo el techo dio más alto; falta un experimento controlado. `hallazgos.md` §7 | Propuesto |
| 13 | 06/12 | **Sin** calibración extra (ni isotónica ni Platt) | Medido y descartado: la isotónica mensual es la peor de 7 variantes (31% del techo). Trasplanta el nivel de riesgo de un mes al otro. `hallazgos.md` §5 | Decidido |
| 14 | 06/12 | Undersampling de negativos 0,2 con desinflado analítico de las probabilidades | El undersampling infla las probabilidades 5 veces; sin desinflar, el umbral de 2,5% manda 39.386 clientes en vez de 4.800. `hallazgos.md` §4 | Decidido |
| 15 | 06/12 | Optuna se corre **al final**, con métrica de ganancia sobre ventana corrida y puntuando meses de 2019 | Elegir un número en un mes ya resultó ser ruido (el k se movió 55% solo por reshufflear negativos); Optuna elige ocho a la vez. `hallazgos.md` §7 | Propuesto |
