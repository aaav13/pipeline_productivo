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

# Ganancia (misma que en la competencia; confirmar)
GANANCIA_ACIERTO = 780_000
COSTO_ESTIMULO = 20_000


class ErrorBloqueante(Exception):
    """Error que impide seguir: el pipeline se corta y avisa."""


@dataclass
class Contexto:
    """Lo que cada paso le pasa al siguiente durante una corrida."""
    periodo: int
    alertas: list = field(default_factory=list)
    tiempos: dict = field(default_factory=dict)

    @property
    def archivo_input(self) -> Path:
        return INPUT / f"{self.periodo}.csv"

    @property
    def archivo_historia(self) -> Path:
        return HISTORIA / f"{self.periodo}.parquet"


def mes_anterior(periodo: int) -> int:
    anio, mes = divmod(periodo, 100)
    return (anio - 1) * 100 + 12 if mes == 1 else periodo - 1
