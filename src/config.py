"""Rutas, parámetros y tipos compartidos por todos los pasos."""
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

INPUT = RAIZ / "input"
BACKUP = RAIZ / "backup"
OUTPUT = RAIZ / "output"
DASHBOARDS = RAIZ / "dashboards"
DB = RAIZ / "db" / "pipeline.duckdb"
HISTORIA = RAIZ / "datos" / "historia"
EXTERNOS = RAIZ / "datos" / "externos"
MODELOS = RAIZ / "modelos"
LOGS = RAIZ / "logs"

PRESUPUESTO_SEG = 15 * 60          # límite de la consigna
PRIMER_PERIODO = 201901            # primer mes de la historia
ULTIMO_CON_TARGET_TRAIN = 201910   # último mes con target usado para definir estrategias

# Ganancia de ESTA competencia (la 02). Antes estaban las de la 01 (780.000 / 20.000),
# que daban toda la plata un 37,5% baja.
GANANCIA_ACIERTO = 1_072_500
COSTO_ESTIMULO = 27_500

# Punto de equilibrio: estimular paga mientras P(BAJA+2) supere este valor.
# Sale de la consigna, no de ajustar nada contra los datos. Ver docs/hallazgos.md §4.
UMBRAL = COSTO_ESTIMULO / (GANANCIA_ACIERTO + COSTO_ESTIMULO)   # 0,025

# --- Modelado (ver docs/hallazgos.md y DECISIONES.md 9, 12, 14) -----------------
SEMILLAS = (800011, 800029, 800053, 800077, 800101)   # el ensamble promedia estas
RETENCION = 0.2            # fracción de negativos que sobrevive al undersampling
RONDAS = 500               # provisorio: pendiente la curva de rondas
VENTANA_TRAIN = (5, 4, 3)  # meses hacia atrás: [M-5, M-4, M-3], los últimos etiquetados
MESES_HISTORIA_FE = 9      # historia que necesita el FE para lags y ventanas de 3

PARAMS_LGB = dict(objective="binary", learning_rate=0.027, num_leaves=31,
                  min_data_in_leaf=200, feature_fraction=0.5, max_bin=255,
                  verbosity=-1, num_threads=8)

# --- Regla campeón-retador (DECISIONES 11) ---------------------------------
# Primero se pregunta quién está SANO, y recién después quién ganó más.
# La comparación de ganancia entre dos meses es ruido (1,2% de diferencia en
# 202001); que un modelo pase a mandar 8 veces más clientes, no lo es.
CAMPEON_POR_DEFECTO = "E1_reentrena"
MESES_PARA_CAMBIAR_CAMPEON = 2    # meses cerrados antes de dejar que los datos manden
MARGEN_CAMPEON = 0.05             # el retador no destrona empatando: tiene que ganar por 5%
VETO_TASA_ABSOLUTA = 0.12         # mandar a más del 12% de la cartera es señal de alarma
VETO_FACTOR = 2.0                 # o el doble de lo que esa misma estrategia venía mandando
                                  # (vale para los dos síntomas: cuántos manda y con qué
                                  #  probabilidad media lo dice)

# Se mira la tasa de envío Y la probabilidad media, porque hay una falla que la
# tasa no puede ver: E2_estatico manda un top-k congelado, así que su tasa es la
# misma todos los meses pase lo que pase, y su descalibración sólo aparece en la
# probabilidad (hallazgos.md §14.4).
VETO_PROB_ABSOLUTA = UMBRAL       # si la probabilidad MEDIA de la cartera pasa el punto de
                                  # equilibrio, el modelo está diciendo que conviene estimular
                                  # al cliente promedio. Eso no es un mes raro, es un modelo roto
AVISO_PROB_BAJA = 0.5             # cae a menos de la mitad de su historia: AVISA, no veta.
                                  # La asimetría es a propósito: mandar de más cuesta plata
                                  # (27.500 por estímulo errado), mandar de menos sólo deja
                                  # plata sobre la mesa. Y en 202002 la tasa base de verdad
                                  # se cayó un 60% (§14.3): un modelo bien calibrado TIENE
                                  # que bajar su probabilidad ahí, y vetarlo sería castigarlo
                                  # por tener razón. Sin las etiquetas no se distinguen los
                                  # dos casos, y las etiquetas llegan dos meses después


class ErrorBloqueante(Exception):
    """Error que impide seguir: el pipeline se corta y avisa."""


@dataclass
class Contexto:
    """Lo que cada paso le pasa al siguiente durante una corrida."""
    periodo: int
    alertas: list = field(default_factory=list)
    tiempos: dict = field(default_factory=dict)
    feats: object = None        # features de la ventana, las pasa paso03 a paso04 y paso05
    campeon: str = None         # estrategia que mandó la recomendación de este mes
    resumen: dict = field(default_factory=dict)   # números del mes para el reporte

    @property
    def archivo_input(self) -> Path:
        return INPUT / f"{self.periodo}.csv"

    @property
    def archivo_historia(self) -> Path:
        return HISTORIA / f"{self.periodo}.parquet"


def mes_anterior(periodo: int) -> int:
    anio, mes = divmod(periodo, 100)
    return (anio - 1) * 100 + 12 if mes == 1 else periodo - 1


def menos(periodo: int, k: int) -> int:
    """El mes que está k meses antes de `periodo`."""
    i = (periodo // 100) * 12 + (periodo % 100) - 1 - k
    return (i // 12) * 100 + (i % 12) + 1


def meses_entrenamiento(periodo: int) -> list:
    """Los 3 últimos meses ETIQUETADOS parado en `periodo`.

    La clase de un mes se conoce dos meses después, así que el más nuevo
    utilizable es M-3 (su clase se cierra en M-1).
    """
    return sorted(menos(periodo, k) for k in VENTANA_TRAIN)
