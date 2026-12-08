# Pipeline productivo de churn · DMEyF 2026 (comisión lunes)

Segunda competencia. Grupo: **Alejandro Esquivel · Manuel Marasco · Alexander Arias**.

Todos los meses el banco nos pasa un archivo con la foto de la cartera y nos
pregunta a quién le manda el estímulo de retención. El pipeline responde esa
pregunta sin que nadie tenga que abrir un notebook: toma `input/<yyyymm>.csv`,
lo valida, calcula las features, lo puntúa con dos estrategias, elige cuál
manda y deja dos cosas:

- **`output/churn_<yyyymm>.csv`** — la recomendación para marketing:
  `numero_de_cliente`, `probabilidad`, `enviar`.
- **`dashboards/reporte.html`** — el reporte de control, acumulativo: se
  actualiza con cada mes y nunca se borra lo anterior.

Cada acierto vale **$1.072.500**; cada estímulo mandado al que no se iba cuesta
**$27.500**. Límite de la cátedra: **15 minutos por mes**. Medido en la VM, un
mes tarda entre 3 y 6 minutos.

---

## Cómo se corre un mes

```bash
cp /ruta/202007.csv input/
uv run run.py 202007
```

Eso es todo. `run.py` corre los siete pasos en orden, mide cuánto tarda cada
uno y escribe un log en `logs/202007.log`. Si termina bien, el csv original se
mueve a `backup/` (así un mes no se procesa dos veces por accidente, que la
consigna prohíbe).

La primera vez en una máquina nueva:

```bash
uv sync
```

### Entrar a la VM y probarlo vos mismo

**Esto lo tiene que haber hecho cada uno al menos una vez antes del jueves**, porque
el tutor puede pedirle a cualquiera del grupo que arranque la corrida. No alcanza con
que funcione: tiene que funcionar en manos de los tres.

La VM es **`pipeline-vm`** (zona `southamerica-east1-a`, 8 vCPU, 64 GB), en el
proyecto de Google Cloud de Alejandro. **Cobra mientras está prendida** (~USD 0,57 por
hora): se prende para usarla y se apaga al terminar.

Prender la máquina (tarda ~1 minuto; si ya está prendida, no pasa nada):

```bash
gcloud compute instances start pipeline-vm --zone southamerica-east1-a
```

Entrar, y pasar al usuario `alejandro`, que es el dueño del proyecto (si entrás
como `alejandro`, este paso no hace falta):

```bash
gcloud compute ssh pipeline-vm --zone southamerica-east1-a
```

```bash
sudo -u alejandro -i
```

El `-i` no es un detalle: abre un shell de **login**, que es el que tiene `uv` en el
PATH (`uv` vive en `/home/alejandro/.local/bin`). Sin `-i` el comando no se encuentra.

Ya adentro, ir al proyecto y traer el código al día:

```bash
cd /home/alejandro/pipeline_productivo && git pull && uv sync
```

Al terminar, **apagarla**, desde tu terminal:

```bash
gcloud compute instances stop pipeline-vm --zone southamerica-east1-a
```

Como los seis meses de 2020 ya están consumidos, para ensayar hay que devolver uno.
Primero mirar qué haría, **sin que haga nada**:

```bash
uv run tools/reiniciar.py 202006
```

Si lo que dice tiene sentido, hacerlo y correr el mes como el jueves:

```bash
uv run tools/reiniciar.py 202006 --si
```

```bash
uv run run.py 202006
```

Tarda unos 3 minutos y el log va saliendo por pantalla. Rehacer un mes es seguro: las
semillas son fijas y el sorteo del undersampling no depende del orden de las filas, así
que sale **idéntico** a lo que ya estaba.

Para ver el reporte hay que copiarlo a la compu propia. En **tu** terminal (no en la VM;
salí con `exit` o abrí otra pestaña), si entrás como `alejandro`:

```bash
gcloud compute scp pipeline-vm:/home/alejandro/pipeline_productivo/dashboards/reporte.html ~/Desktop/ --zone southamerica-east1-a
```

Si entrás con **otro** usuario, ese `scp` directo falla con *"No such file or
directory"* (que miente sobre el motivo: es que tu usuario no puede leer el home de
otro). Hay que pasar por `/tmp`. Adentro de la VM:

```bash
sudo cp /home/alejandro/pipeline_productivo/dashboards/reporte.html /tmp/ && sudo chmod 644 /tmp/reporte.html
```

y después, en tu terminal:

```bash
gcloud compute scp pipeline-vm:/tmp/reporte.html ~/Desktop/ --zone southamerica-east1-a
```

Se abre con doble clic, es un html suelto sin dependencias. Lo mismo sirve para el csv
de salida, cambiando la ruta por `output/churn_202006.csv`.

### El tablero: lo mismo, pero con un botón

> Para el día de la corrida hay una hoja aparte, en orden y sin explicaciones:
> [docs/EN_CLASE.md](docs/EN_CLASE.md).

Para quien prefiera no tipear, `tools/tablero.py` hace exactamente lo mismo —arrastrar
el csv, un botón, el log en vivo y el reporte— y por dentro llama al mismo `run.py`.
**No reemplaza a la línea de comandos**: si el tablero falla, se corre a mano y no se
pierde nada.

En la VM, como `alejandro`:

```bash
uv run tools/tablero.py
```

Escucha **sólo en 127.0.0.1**, así que no queda expuesto a internet. Para verlo desde
la propia máquina hay que abrir un túnel, en **tu** terminal:

```bash
gcloud compute ssh pipeline-vm --zone southamerica-east1-a -- -N -L 8900:localhost:8900
```

y abrir <http://localhost:8900>. Esa terminal queda ocupada mientras dure el túnel.

Con VS Code y la extensión **Remote - SSH** conectada a la VM, el túnel no hace falta:
en la pestaña *Ports* se agrega el `8900`.

Subir por el navegador es **opcional**: los meses pesan ~80 MB y un `scp` a `input/`
es más rápido. El tablero toma cualquier cosa que ya esté ahí.

### Prendé la VM diez minutos antes

Al arrancar, Ubuntu se pone solo a instalar las actualizaciones que tenga
pendientes (`unattended-upgrades`). Eso **compite con el pipeline**, y se nota: el
mismo mes 202006, con los mismos datos y el mismo código, tardó

| cuándo | segundos |
|---|---|
| recién prendida la VM, con `apt` instalando | **448** |
| con la máquina quieta | **202,9** |

**2,2 veces más lento.** Sigue entrando en los 900 s de la cátedra, pero se come
media hora de presupuesto en vez de un cuarto, y con tres meses encadenados eso es
la diferencia entre ir cómodo e ir contando los segundos.

No hay que desactivarlo: son actualizaciones de seguridad, y el problema se arregla
con paciencia. Lo que hay que hacer es **prender la VM unos diez minutos antes** y, si hay
apuro, chequear que esté quieta:

```bash
uptime && { pgrep -af "unattended-upgrade|apt-get|dpkg|apt\.systemd" \
  | grep -v "unattended-upgrade-shutdown" || echo "limpio, se puede correr"; }
```

El `grep -v` es necesario: `unattended-upgrade` (el que instala) y
`unattended-upgrade-shutdown` (un vigilante que duerme siempre prendido) comparten
nombre, porque Linux lo corta a 15 caracteres. Sin excluirlo, el chequeo da
siempre "ocupado". El `uptime` es el desempate.

La corrida lenta y la rápida dieron un `churn_202006.csv` **idéntico byte a byte**:
`apt` cuesta tiempo, no resultados.

Ojo con una cosa, para no sacar la conclusión de más: esto pasa cuando hay
actualizaciones **pendientes**, o sea típicamente en el primer arranque del día o
después de varios días sin prender la máquina. Un rato más tarde volvimos a
prenderla, ya sin nada pendiente, y el mes tardó 199,4 s sin esperar nada. El
chequeo de dos segundos de arriba te dice en cuál de los dos casos estás; es más
confiable que la regla de los diez minutos.

Las mediciones de esta sección y de [docs/hallazgos.md](docs/hallazgos.md) se hicieron en
la VM de la cátedra que usó Manuel (`desktop-jr`), antes de pasar a `pipeline-vm`. Las dos
tienen 8 núcleos; los tiempos de `pipeline-vm` se vuelven a medir en el ensayo.

### Si algo sale mal

Un paso puede cortar la corrida a propósito (`ErrorBloqueante`): el archivo
viene vacío, trae la columna de clase, hay clientes duplicados, falta una
columna que había el mes pasado. En ese caso **el csv no se mueve a backup/**:
se arregla lo que haya que arreglar y se vuelve a correr el mismo comando.

Para deshacer un mes ya procesado y correrlo de nuevo desde cero:

```bash
uv run tools/reiniciar.py 202007        # muestra qué va a borrar, sin borrar
uv run tools/reiniciar.py 202007 --si   # lo hace
```

Las alertas (drift, saltos de volumen, vetos) **no cortan** la corrida: quedan
en el log y en el reporte. Esa decisión está explicada en
[docs/DECISIONES.md](docs/DECISIONES.md): si el pipeline se hubiera cortado por
drift en 2020, se habría cortado todos los meses justo cuando más falta hacía.

---

## Qué hace, paso por paso

| Paso | Qué hace |
|---|---|
| `01_ingesta` | Lee el csv y lo guarda como parquet en `datos/historia/` |
| `02_calidad_pre` | Revisa el **crudo** antes de gastar 6 minutos: filas, columnas, duplicados, missings, columnas nuevas o faltantes contra el mes anterior |
| `03_fe` | Features sobre una ventana de 9 meses: 154 columnas base → **1.280 variables** |
| `04_calidad_post` | PSI y missings sobre las 30 variables más importantes del modelo, contra el mes anterior |
| `05_score` | Entrena, puntúa con las dos estrategias, elige campeona y escribe la salida |
| `06_target_lag` | Cierra la ganancia **real** del mes M-2, que es el más nuevo que ya se puede saber |
| `07_dashboard` | Regenera el reporte acumulativo |

El detalle de entradas, salidas y owner de cada paso está en
[docs/DAG.md](docs/DAG.md).

### Por qué M-2

`clase_ternaria` no se observa, se deduce de la presencia: un cliente es BAJA+2
en el mes `m` si está en `m`, está en `m+1` y no está en `m+2`. O sea que recién
dos meses después sabemos qué pasó. Parado en el mes `M`, el mes más nuevo con
etiqueta es `M-2`, y el más nuevo **entrenable** es `M-3`. De ahí sale la
ventana de entrenamiento (`M-3`, `M-4`, `M-5`) y de ahí sale que la ganancia
real de un mes aparezca en el reporte dos meses más tarde.

---

## Las dos estrategias

La consigna pide al menos dos, pero una sola recomendación por cliente.

- **`E1_reentrena`** — se reentrena todos los meses con los tres meses
  entrenables más nuevos, 5 semillas promediadas, undersampling de negativos al
  20%. Corta en el punto de equilibrio: `27.500 / 1.100.000 = 2,5%` de
  probabilidad. Ese corte **no se tunea**, se deduce de los números del negocio.
- **`E2_estatico`** — se entrena **una sola vez** (201907-201909) y queda
  congelada, con un top-k fijo elegido en 201910. Es el retador: sirve para
  medir cuánto vale reentrenar, y para que cuando se rompa, se vea.

Las dos se guardan en la base todos los meses. La que manda es la campeona.

### Cómo se elige la campeona

Dos preguntas, **en este orden**:

1. **¿Quién está sana?** Se mira por dos lados, porque cada uno ve una falla
   que el otro no:
   - **cuántos manda**: más del 12% de la cartera, o el doble de lo que ella
     misma venía mandando → vetada.
   - **con qué probabilidad lo dice**: media arriba del punto de equilibrio
     (2,5%), o el doble de su propia historia → vetada. Si en cambio *baja* a
     menos de la mitad, **avisa y no veta** (el motivo, en `config.py`).

   Una estrategia vetada no puede ser campeona gane lo que gane. El segundo ojo
   existe porque `E2_estatico` manda un top-k congelado: su tasa es la misma
   todos los meses por construcción, así que la tasa nunca la podría vetar.
2. **Entre las sanas, ¿alguna gana por margen?** Tiene que superar a la
   campeona actual por 5% de ganancia realizada acumulada, sobre al menos 2
   meses cerrados. Empatar no destrona.

El orden es al revés de lo intuitivo y es a propósito. En 202001 la diferencia
entre las dos estrategias fue de **1,2%**: eso es ruido, y con dos modelos
empatados la respuesta correcta no es elegir uno, es no moverse. Lo que **no**
es ruido es que un modelo pase de mandar 4.800 clientes a mandar 39.386: esa
señal llega el mismo mes, mientras la ganancia tarda dos. Con la regla puesta
al revés, E2 habría sido coronada en 202005 por esos 1,2%, justo el mes antes
de derrumbarse.

La regla está en `src/paso05_score.elegir_campeon` y se verifica con:

```bash
python3 tests/test_campeon.py     # 25 verificaciones, corre en segundos
```

Y para contestar *"¿un cambio en la regla altera alguna decisión que ya
tomamos?"* sin reentrenar nada, rejugándola sobre los meses ya corridos:

```bash
uv run tools/repasar_campeon.py
```

---

## Estructura

```
run.py              orquestador: corre los pasos en orden y mide tiempos
src/                un archivo por paso, más config.py y fe.py
tests/              pruebas que corren sin datos ni entrenamiento
tools/              utilidades y experimentos (no son parte de la corrida)
input/              acá se copia <yyyymm>.csv
backup/             el csv original, una vez procesado
output/             churn_<yyyymm>.csv
dashboards/         reporte.html
db/                 pipeline.duckdb: scores, ganancia, calidad, corridas
datos/historia/     un parquet por mes
modelos/            E2 entrenada y congelada, más su metadata
logs/               un log por mes procesado
docs/               consigna, plan, DAG, decisiones y hallazgos
```

Todos los parámetros del pipeline están en un solo lugar:
[`src/config.py`](src/config.py). Nada de números sueltos en el medio del
código.

Los datos, la base y los modelos **no van a git** (pesan). Viven en el bucket y
se bajan a la VM.

---

## Documentación

| Documento | Qué tiene |
|---|---|
| [docs/hallazgos.md](docs/hallazgos.md) | **Los experimentos y qué midieron** — incluye los resultados negativos |
| [docs/DECISIONES.md](docs/DECISIONES.md) | Cada decisión, con la evidencia que la respalda |
| [docs/DAG.md](docs/DAG.md) | Los pasos de punta a punta y quién es owner de cada uno |
| [docs/hoja_de_ruta.md](docs/hoja_de_ruta.md) | Qué falta, quién lo hace y para cuándo |
| [docs/plan.md](docs/plan.md) | Arquitectura, base de datos, chequeos y estrategias |
| [docs/contexto_y_fechas.md](docs/contexto_y_fechas.md) | Fechas, qué evalúan y comentarios del profe |
| [docs/consigna_original.md](docs/consigna_original.md) | La consigna de la cátedra, textual |

---

## Estado

El pipeline **corre de punta a punta**. Se procesaron 202001, 202002 y 202003
en 379, 245 y 230 segundos, todos dentro del límite de 900. El paso 06 cerró
202001 contra la realidad: 521 BAJA+2 reales, E1 ganó $246.510.000 y E2
$249.507.500, las dos al 96% de su techo.

Lo que falta está en [docs/hoja_de_ruta.md](docs/hoja_de_ruta.md). Los dos
pendientes grandes:

- **Optuna** (100 trials, varias semillas, métrica de ganancia sobre
  walk-forward) para los hiperparámetros, que hoy son los del notebook de la
  competencia 1.
- **Rehacer tres experimentos usando sólo meses de 2019.** Los experimentos de
  las secciones 3, 4 y 5 de `docs/hallazgos.md` puntuaron meses de 2020, que la
  consigna reserva. Las conclusiones están marcadas una por una según si
  sobreviven o no; está explicado arriba de todo en ese documento.
