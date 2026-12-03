# Contexto, fechas y notas de clase

## Fechas

| Fecha | Qué |
|---|---|
| **Jue 10/12** (presencial) | Presentación por grupo: entrega y **puesta a prueba en vivo** del pipeline + examen |
| **Dom 13/12** | Video **individual** (Michelina), 5 min: explicar el pipeline para que se pueda reproducir, siguiendo los lineamientos del video 1 |
| **Lun 14/12** | Si todos entregaron el video: notas finales y cierre |

Pendiente de la cátedra: fecha límite y usuarios con acceso al repo de GitHub ("A DEFINIR" en la consigna).

## Qué pasa el 10/12

- Nos dan **uno o varios meses**, posiblemente **con datos rotos** (missings, columnas cambiadas, meses salteados, etc.).
- Mientras corre, pueden preguntar:
  - cómo funciona el pipeline,
  - qué está optimizado y cómo,
  - con qué meses entrenamos,
  - qué estrategias usamos y por qué.
- **Cualquiera de los tres** tiene que poder contestar y operar.

## Línea de tiempo de los datos

```
2019                                              2020
201901 ... 201910 | 201911  201912 | 202001 202002 202003 202004 | 202005 202006 | 202007 202008 202009
     con target   |   sin target   |  precargados, target conocido |  precargados,  |  los da la cátedra
  (entrenamiento) | (sí en historia|  (ganancia realizada en dash) | target pendiente|  (en vivo, "tocados")
                  |   para lags)   |                               |                |
```

- **Último mes con target para entrenar: 201910.** 201911 y 201912 no tienen target, pero se cargan en la historia porque el FE de 202001 usa lags.
- El target del mes M se conoce recién con M+2. Con 202005 y 202006 cargados ya se puede medir la ganancia realizada de 202001–202004.
- 202005 y 202006 llegan al día de la clase con **ganancia pendiente**. Se completan en vivo cuando entran 202007 y 202008.
- 202009 completa el target de 202007.

## Qué suma puntos

- **Tiempo:** que cada mes entre en los 15 minutos.
- **Industrialización:** que los tres seamos owners de cada paso y sepamos qué hace.
- **Cantidad de estrategias:** revisar las estrategias de los otros grupos (y preguntar en Zulip, en cada experimento: suma puntos de participación).
- **Score** obtenido en los meses.
- **Exploración:** el modelo base + lo distinto que agreguemos para mejorar el score (distinto a lo de los compañeros).
- **Dash.**

## Comentarios del profe

- Un modelo **más estable** a medida que se suman meses suma nota (afinar las curvas de distribución).
- Usar **parquet** en lugar de csv: hace falta un transformador csv → parquet. Ver si conviene un motor SQL liviano (DuckDB).
- **Probar el pipeline muchas veces**, con muchos archivos modificados.
- **Forzar errores**: por ejemplo, si te dan 202004 y no está 202003, el pipeline tiene que avisar que no puede avanzar.
- Usar **2 modelos especialistas** en distintas cosas y elegir en función de la salida.
- Orquestador: un `.py` simple que separe los pasos. Hacer un **DAG de punta a punta** y dejarlo documentado.
- Sugirió **uv** (es gestor de entorno y dependencias, no orquestador; ver `plan.md`).

## Dash (lo que dijo la cátedra)

- Libre creatividad: puede ser un HTML estático, hasta un markdown.
- Tiene que actualizarse fácil con cada mes (ver cómo se habla con la nube).
- Se evalúa **qué tiene**: alertas, información histórica, ratios, etc.
- Pensar en el usuario: qué quiere un analista de negocio (saber que el proceso está OK) y qué quiere un data scientist (qué tan bien funciona el modelo).
- Tiene que llegar con **202006 cargado**, sin target real de 202005 ni 202006.

## Ideas de estrategias del grupo (crudas)

- Todo lo de los experimentos colaborativos.
- **Modelo estático**: entrenado hasta 201910, se le meten los meses y predice. Como no ve la historia reciente, sirve para mostrar cómo se degrada.
- Generar otro modelo: el problema es el tiempo. Con los hiperparámetros ya fijos, ¿se puede reentrenar en 15 min? ¿Sampleo? (ver los experimentos de los compañeros).
- Entender **en qué falla** el modelo a medida que se suman meses. Se pueden tener 3 modelos.
- ¿Sirve meter el **score de meses pasados como feature**?
- Un cliente que siempre predecimos que se va (y no se fue), ¿no es un dato?
- Usar **"la película" en lugar de "la foto"**.
