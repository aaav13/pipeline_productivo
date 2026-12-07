"""Tablero web para operar el pipeline sin tipear comandos.

Que es y que NO es
------------------
Es una cascara alrededor de `run.py`. Hace exactamente lo mismo que:

    cp 202007.csv input/ && uv run run.py 202007

y nada mas. No tiene logica de modelado adentro: si manana cambia un paso, el
tablero no se entera. El camino soportado sigue siendo la linea de comandos; si
el tablero falla, se corre a mano y no se pierde nada.

Existe por el criterio 4 de la consigna: que el pipeline lo pueda operar
cualquiera del equipo, no una sola persona.

Como se usa
-----------
En la VM, como usuario ds:

    uv run tools/tablero.py

Escucha SOLO en 127.0.0.1, asi que no queda expuesto a internet. Para verlo
desde la propia maquina hay que abrir un tunel SSH (en la terminal de uno):

    gcloud compute ssh desktop-jr --zone northamerica-northeast2-b -- -L 8900:localhost:8900

y despues abrir http://localhost:8900 en el navegador.

Decisiones de implementacion
----------------------------
- Solo libreria estandar. Agregar streamlit o flask significaria tocar las
  dependencias a tres dias de la entrega, y que `uv sync` falle en la VM es un
  riesgo mucho peor que no tener tablero.
- La subida NO usa multipart: el navegador manda el archivo como cuerpo crudo y
  el nombre va en la query. `cgi.FieldStorage` esta deprecado en 3.12 y
  directamente no existe en 3.13, asi que no se usa.
- Un mes por vez. El pipeline usa los 8 nucleos; dos corridas en paralelo se
  pisan y tardan mas que en serie (lo medimos: un entrenamiento de 28 s paso a
  688 s con la VM compartida).
"""
import json
import mimetypes
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from src import config                                     # noqa: E402

PUERTO = 8900
MES_VALIDO = re.compile(r"^\d{4}(0[1-9]|1[0-2])$")
LOG_VIVO = RAIZ / "logs" / "tablero_ultima_corrida.log"

# Una corrida por vez. El candado protege estas tres variables.
_candado = threading.Lock()
_proceso: subprocess.Popen | None = None
_mes_corriendo: str | None = None
_fin: dict | None = None            # {mes, codigo, segundos} de la ultima corrida


# ------------------------------------------------------------------ estado

def _meses_en(carpeta: Path) -> list:
    if not carpeta.exists():
        return []
    return sorted(p.stem for p in carpeta.glob("*.csv") if MES_VALIDO.match(p.stem))


# Lo que el modelo CREE que va a ganar, con sus propias probabilidades. Se puede
# calcular el mismo dia; la ganancia de verdad recien dos meses despues.
_SQL_ESPERADA = """
SELECT periodo, estrategia,
       count(*) FILTER (WHERE enviar = 1)                         AS aEstimular,
       sum(CASE WHEN enviar = 1
                THEN probabilidad * {acierto} - (1 - probabilidad) * {costo}
           END)                                                   AS gananciaEsperada
FROM scores GROUP BY periodo, estrategia
"""


def _nn(v):
    """None para los NaN y los NULL, que en JSON no existen."""
    if v is None:
        return None
    try:
        return None if v != v else v                        # NaN != NaN
    except TypeError:
        return v


def _base():
    """Abre la base para leer. Devuelve (con, tablas) o (None, set())."""
    import duckdb
    if not config.DB.exists():
        return None, set()
    con = duckdb.connect(str(config.DB), read_only=True)
    return con, {r[0] for r in con.sql("SHOW TABLES").fetchall()}


def _corridas() -> list:
    """Un renglon por mes procesado, con lo que decidio y lo que gano.

    Las columnas de verdad (aciertos, ganancia, AUC) vienen vacias hasta que el
    mes se cierra, dos meses despues. Eso no es un hueco: es el problema.
    """
    try:
        con, tablas = _base()
        if con is None or "corridas" not in tablas:
            if con:
                con.close()
            return []

        esp = (_SQL_ESPERADA.format(acierto=config.GANANCIA_ACIERTO,
                                    costo=config.COSTO_ESTIMULO)
               if "scores" in tablas else "SELECT NULL periodo, NULL estrategia, "
                                          "NULL aEstimular, NULL gananciaEsperada WHERE false")
        # Una base de antes del AUC no tiene la columna. El tablero tiene que
        # seguir abriendo: mostrar un guion es util, un error de binder no.
        if "ganancia" in tablas:
            cols = {r[0] for r in con.sql("DESCRIBE ganancia").fetchall()}
            gan = ("SELECT periodo, estrategia, aciertos, ganancia, techo, "
                   + ("auc" if "auc" in cols else "CAST(NULL AS DOUBLE) AS auc")
                   + ", baja2_total FROM ganancia")
        else:
            gan = ("SELECT NULL periodo, NULL estrategia, NULL aciertos, NULL ganancia, "
                   "NULL techo, NULL auc, NULL baja2_total WHERE false")

        filas = con.sql(f"""
            WITH e AS ({esp}), g AS ({gan})
            SELECT c.periodo, c.campeon, c.motivo, c.segundos, c.alertas,
                   e.aEstimular, e.gananciaEsperada,
                   g.aciertos, g.ganancia, g.techo, g.auc, g.baja2_total
            FROM corridas c
            LEFT JOIN e ON e.periodo = c.periodo AND e.estrategia = c.campeon
            LEFT JOIN g ON g.periodo = c.periodo AND g.estrategia = c.campeon
            ORDER BY c.periodo
        """).fetchall()
        con.close()
        return [{"mes": r[0], "campeon": r[1], "motivo": r[2],
                 "segundos": round(r[3], 1), "alertas": r[4],
                 "aEstimular": _nn(r[5]), "gananciaEsperada": _nn(r[6]),
                 "aciertos": _nn(r[7]), "ganancia": _nn(r[8]),
                 "pctTecho": (round(100 * r[8] / r[9]) if r[8] is not None and r[9] else None),
                 "auc": _nn(r[10]), "baja2": _nn(r[11])} for r in filas]
    except Exception as e:                                  # noqa: BLE001
        return [{"mes": 0, "campeon": "—", "motivo": f"no se pudo leer la base: {e}",
                 "segundos": 0, "alertas": 0}]


def _modelos() -> list:
    """Todas las estrategias de cada mes cerrado, para compararlas.

    El pipeline puntua con varias y manda una sola. Sin esta tabla no se puede
    ver si la que no mando lo habria hecho mejor, que es de lo que vive la regla
    campeon-retador.
    """
    try:
        con, tablas = _base()
        if con is None or "ganancia" not in tablas:
            if con:
                con.close()
            return []
        camp = ("SELECT periodo, campeon FROM corridas" if "corridas" in tablas
                else "SELECT NULL periodo, NULL campeon WHERE false")
        cols = {r[0] for r in con.sql("DESCRIBE ganancia").fetchall()}
        sel_auc = "g.auc" if "auc" in cols else "CAST(NULL AS DOUBLE)"
        filas = con.sql(f"""
            SELECT g.periodo, g.estrategia, g.enviados, g.aciertos, g.ganancia,
                   g.techo, {sel_auc}, g.baja2_total,
                   (c.campeon = g.estrategia) AS mando
            FROM ganancia g LEFT JOIN ({camp}) c ON c.periodo = g.periodo
            ORDER BY g.periodo, g.ganancia DESC
        """).fetchall()
        con.close()
        return [{"mes": r[0], "estrategia": r[1], "enviados": r[2], "aciertos": r[3],
                 "ganancia": _nn(r[4]),
                 "pctTecho": (round(100 * r[4] / r[5]) if r[4] is not None and r[5] else None),
                 "auc": _nn(r[6]), "baja2": r[7], "mando": bool(r[8])} for r in filas]
    except Exception:                                       # noqa: BLE001
        return []


def estado() -> dict:
    with _candado:
        corriendo = _mes_corriendo
        fin = dict(_fin) if _fin else None
    rep = config.DASHBOARDS / "reporte.html"
    return {
        "enEspera": _meses_en(config.INPUT),
        "procesados": _meses_en(config.BACKUP),
        "corridas": _corridas(),
        "modelos": _modelos(),
        "corriendo": corriendo,
        "ultima": fin,
        "hayReporte": rep.exists(),
        "reporteAl": time.strftime("%H:%M:%S", time.localtime(rep.stat().st_mtime)) if rep.exists() else None,
        "presupuesto": config.PRESUPUESTO_SEG,
    }


# ------------------------------------------------------------------ correr

def _motivo_del_corte(mes: str) -> str:
    """La ultima linea de ERROR del log de ese mes, o "" si no hay.

    Un codigo de salida no explica nada: 1 quiere decir "termino mal" y se
    acabo. El pipeline ya escribe el motivo exacto ("Falta 202105 en la
    historia: no se puede procesar 202106 sin el mes anterior"), asi que lo
    levantamos de ahi. Nadie deberia tener que abrir un log con la clase
    esperando para enterarse de algo que el programa ya sabia.
    """
    try:
        lineas = (config.LOGS / f"{mes}.log").read_text(
            encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    # El log se acumula entre corridas: si no cortamos en el ultimo "Inicio",
    # podriamos mostrar el error de un intento viejo ya corregido.
    desde = max((i for i, l in enumerate(lineas) if "=== Inicio" in l), default=0)
    for l in reversed(lineas[desde:]):
        if "| ERROR" in l and "Corrida cortada" not in l:
            return l.split("|", 2)[-1].strip()
    return ""


def _vigilar(p: subprocess.Popen, mes: str, t0: float) -> None:
    codigo = p.wait()
    with _candado:
        global _proceso, _mes_corriendo, _fin
        _proceso, _mes_corriendo = None, None
        _fin = {"mes": mes, "codigo": codigo, "segundos": round(time.time() - t0, 1),
                "motivo": "" if codigo == 0 else _motivo_del_corte(mes)}


def arrancar(mes: str) -> tuple:
    """Lanza run.py para ese mes. Devuelve (ok, mensaje)."""
    if not MES_VALIDO.match(mes):
        return False, f"'{mes}' no es un mes valido (formato yyyymm)."
    if not (config.INPUT / f"{mes}.csv").exists():
        return False, f"No esta input/{mes}.csv. Hay que subirlo o copiarlo primero."

    with _candado:
        global _proceso, _mes_corriendo, _fin
        if _mes_corriendo:
            return False, f"Ya se esta procesando {_mes_corriendo}. Un mes por vez."
        LOG_VIVO.parent.mkdir(parents=True, exist_ok=True)
        salida = open(LOG_VIVO, "wb", buffering=0)
        # sys.executable es el python del venv: no hace falta uv adentro.
        _proceso = subprocess.Popen([sys.executable, "run.py", mes], cwd=str(RAIZ),
                                    stdout=salida, stderr=subprocess.STDOUT)
        _mes_corriendo, _fin = mes, None
        threading.Thread(target=_vigilar, args=(_proceso, mes, time.time()),
                         daemon=True).start()
    return True, f"Arranco {mes}."


def log_desde(desde: int) -> dict:
    if not LOG_VIVO.exists():
        return {"texto": "", "fin": 0}
    datos = LOG_VIVO.read_bytes()
    return {"texto": datos[desde:].decode("utf-8", "replace"), "fin": len(datos)}


# ------------------------------------------------------------------ http

class Mano(BaseHTTPRequestHandler):
    server_version = "tablero-churn"

    def log_message(self, *a):                              # sin ruido en consola
        pass

    def _responder(self, codigo, cuerpo, tipo="application/json; charset=utf-8",
                   extra=None):
        if isinstance(cuerpo, (dict, list)):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False).encode()
        elif isinstance(cuerpo, str):
            cuerpo = cuerpo.encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)

    def _archivo(self, ruta: Path, descargar=False):
        if not ruta.exists():
            return self._responder(404, {"error": f"no existe {ruta.name}"})
        tipo = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
        extra = {"Content-Disposition": f'attachment; filename="{ruta.name}"'} if descargar else {}
        self._responder(200, ruta.read_bytes(), tipo + "; charset=utf-8", extra)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/":
            return self._responder(200, PAGINA, "text/html; charset=utf-8")
        if u.path == "/estado":
            return self._responder(200, estado())
        if u.path == "/log":
            return self._responder(200, log_desde(int(q.get("desde", ["0"])[0])))
        if u.path == "/reporte":
            return self._archivo(config.DASHBOARDS / "reporte.html")
        if u.path == "/salida":
            mes = q.get("mes", [""])[0]
            if not MES_VALIDO.match(mes):
                return self._responder(400, {"error": "mes invalido"})
            return self._archivo(config.OUTPUT / f"churn_{mes}.csv", descargar=True)
        return self._responder(404, {"error": "no hay nada en " + u.path})

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/subir":
            nombre = q.get("nombre", [""])[0]
            mes = nombre[:-4] if nombre.lower().endswith(".csv") else ""
            if not MES_VALIDO.match(mes):
                pista = ""
                if nombre.lower().startswith("churn_"):
                    pista = (" Ese es un archivo de SALIDA del pipeline, no de entrada: "
                             "el de entrada es el mes crudo, sin procesar.")
                elif not nombre.lower().endswith(".csv"):
                    pista = " Ese archivo ni siquiera termina en .csv."
                return self._responder(400, {"error":
                    f"El nombre tiene que ser el mes y nada mas, como 202007.csv. "
                    f"Este se llama '{nombre}'.{pista}"})
            destino = config.INPUT / f"{mes}.csv"
            if destino.exists():
                return self._responder(409, {"error": f"Ya hay un input/{mes}.csv sin procesar."})
            if (config.BACKUP / f"{mes}.csv").exists():
                return self._responder(409, {"error":
                    f"{mes} ya fue procesado. Cada archivo se procesa una sola "
                    f"vez; para rehacerlo: tools/reiniciar.py {mes} --si"})
            n = int(self.headers.get("Content-Length", 0))
            if n <= 0:
                return self._responder(400, {"error": "archivo vacio"})
            destino.parent.mkdir(parents=True, exist_ok=True)
            parcial = destino.with_suffix(".csv.parcial")
            # A ~80 MB por mes, se escribe de a pedazos y recien al final se
            # renombra: si la subida se corta, no queda medio csv en input/.
            leidos = 0
            with open(parcial, "wb") as f:
                while leidos < n:
                    cacho = self.rfile.read(min(1 << 20, n - leidos))
                    if not cacho:
                        break
                    f.write(cacho)
                    leidos += len(cacho)
            if leidos != n:
                parcial.unlink(missing_ok=True)
                return self._responder(400, {"error": f"subida incompleta ({leidos} de {n} bytes)"})
            parcial.rename(destino)
            # Un csv nuevo deja sin efecto el veredicto del intento anterior de
            # ese mismo mes: si no, la banda sigue mostrando "no se pudo
            # procesar" con el motivo viejo encima de un archivo recien subido.
            with _candado:
                global _fin
                if _fin and _fin.get("mes") == mes:
                    _fin = None
            return self._responder(200, {"ok": True, "mes": mes, "bytes": leidos})

        if u.path == "/correr":
            ok, msg = arrancar(q.get("mes", [""])[0])
            return self._responder(200 if ok else 409, {"ok": ok, "mensaje": msg})

        return self._responder(404, {"error": "no hay nada en " + u.path})


PAGINA = r"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pipeline de churn</title>
<style>
/* Paleta validada con scripts/validate_palette.js del skill dataviz:
   claro  (#257de0,#f47230) sobre #ffffff -- todo PASS, con WARN de contraste
          en el naranja (2.88:1). El relief son las etiquetas de valor sobre
          cada columna y la tabla de abajo, que estan las dos.
   oscuro (#338ced,#e76624) sobre #191919 -- todo PASS.
   Los slots van en orden fijo y atados al modelo, no al puesto: E1 siempre
   azul, E2 siempre naranja, aunque cambie quien gana. */
:root {
  color-scheme: light;
  --plano:#f9f9f9; --sup:#ffffff;
  --tinta:#191919; --tinta2:#666666;
  --linea:rgba(11,11,11,.10); --grilla:#e7e7e7; --eje:#c2c2c2;
  --s1:#257de0; --s2:#f47230;
  --bien:#0aac23; --aviso:#fbb315; --grave:#f18a59; --critico:#dc3c3d;
  --subeBien:#006c10;
  --sombra:0 1px 2px rgba(11,11,11,.04), 0 1px 1px rgba(11,11,11,.03);
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --plano:#0b0b0b; --sup:#191919;
    --tinta:#efefef; --tinta2:#9c9c9c;
    --linea:rgba(255,255,255,.10); --grilla:#303030; --eje:#474747;
    --s1:#338ced; --s2:#e76624;
    --subeBien:#53c556;
    --sombra:none;
  }
}
* { box-sizing:border-box }
body { font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;
       color:var(--tinta); background:var(--plano); margin:0; padding:32px 28px 60px }
.ancho { max-width:1080px; margin:0 auto }
h1 { font-size:22px; letter-spacing:-.01em; margin:0 0 4px }
.sub { color:var(--tinta2); margin:0 0 22px; font-size:13px }
code { font-size:.92em; background:rgba(128,128,128,.12); padding:1px 5px; border-radius:4px }

.caja { background:var(--sup); border:1px solid var(--linea); border-radius:12px;
        padding:20px; margin-bottom:16px; box-shadow:var(--sombra) }
.caja h2 { font-size:15px; margin:0 0 2px }

/* --- banda de estado: el color SIGNIFICA estado, por eso usa los tokens de
       status y nunca los de serie, y siempre viene con texto. --- */
.banda { display:flex; gap:12px; align-items:flex-start; border-radius:12px;
         padding:16px 18px; margin-bottom:20px; background:var(--sup);
         border:1px solid var(--linea); box-shadow:var(--sombra); font-size:15px }
.banda .punto { flex:0 0 10px; height:10px; border-radius:50%; margin-top:7px; background:var(--tinta2) }
.banda.lista .punto { background:var(--bien) }
.banda.corriendo .punto { background:var(--aviso) }
.banda.rota .punto { background:var(--critico) }
.banda.lista { border-color:color-mix(in srgb, var(--bien) 35%, var(--linea)) }
.banda.corriendo { border-color:color-mix(in srgb, var(--aviso) 45%, var(--linea)) }
.banda.rota { border-color:color-mix(in srgb, var(--critico) 35%, var(--linea)) }

/* --- fila de KPI: numeros sueltos, figuras proporcionales --- */
.kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(168px,1fr)); gap:14px; margin-bottom:16px }
.kpi { background:var(--sup); border:1px solid var(--linea); border-radius:12px;
       padding:16px 18px; box-shadow:var(--sombra) }
.kpi .et { font-size:12.5px; color:var(--tinta2); margin-bottom:6px }
.kpi .val { font-size:27px; font-weight:600; letter-spacing:-.02em; line-height:1.15 }
.kpi .pie { font-size:12px; color:var(--tinta2); margin-top:4px }

/* --- pasos --- */
.paso { display:flex; gap:14px; align-items:flex-start }
.num { flex:0 0 26px; height:26px; border-radius:50%; background:var(--tinta); color:var(--sup);
       font-size:13px; font-weight:600; display:flex; align-items:center; justify-content:center }
.paso.dormido { opacity:.4 }
.paso.dormido .num { background:var(--tinta2) }
.cuerpo { flex:1; min-width:0 }
.titulo { font-weight:600; margin-bottom:10px }

.zona { border:1.5px dashed var(--eje); border-radius:10px; padding:28px; text-align:center;
        color:var(--tinta2); cursor:pointer; transition:.15s }
.zona:hover, .zona.encima { border-color:var(--s1); background:color-mix(in srgb,var(--s1) 5%,transparent);
                            color:var(--tinta) }
button { font:inherit; padding:10px 20px; border-radius:8px; border:1px solid var(--linea);
         background:var(--sup); color:var(--tinta); cursor:pointer }
button.primario { background:var(--tinta); color:var(--sup); border-color:var(--tinta); font-weight:600 }
button:disabled { opacity:.4; cursor:not-allowed }

/* --- tablas --- */
.scroll { overflow-x:auto; margin:0 -2px; padding:0 2px }
table { border-collapse:collapse; width:100%; font-size:13px }
th,td { text-align:left; padding:9px 10px; border-bottom:1px solid var(--grilla); vertical-align:top }
th { color:var(--tinta2); font-weight:600; white-space:nowrap; font-size:12px;
     text-transform:uppercase; letter-spacing:.03em }
tbody tr:last-child td { border-bottom:none }
td.n, th.n { text-align:right; font-variant-numeric:tabular-nums }
.swatch { display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:7px; vertical-align:0 }
td.modelo, span.modelo { white-space:nowrap }
.mando { font-size:10.5px; background:var(--tinta); color:var(--sup); border-radius:4px;
         padding:1px 6px; margin-left:7px; vertical-align:1px; letter-spacing:.02em }
.falta { color:var(--eje); cursor:help; border-bottom:1px dotted var(--eje) }
.porque { font-size:12px; color:var(--tinta2); margin-top:3px; max-width:430px }

/* --- grafico --- */
.leyenda { display:flex; gap:18px; font-size:12.5px; color:var(--tinta2); margin:2px 0 14px }
svg.graf { width:100%; height:auto; display:block; overflow:visible }
svg.graf .gr { stroke:var(--grilla); stroke-width:1 }
svg.graf .ejex { stroke:var(--eje); stroke-width:1 }
svg.graf text { fill:var(--tinta2); font:11.5px system-ui,-apple-system,sans-serif }
svg.graf text.valor { fill:var(--tinta); font-size:11px; font-weight:600 }
svg.graf text.mes { fill:var(--tinta); font-size:12px; font-weight:600 }
svg.graf .golpe { fill:transparent; cursor:default }
svg.graf .golpe:hover { fill:rgba(128,128,128,.08) }
svg.graf path.col { transition:opacity .12s }

pre { background:#111; color:#e8e8e8; padding:15px; border-radius:10px; overflow:auto;
      max-height:380px; font-size:12.5px; line-height:1.45; white-space:pre-wrap; margin:0 }
.pildora { display:inline-block; padding:3px 10px; border-radius:20px; font-size:12px;
           background:rgba(128,128,128,.14); font-variant-numeric:tabular-nums }
/* Medidor de subida. La pista es el mismo azul del relleno, mas claro: asi el
   estado se lee de punta a punta de la barra y no solo donde llego. */
.medidor { display:none; margin-top:12px; padding:13px 15px; border-radius:10px;
           border:1px solid var(--linea); background:var(--sup) }
.medidor.va { display:block }
.mcab, .mpie { display:flex; justify-content:space-between; align-items:baseline; gap:14px }
.mcab { font-size:13px; font-weight:600; margin-bottom:9px }
.mcab span:first-child { overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.mpie { font-size:12px; color:var(--tinta2); margin-top:8px }
.mpct, .mpie { font-variant-numeric:tabular-nums }
.barra { height:8px; border-radius:99px; overflow:hidden;
         background:color-mix(in srgb, var(--s1) 18%, transparent) }
.barra i { display:block; height:100%; border-radius:99px; background:var(--s1);
           width:0; transition:width .25s }
.medidor.listo .barra i { background:var(--bien) }
.medidor.listo .mpct { color:var(--subeBien) }
.zona.bloqueada { opacity:.4; pointer-events:none }
.fila { display:flex; gap:10px; align-items:center; flex-wrap:wrap }
.nota { font-size:12.5px; color:var(--tinta2); margin-top:8px }
.ok{color:var(--subeBien)} .mal{color:var(--critico)} .aviso{color:var(--grave)}
a { color:var(--s1) }
</style></head><body><div class="ancho">

<h1>Pipeline de churn</h1>
<p class="sub">Entra el csv de un mes, sale la lista de clientes a estimular.
Hace lo mismo que <code>cp &lt;mes&gt;.csv input/ &amp;&amp; uv run run.py &lt;mes&gt;</code>:
si esto falla, se corre a mano y no se pierde nada.</p>

<div class="banda" id="banda"><span class="punto"></span><span id="bandaTxt">Cargando…</span></div>

<div class="kpis" id="kpis"></div>

<div class="caja">
  <div class="paso" id="paso1">
    <div class="num">1</div>
    <div class="cuerpo">
      <div class="titulo">Subir el archivo del mes</div>
      <div class="zona" id="zona">Arrastrá el <b>&lt;yyyymm&gt;.csv</b> acá, o hacé clic para elegirlo</div>
      <input type="file" id="archivo" accept=".csv" hidden>
      <div class="medidor" id="medidor" role="progressbar"
           aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">
        <div class="mcab"><span id="mnombre"></span><span class="mpct" id="mpct">0%</span></div>
        <div class="barra"><i id="progreso"></i></div>
        <div class="mpie"><span id="mbytes"></span><span id="mfalta"></span></div>
      </div>
      <div id="msgSubida" class="nota"></div>
      <div class="nota">Tiene que llamarse con el mes y nada más: <code>202007.csv</code>.
        Pesa unos 80 MB, así que la subida tarda.</div>
    </div>
  </div>
</div>

<div class="caja">
  <div class="paso" id="paso2">
    <div class="num">2</div>
    <div class="cuerpo">
      <div class="titulo">Procesarlo</div>
      <div class="fila">
        <button class="primario" id="correr" disabled>Procesar</button>
        <span id="estadoCorrida" class="nota" style="margin-top:0"></span>
      </div>
      <div class="nota">Tarda unos 3 minutos. El límite es
        <span id="presupuesto">15</span> minutos por mes. Se procesa un mes por vez.</div>
    </div>
  </div>
</div>

<div class="caja" id="cajaLog" style="display:none">
  <div class="fila" style="justify-content:space-between; margin-bottom:12px">
    <h2>Log de la corrida</h2><span id="reloj" class="pildora">0 s</span>
  </div>
  <pre id="log"></pre>
</div>

<div class="caja" id="cajaGraf" style="display:none">
  <h2>Ganancia real, mes a mes</h2>
  <div class="nota" style="margin-top:2px">Plata contada, no estimada: sólo los meses
    que ya se pudieron verificar. Se mide la estrategia que mandó y también la que no,
    porque de esa comparación vive la regla campeón–retador.</div>
  <div class="leyenda" id="leyenda"></div>
  <div id="graf"></div>
</div>

<div class="caja">
  <div class="fila" style="justify-content:space-between; margin-bottom:4px">
    <h2>Lo que el pipeline decidió cada mes</h2>
    <span style="font-size:13px"><a href="/reporte" target="_blank">Ver el reporte completo</a>
      <span class="nota" id="reporteAl" style="margin-top:0"></span></span>
  </div>
  <div class="nota" style="margin-bottom:12px">La ganancia esperada es la que el modelo
    cree que va a hacer, con sus propias probabilidades. No es plata contada.</div>
  <div class="scroll"><table><thead><tr>
    <th>mes</th><th>modelo que mandó</th>
    <th class="n">a estimular</th><th class="n">ganancia esperada</th>
    <th class="n">seg</th><th class="n">alertas</th><th>salida</th>
  </tr></thead><tbody id="tabla"></tbody></table></div>
</div>

<div class="caja">
  <h2>Lo que pasó de verdad</h2>
  <div class="nota" style="margin-bottom:12px">Un mes recién se puede corregir dos meses
    después, cuando se sabe quién se fue. Por eso los últimos dos no están acá todavía.</div>
  <div class="scroll"><table><thead><tr>
    <th>mes</th><th>modelo</th>
    <th class="n">BAJA+2 reales</th><th class="n">estimulados</th>
    <th class="n">aciertos</th><th class="n">ganancia real</th>
    <th class="n">AUC</th><th class="n">% del techo</th>
  </tr></thead><tbody id="tablaModelos"></tbody></table></div>
  <div class="nota"><b>AUC</b> mide sólo el orden: si pone adelante a los que se van.
    <b>% del techo</b> mide el corte: cuánto de lo que ese mismo orden permitía se
    llegó a cobrar. Un modelo puede ordenar bien y perder plata por cortar mal.</div>
</div>

</div>
<script>
const $ = s => document.querySelector(s);
let corriendo = null, desde = 0, t0 = null;
let ultimo = {};                     // ultimo /estado, para chequear antes de subir

// El navegador se come cualquier cosa entre < y > si entra por innerHTML. Los
// mensajes del server hablan de <yyyymm>.csv, asi que sin esto se leia
// "El archivo tiene que llamarse .csv", que no quiere decir nada.
const texto = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const plata = v => v == null ? null : '$ ' + (v / 1e6).toFixed(1).replace('.', ',') + ' M';
const miles = v => v == null ? null : v.toLocaleString('es-AR');
const oNo = (v, por) => v == null
  ? '<span class="falta" title="' + texto(por) + '">falta</span>' : v;

// El color sigue al modelo, nunca al puesto: si el mes que viene gana el otro,
// cada uno conserva su color. Por eso el indice sale del nombre ordenado.
let orden = [];
const color = e => 'var(--s' + (orden.indexOf(e) + 1) + ')';

function banda(e) {
  const fallo = e.ultima && e.ultima.codigo !== 0;
  const b = $('#banda'), t = $('#bandaTxt');
  if (e.corriendo) {
    b.className = 'banda corriendo';
    t.innerHTML = 'Procesando <b>' + texto(e.corriendo) + '</b>. Tarda unos 3 minutos; '
                + 'el log de abajo se actualiza solo.';
  } else if (fallo && (e.enEspera || []).includes(e.ultima.mes)) {
    // Fallo y el csv sigue en input/. Sin este caso la banda decia "listo para
    // procesar" y te invitaba a apretar de nuevo el mismo boton que acaba de
    // fallar, tapando el motivo justo en el lugar mas visible de la pantalla.
    b.className = 'banda rota';
    t.innerHTML = '<b>' + texto(e.ultima.mes) + ' no se pudo procesar.</b> '
                + (e.ultima.motivo ? texto(e.ultima.motivo) + ' ' : '')
                + 'El csv sigue en input/: se corrige el problema y se vuelve a '
                + 'apretar el botón del paso 2.';
  } else if (e.enEspera.length) {
    b.className = 'banda lista';
    t.innerHTML = '<b>' + texto(e.enEspera[0]) + '</b> está listo para procesar. '
                + 'Apretá el botón del paso 2.';
  } else if (e.ultima && e.ultima.codigo === 0) {
    b.className = 'banda lista';
    t.innerHTML = '<b>' + texto(e.ultima.mes) + '</b> terminó bien en '
                + e.ultima.segundos + ' s. Ya podés subir el mes siguiente.';
  } else if (fallo) {
    b.className = 'banda rota';
    t.innerHTML = '<b>' + texto(e.ultima.mes) + ' no se pudo procesar.</b> '
                + (e.ultima.motivo ? texto(e.ultima.motivo) + ' '
                                   : 'El log de abajo dice qué pasó. ')
                + 'Su csv ya no está en input/: hay que volver a subirlo.';
  } else {
    b.className = 'banda';
    t.textContent = 'No hay nada pendiente. Arrastrá el csv del mes en el paso 1.';
  }
  $('#paso1').className = 'paso' + (e.corriendo ? ' dormido' : '');
  $('#paso2').className = 'paso' + (e.enEspera.length || e.corriendo ? '' : ' dormido');
}

// Cuatro numeros sueltos valen mas que un grafico de cuatro barras.
function kpis(e) {
  const u = e.corridas[e.corridas.length - 1];
  const cerrados = (e.modelos || []).filter(m => m.auc != null);
  const ult = cerrados.length ? cerrados[cerrados.length - 1] : null;
  const mando = (e.modelos || []).filter(m => m.mando && m.auc != null).pop();
  const t = [
    ['Último mes procesado', u ? u.mes : '—', u ? u.campeon : 'todavía ninguno'],
    ['Clientes a estimular', u && u.aEstimular != null ? miles(u.aEstimular) : '—',
     u ? 'en ' + u.mes : ''],
    ['Ganancia esperada', u && u.gananciaEsperada != null ? plata(u.gananciaEsperada) : '—',
     'lo que el modelo cree'],
    ['AUC del último cerrado', mando ? mando.auc.toFixed(4) : '—',
     mando ? mando.estrategia + ' en ' + mando.mes : 'ningún mes cerrado'],
  ];
  $('#kpis').innerHTML = t.map(([et, val, pie]) =>
    `<div class="kpi"><div class="et">${et}</div><div class="val">${val}</div>
     <div class="pie">${texto(pie)}</div></div>`).join('');
}

// Columnas agrupadas: un grupo por mes, una columna por estrategia. Mismo eje
// para las dos porque son la misma unidad; nunca dos escalas en un grafico.
function grafico(modelos) {
  const cerr = modelos.filter(m => m.ganancia != null);
  if (!cerr.length) { $('#cajaGraf').style.display = 'none'; return; }
  $('#cajaGraf').style.display = '';

  const meses = [...new Set(cerr.map(m => m.mes))].sort();
  const W = 760, H = 250, mL = 52, mR = 12, mT = 24, mB = 38;
  const pw = W - mL - mR, ph = H - mT - mB;
  const max = Math.max(...cerr.map(m => m.ganancia)) / 1e6;
  const paso = max > 200 ? 50 : max > 80 ? 25 : 10;
  const tope = Math.max(paso, Math.ceil(max * 1.08 / paso) * paso);
  const y = v => mT + ph - (v / tope) * ph;
  const gw = pw / meses.length;
  const bw = Math.max(6, Math.min(24, (gw - 28) / orden.length - 2));

  let s = '';
  for (let v = 0; v <= tope; v += paso) {
    s += `<line class="gr" x1="${mL}" y1="${y(v)}" x2="${W - mR}" y2="${y(v)}"/>`
       + `<text x="${mL - 9}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  }
  s += `<text x="${mL - 9}" y="${mT - 10}" text-anchor="end">$ M</text>`;

  meses.forEach((mes, i) => {
    const cx = mL + gw * i + gw / 2;
    const fil = orden.map(e => cr(cerr, mes, e)).filter(Boolean);
    const ancho = fil.length * bw + (fil.length - 1) * 2;    // 2px de aire entre columnas
    let x = cx - ancho / 2;
    const dice = fil.map(f => f.estrategia + ': ' + plata(f.ganancia)
                          + (f.auc == null ? '' : ' · AUC ' + f.auc.toFixed(4))).join('\n');
    s += `<rect class="golpe" x="${mL + gw * i}" y="${mT}" width="${gw}" height="${ph}" rx="6">`
       + `<title>${texto(mes + '\n' + dice)}</title></rect>`;
    const mejor = Math.max(...fil.map(f => f.ganancia));
    fil.forEach(f => {
      const v = f.ganancia / 1e6, yy = y(v), h = mT + ph - yy, r = Math.min(4, bw / 2, h);
      s += `<path class="col" fill="${color(f.estrategia)}" d="M${x} ${yy + h} V${yy + r}`
         + ` a${r} ${r} 0 0 1 ${r} -${r} h${bw - 2 * r} a${r} ${r} 0 0 1 ${r} ${r}`
         + ` V${yy + h} Z"/>`;
      if (f.ganancia === mejor) {
        s += `<text class="valor" x="${cx}" y="${y(mejor / 1e6) - 8}" text-anchor="middle">`
           + `${v.toFixed(0)}</text>`;
      }
      x += bw + 2;
    });
    s += `<text class="mes" x="${cx}" y="${mT + ph + 22}" text-anchor="middle">${mes}</text>`;
  });
  s += `<line class="ejex" x1="${mL}" y1="${mT + ph}" x2="${W - mR}" y2="${mT + ph}"/>`;

  $('#graf').innerHTML = `<svg class="graf" viewBox="0 0 ${W} ${H}" role="img"
     aria-label="Ganancia real por mes y estrategia">${s}</svg>`;
  $('#leyenda').innerHTML = orden.map(e =>
    `<span><span class="swatch" style="background:${color(e)}"></span>${texto(e)}</span>`).join('');
}
const cr = (xs, mes, est) => xs.find(m => m.mes === mes && m.estrategia === est);

async function traerEstado() {
  const e = await (await fetch('/estado')).json();
  ultimo = e;
  orden = [...new Set((e.modelos || []).concat(e.corridas.map(c => ({estrategia: c.campeon})))
            .map(m => m.estrategia).filter(Boolean))].sort();
  $('#presupuesto').textContent = Math.round(e.presupuesto / 60);
  $('#correr').disabled = !e.enEspera.length || !!e.corriendo;
  $('#correr').textContent = e.enEspera.length ? 'Procesar ' + e.enEspera[0] : 'Procesar';
  $('#reporteAl').textContent = e.reporteAl ? '(actualizado ' + e.reporteAl + ')' : '';
  banda(e); kpis(e); grafico(e.modelos || []);

  $('#tabla').innerHTML = e.corridas.map(c => `<tr>
     <td><b>${c.mes}</b></td>
     <td><span class="modelo"><span class="swatch" style="background:${color(c.campeon)}"></span>${texto(c.campeon)}</span>
         <div class="porque">${texto(c.motivo)}</div></td>
     <td class="n">${oNo(miles(c.aEstimular), 'no quedan scores de ese mes en la base')}</td>
     <td class="n">${oNo(plata(c.gananciaEsperada), 'no quedan scores de ese mes en la base')}</td>
     <td class="n">${c.segundos}</td>
     <td class="n">${c.alertas ? '<span class="aviso">' + c.alertas + '</span>' : '0'}</td>
     <td><a href="/salida?mes=${c.mes}">csv</a></td></tr>`).join('')
     || '<tr><td colspan="7" class="nota">Todavía no se procesó ningún mes.</td></tr>';

  const sinCerrar = 'todavía no se puede saber: hace falta que entren dos meses más';
  $('#tablaModelos').innerHTML = (e.modelos || []).map(m => `<tr>
     <td><b>${m.mes}</b></td>
     <td class="modelo"><span class="swatch" style="background:${color(m.estrategia)}"></span>${texto(m.estrategia)}${m.mando ? '<span class="mando">mandó</span>' : ''}</td>
     <td class="n">${miles(m.baja2)}</td>
     <td class="n">${miles(m.enviados)}</td>
     <td class="n">${miles(m.aciertos)}</td>
     <td class="n">${oNo(plata(m.ganancia), sinCerrar)}</td>
     <td class="n">${oNo(m.auc == null ? null : m.auc.toFixed(4),
                         'se cerró antes de que el pipeline calculara AUC: tools/backfill_auc.py --si')}</td>
     <td class="n">${oNo(m.pctTecho == null ? null : m.pctTecho + '%', sinCerrar)}</td>
     </tr>`).join('')
     || '<tr><td colspan="8" class="nota">Ningún mes se cerró todavía. '
      + 'Hacen falta tres meses seguidos para poder verificar el primero.</td></tr>';

  if (e.corriendo) {
    if (!corriendo) { corriendo = e.corriendo; t0 = Date.now(); desde = 0;
                      $('#log').textContent = ''; $('#cajaLog').style.display = 'block'; }
    $('#estadoCorrida').innerHTML = 'Procesando <b>' + texto(e.corriendo) + '</b>…';
  } else if (corriendo) {
    corriendo = null;
    await traerLog();
    const u = e.ultima;
    if (u) $('#estadoCorrida').innerHTML = u.codigo === 0
      ? `<span class="ok">${u.mes} terminó bien en ${u.segundos} s.</span>`
      : `<span class="mal">${texto(u.motivo || 'no se pudo procesar; mirá el log de abajo')}</span>`;
  }
}

async function traerLog() {
  const r = await (await fetch('/log?desde=' + desde)).json();
  if (r.texto) { $('#log').textContent += r.texto; desde = r.fin;
                 $('#log').scrollTop = $('#log').scrollHeight; }
  if (t0 && corriendo) $('#reloj').textContent = Math.round((Date.now() - t0) / 1000) + ' s';
}

$('#zona').onclick = () => $('#archivo').click();
$('#zona').ondragover = ev => { ev.preventDefault(); $('#zona').classList.add('encima'); };
$('#zona').ondragleave = () => $('#zona').classList.remove('encima');
$('#zona').ondrop = ev => { ev.preventDefault(); $('#zona').classList.remove('encima');
                            if (ev.dataTransfer.files[0]) subir(ev.dataTransfer.files[0]); };
$('#archivo').onchange = ev => { if (ev.target.files[0]) subir(ev.target.files[0]); };

const MES_CSV = /^\d{4}(0[1-9]|1[0-2])\.csv$/i;
const mb  = b => (b / 1048576).toFixed(1).replace('.', ',') + ' MB';
const seg = s => s >= 90 ? Math.round(s / 60) + ' min' : Math.max(1, Math.round(s)) + ' s';

// Todo lo que se puede saber sin subir nada, se sabe ANTES de subir. El archivo
// del mes pesa unos 80 MB y por el tunel eso es cerca de un minuto: hacer
// esperar ese minuto para despues avisar que el nombre estaba mal es una
// perdida de tiempo que el navegador puede evitar solo. El servidor igual
// vuelve a chequear todo, porque un control que vive en el navegador no es un
// control.
function porQueNo(f) {
  const n = f.name;
  if (!/\.csv$/i.test(n)) return 'No se puede subir «' + n + '»: no es un .csv.';
  if (!MES_CSV.test(n)) {
    return 'No se puede subir «' + n + '»: el nombre tiene que ser el mes y nada '
         + 'más, como 202007.csv.' + (/^churn_/i.test(n)
         ? ' Ese es un archivo de salida del pipeline; el de entrada es el mes crudo.' : '');
  }
  const mes = n.slice(0, 6);
  if (ultimo.corriendo)
    return 'No se puede subir nada ahora: ' + ultimo.corriendo + ' se está procesando.';
  if ((ultimo.procesados || []).includes(mes))
    return 'No se puede subir «' + n + '»: ' + mes + ' ya fue procesado. '
         + 'Cada mes se procesa una sola vez.';
  if ((ultimo.enEspera || []).includes(mes))
    return 'No se puede subir «' + n + '»: ' + mes + ' ya está subido, esperando el paso 2.';
  return '';
}

let subiendo = false;

function subir(f) {
  if (subiendo) return;
  $('#archivo').value = '';            // para poder reintentar el mismo archivo
  const no = porQueNo(f);
  if (no) { $('#medidor').className = 'medidor';
            $('#msgSubida').innerHTML = '<span class="mal">' + texto(no) + '</span>';
            return; }

  subiendo = true;
  const med = $('#medidor'), t0 = Date.now();
  $('#msgSubida').textContent = '';
  $('#zona').classList.add('bloqueada');
  med.className = 'medidor va';
  $('#mnombre').textContent = f.name;
  $('#mpct').textContent = '0%';
  $('#progreso').style.width = '0';
  $('#mbytes').textContent = '0 MB de ' + mb(f.size);
  $('#mfalta').textContent = 'empezando…';

  const listo = () => { subiendo = false; $('#zona').classList.remove('bloqueada'); };

  const x = new XMLHttpRequest();
  x.open('POST', '/subir?nombre=' + encodeURIComponent(f.name));
  x.upload.onprogress = ev => {
    if (!ev.lengthComputable) return;
    const pct = ev.loaded / ev.total * 100;
    $('#progreso').style.width = pct + '%';
    $('#mpct').textContent = pct.toFixed(0) + '%';
    med.setAttribute('aria-valuenow', pct.toFixed(0));
    $('#mbytes').textContent = mb(ev.loaded) + ' de ' + mb(ev.total);
    const t = (Date.now() - t0) / 1000, v = ev.loaded / t;
    $('#mfalta').textContent = (t < 1.5 || !v) ? 'calculando…'
      : mb(v) + '/s · falta ' + seg((ev.total - ev.loaded) / v);
  };
  x.onload = () => {
    listo();
    let r = {}; try { r = JSON.parse(x.responseText); } catch (e) {}
    if (x.status === 200) {
      med.className = 'medidor va listo';
      $('#progreso').style.width = '100%'; $('#mpct').textContent = '100%';
      med.setAttribute('aria-valuenow', '100');
      $('#mbytes').textContent = mb(f.size) + ' subidos';
      $('#mfalta').textContent = 'en ' + seg((Date.now() - t0) / 1000);
      $('#msgSubida').innerHTML = '<span class="ok">Quedó en input/' + texto(r.mes)
                                + '.csv. Pasá al paso 2.</span>';
    } else {
      med.className = 'medidor';
      $('#msgSubida').innerHTML = '<span class="mal">No se pudo subir: '
                                + texto(r.error || 'el servidor lo rechazó') + '</span>';
    }
    traerEstado();
  };
  x.onerror = () => { listo(); med.className = 'medidor';
                      $('#msgSubida').innerHTML = '<span class="mal">Se cortó la subida. '
                                                + 'No quedó nada a medio subir.</span>'; };
  x.send(f);
}

$('#correr').onclick = async () => {
  $('#correr').disabled = true;
  const mes = $('#correr').textContent.replace('Procesar ', '').trim();
  const r = await (await fetch('/correr?mes=' + mes, {method: 'POST'})).json();
  if (!r.ok) $('#estadoCorrida').innerHTML = '<span class="mal">' + texto(r.mensaje) + '</span>';
  traerEstado();
};

traerEstado();
setInterval(traerEstado, 2000);
setInterval(() => { if (corriendo) traerLog(); }, 1000);
</script>
</body></html>
"""


def main() -> int:
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PUERTO), Mano)
    except OSError as e:
        # Lo mas probable es que ya haya un tablero levantado. Un traceback de
        # socketserver no se lo merece nadie a las nueve de la noche del jueves.
        print(f"No se pudo abrir el puerto {PUERTO}: {e}")
        print("Casi seguro ya hay un tablero corriendo. Para verlo:")
        print(f"    curl -s localhost:{PUERTO}/estado | head -c 200")
        print("Para bajarlo:")
        print("    pkill -f tools/tablero.py")
        print("Y si lo que hace falta es correr un mes, el tablero no es necesario:")
        print("    uv run run.py <mes>")
        return 1
    print(f"Tablero en http://127.0.0.1:{PUERTO}  (solo local; para verlo desde tu maquina,")
    print(f"abri un tunel:  gcloud compute ssh desktop-jr --zone northamerica-northeast2-b "
          f"-- -L {PUERTO}:localhost:{PUERTO})")
    print("Ctrl-C para cortarlo.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nchau")
    return 0


if __name__ == "__main__":
    sys.exit(main())
