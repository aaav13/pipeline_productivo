#!/bin/bash
# Que esta haciendo la VM. Para mirar al volver, sin tener que acordarse de nada.
#     bash tools/estado.sh
LOG=/home/ds/modelo/lab2019
echo "=== $(date '+%F %T')  carga: $(uptime | sed 's/.*average: //') (8 nucleos) ==="
echo
echo "--- corriendo ahora ---"
pgrep -af "tools/.*\.(py|sh)" | sed 's/ --.*//' || echo "  (nada)"
echo
echo "--- el encadenado de la noche ---"
tail -6 "$LOG/de_noche.log" 2>/dev/null || echo "  (no arranco)"
echo
echo "--- experimentos de 2019 ---"
tail -3 "$LOG/experimentos.log" 2>/dev/null || echo "  (no hay log)"
echo
echo "--- optuna: trials completados ---"
grep -c "^  trial" "$LOG/optuna.log" 2>/dev/null || echo "  0"
grep "^  trial" "$LOG/optuna.log" 2>/dev/null | sort -t$'\n' -k1 | tail -3
echo
echo "--- resultados ya escritos ---"
ls -1t "$LOG"/*.csv 2>/dev/null | head -8 || echo "  (ninguno)"
