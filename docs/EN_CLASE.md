# El jueves, paso a paso

Una hoja para seguir sin pensar. Todo esto está explicado y justificado en el
[README](../README.md); acá sólo está el orden.

Los comandos que empiezan con `gcloud` se corren **en tu compu** (terminal de VS Code,
PowerShell o la de la Mac). Nada se edita en la VM.

La VM es `pipeline-vm` (zona `southamerica-east1-a`) y el proyecto vive en
`/home/alejandro/pipeline_productivo`. **Cobra mientras está prendida**: al terminar,
el último paso de esta hoja la apaga.

---

## Antes de entrar a clase (10 minutos)

**1. Prender la VM.**

```bash
gcloud compute instances start pipeline-vm --zone southamerica-east1-a
```

**2. Esperar un minuto y chequear que esté quieta.** Si Ubuntu está instalando
actualizaciones, el pipeline tarda el doble (448 s contra 203 s). No se desactiva:
se espera.

```bash
gcloud compute ssh pipeline-vm --zone southamerica-east1-a --command "pgrep -af 'unattended-upgrade|apt-get|dpkg|apt\.systemd' | grep -v 'unattended-upgrade-shutdown' || echo 'LIMPIO: nadie instalando'; uptime"
```

Si dice `LIMPIO` y el `load average` está por debajo de 1, seguí. Si lista
procesos, esperá dos minutos y repetí.

El `grep -v` del medio no es adorno: Linux corta el nombre de los procesos a 15
caracteres, así que el que instala (`unattended-upgrade`) y un vigilante que duerme
siempre prendido (`unattended-upgrade-shutdown`) se llaman los dos
`unattended-upgr`. Sin esa exclusión, el chequeo avisa que la máquina está ocupada
cuando no lo está. El `uptime` del final es el desempate: la carga no miente.

**3. Traer el código y levantar el tablero.**

```bash
gcloud compute ssh pipeline-vm --zone southamerica-east1-a --command "sudo -u alejandro bash -lc 'cd ~/pipeline_productivo && git pull && setsid nohup uv run tools/tablero.py > /tmp/tablero.log 2>&1 < /dev/null &'"
```

**4. Abrir el túnel.** Este comando **no devuelve el prompt**: queda ocupado
mientras dure el túnel. Dejá esa pestaña abierta toda la clase.

```bash
gcloud compute ssh pipeline-vm --zone southamerica-east1-a -- -N -L 8900:localhost:8900
```

(Con VS Code conectado a la VM por Remote - SSH, en vez del túnel: pestaña *Ports* →
agregar `8900`.)

**5. Abrir <http://localhost:8900> en el navegador.** Tiene que verse la tabla con
los meses ya procesados.

**6. Chequear que la historia esté completa.** Esto es lo más importante de la hoja
y lo más fácil de olvidar: **202007 no se puede procesar si falta 202006 en la
historia**, y el pipeline te lo dice recién cuando apretás el botón.

```bash
gcloud compute ssh pipeline-vm --zone southamerica-east1-a --command "sudo -u alejandro ls /home/alejandro/pipeline_productivo/datos/historia/"
```

Tienen que estar los doce meses de 2019 **y** 202001 a 202006. Si falta 202006,
procesalo antes de que empiece la clase (está en `input/`, o se vuelve a poner ahí
con `uv run tools/reiniciar.py 202006 --si`).

Con eso, estás listo.

---

## Cuando la cátedra entrega los tres meses

Se hacen **de a uno y en orden**: 202007, después 202008, después 202009. Cada mes
usa la historia de los anteriores, así que el orden no es opcional.

La cátedra pasa un **link** para cada mes. El archivo tiene que terminar en
`input/<yyyymm>.csv` (separado por comas, con encabezado). El paso de csv a parquet
lo hace el pipeline solo (paso 01): no hay que convertir nada a mano.

**7. Traer el archivo a la VM.** Dos caminos, según el link:

- **Link público** (se descarga sin loguearse): lo más rápido es bajarlo **directo
  en la VM**, sin pasar por la compu:

  ```bash
  gcloud compute ssh pipeline-vm --zone southamerica-east1-a --command "sudo -u alejandro bash -lc 'cd ~/pipeline_productivo/input && wget -O 202007.csv \"<link>\"'"
  ```

- **Link que pide login** (Drive, Zulip): bajarlo a la compu y después **arrastrarlo
  a la zona de arriba del tablero** (paso 8), o subirlo con:

  ```bash
  gcloud compute scp 202007.csv pipeline-vm:/tmp/ --zone southamerica-east1-a
  gcloud compute ssh pipeline-vm --zone southamerica-east1-a --command "sudo -u alejandro cp /tmp/202007.csv /home/alejandro/pipeline_productivo/input/"
  ```

**Antes de procesar, mirar el nombre y el formato.** Tiene que quedar exactamente
`input/<yyyymm>.csv`. Si viene comprimido o con otro nombre, se arregla en la VM:

| Viene como | Se arregla con |
|---|---|
| `202007.csv.gz` | `gunzip 202007.csv.gz` |
| `202007.zip` | `unzip 202007.zip` y renombrar el csv de adentro |
| `competencia_202007.csv` u otro nombre | `mv competencia_202007.csv 202007.csv` |

Si el csv trae basura adentro (texto en columnas numéricas, vacíos, `NA`), **no hay
que tocarlo**: el pipeline lo resuelve y lo avisa como alerta. Si corta, el mensaje
dice por qué; se corrige y se vuelve a procesar el mismo mes.

**8. Arrastrarlo a la zona de arriba del tablero** (solo si no está ya en `input/`).
Pesa ~80 MB, tarda un rato. Cuando termina, el mes aparece como *listo para procesar*.

**9. Apretar `Procesar 2020xx`.** Aparece el log en vivo. Tarda **3 a 4 minutos**
(el límite de la cátedra son 15).

**10. Repetir 7-9 con el mes siguiente.** No se pueden encadenar: el tablero procesa
uno a la vez a propósito.

Los tres meses juntos: **10 a 12 minutos**.

---

## Al final

Cada fila de la tabla tiene el link al csv de salida, y arriba está
**Ver el reporte completo**. Desde el navegador se descargan con clic derecho →
Guardar.

**Apagar la VM** (cobra mientras está prendida):

```bash
gcloud compute instances stop pipeline-vm --zone southamerica-east1-a
```

---

## Si el tablero falla

El tablero es una cáscara sobre `run.py`. Lo mismo, tipeando:

```bash
gcloud compute ssh pipeline-vm --zone southamerica-east1-a --command "sudo -u alejandro bash -lc 'cd ~/pipeline_productivo && cp /tmp/202007.csv input/ && uv run run.py 202007'"
```

(primero hay que subir el csv a `/tmp` de la VM:
`gcloud compute scp ~/Desktop/202007.csv pipeline-vm:/tmp/ --zone southamerica-east1-a`)

**No se pierde nada por no usar el tablero.** Es el mismo código.

## Cosas que no son errores

- **Entrás a <http://localhost:8900> y no hay nada.** Casi siempre es que la VM
  está apagada (alguien la apagó, o nunca se prendió) y se llevó puesto el tablero. Se reconoce en la terminal del túnel,
  que dice `connection refused` o `External IP address was not found`. La IP externa
  cambia cada vez que se prende, pero no importa: ningún comando de esta hoja la usa.
  Arrancá de nuevo desde el paso 1 (prender, levantar tablero, túnel) y la historia
  procesada sigue intacta, porque vive en el disco, no en la memoria.
- **El tablero dice que el puerto 8900 está ocupado.** Ya hay uno levantado. Se baja
  con `pkill -f tools/tablero.py` y se vuelve al paso 3.
- **`reiniciar.py` deja el mes pendiente, no procesado.** Borra el parquet de la
  historia a propósito. Si lo usás, el mes siguiente no se puede procesar hasta
  que ese vuelva a correr. Es el paso 6.
- **Salen alertas amarillas.** Son avisos (PSI, vetos de salud), no fallas. El
  pipeline siguió y eligió campeón. Están para explicarlas, no para arreglarlas.
