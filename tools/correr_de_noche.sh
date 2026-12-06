#!/bin/bash
# Deja la VM trabajando sola, sin depender de que haya alguien conectado.
#
# El problema que resuelve: si lanzas algo desde una terminal por ssh y despues
# cerras la notebook, la conexion se corta, el shell remoto recibe SIGHUP y se
# lleva puesto lo que estaba esperando. Los trabajos lanzados con nohup
# sobreviven, pero el script que los ENCADENA, no. O sea que el primero termina
# y el segundo nunca arranca.
#
# Este se lanza desacoplado de cualquier terminal:
#
#     cd /home/ds/pipeline_productivo
#     setsid nohup bash tools/correr_de_noche.sh < /dev/null > /dev/null 2>&1 &
#
# y despues te podes ir. Lo que hace:
#   1. espera a que se libere la VM (un trabajo pesado a la vez);
#   2. trae el codigo nuevo, si puede;
#   3. corre Optuna, 100 trials.
#
# Mientras algo corra al 100% de CPU, el memcpu de la catedra no apaga la
# maquina: apaga solo con CPU bajo 10% por 15 min. Cuando Optuna termine, la VM
# va a quedar ociosa y se va a apagar sola, que es lo que queremos.
set -u
cd /home/ds/pipeline_productivo || exit 1
LOG=/home/ds/modelo/lab2019
mkdir -p "$LOG"
exec >> "$LOG/de_noche.log" 2>&1

echo "=== arranca $(date '+%F %T') ==="

while pgrep -f "tools/(experimentos2019|canaritos|escalera_variables)\.py" > /dev/null; do
    sleep 30
done
echo "VM libre $(date '+%F %T')"

# El codigo nuevo es deseable, no imprescindible: si el pull falla, se corre
# con lo que hay en vez de no correr nada en toda la noche.
traer_codigo() {
    git pull -q --ff-only && return 0
    # Caso tipico: un script dejo un artefacto en docs/ sin versionar, y despues
    # alguien versiono ese mismo archivo. Git aborta antes que pisarlo. Se aparta
    # (se mueve, no se borra) y se reintenta una vez.
    echo "el pull choco; aparto los artefactos sin versionar de docs/ y reintento"
    mkdir -p "$LOG/apartado"
    git ls-files --others --exclude-standard docs/ | while read -r f; do
        mv -f "$f" "$LOG/apartado/" && echo "  aparte $f"
    done
    git pull -q --ff-only
}
traer_codigo && echo "codigo al dia: $(git log --oneline -1)" \
             || echo "no pude traer el codigo nuevo, sigo con el que ya estaba"

echo "arranca optuna $(date '+%F %T')"
/home/ds/.venv/bin/python -u tools/optuna2019.py --trials 100 >> "$LOG/optuna.log" 2>&1
codigo=$?
echo "=== optuna termino $(date '+%F %T') con codigo $codigo ==="
