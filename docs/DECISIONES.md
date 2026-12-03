# Registro de decisiones

Cada decisión de arquitectura o de modelado, con el motivo. Sirve para contestar las preguntas del 10/12 y para el video.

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
| 9 | | Estrategias finales | | Pendiente |
| 10 | | Punto de corte (cantidad de envíos) | | Pendiente |
| 11 | | Regla para cambiar de campeón | | Pendiente |
