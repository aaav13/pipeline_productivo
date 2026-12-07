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

def _vigilar(p: subprocess.Popen, mes: str, t0: float) -> None:
    codigo = p.wait()
    with _candado:
        global _proceso, _mes_corriendo, _fin
        _proceso, _mes_corriendo = None, None
        _fin = {"mes": mes, "codigo": codigo, "segundos": round(time.time() - t0, 1)}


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
                             "el de entrada es el mes crudo que entrega la catedra.")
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
                    f"{mes} ya fue procesado. La consigna dice que cada archivo se "
                    f"procesa una sola vez; para rehacerlo: tools/reiniciar.py {mes} --si"})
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
 :root { --tinta:#1a1a1a; --gris:#666; --linea:#e0e0e0; --ok:#1a7f37; --mal:#b3261e;
         --aviso:#9a6700; --suave:#f7f7f8; }
 * { box-sizing:border-box }
 body { font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;
        color:var(--tinta); margin:0; padding:28px; max-width:1060px }
 h1 { font-size:21px; margin:0 0 4px }
 .sub { color:var(--gris); margin:0 0 20px; font-size:13px }
 .caja { border:1px solid var(--linea); border-radius:10px; padding:18px; margin-bottom:16px }
 .paso { display:flex; gap:14px; align-items:flex-start }
 .num { flex:0 0 26px; height:26px; border-radius:50%; background:var(--tinta); color:#fff;
        font-size:13px; font-weight:600; display:flex; align-items:center; justify-content:center }
 .paso.dormido { opacity:.45 }
 .paso.dormido .num { background:#bbb }
 .cuerpo { flex:1; min-width:0 }
 .titulo { font-weight:600; margin-bottom:8px }
 .banda { border-radius:10px; padding:16px 18px; margin-bottom:18px; font-size:16px;
          background:var(--suave); border:1px solid var(--linea) }
 .banda b { font-size:17px }
 .banda.activa { background:#f0f7ff; border-color:#b6d4fe }
 .banda.corriendo { background:#fff8e6; border-color:#ffe08a }
 .banda.lista { background:#eefaf0; border-color:#aadfb8 }
 .zona { border:2px dashed #c5c5c5; border-radius:10px; padding:26px; text-align:center;
         color:var(--gris); cursor:pointer; transition:.15s }
 .zona:hover, .zona.encima { border-color:#7a7a7a; background:#fafafa; color:var(--tinta) }
 button { font:inherit; padding:10px 20px; border-radius:7px; border:1px solid var(--linea);
          background:#fff; cursor:pointer }
 button.primario { background:var(--tinta); color:#fff; border-color:var(--tinta); font-weight:600 }
 button:disabled { opacity:.4; cursor:not-allowed }
 table { border-collapse:collapse; width:100%; font-size:13px }
 th,td { text-align:left; padding:7px 10px; border-bottom:1px solid var(--linea); vertical-align:top }
 th { color:var(--gris); font-weight:600; white-space:nowrap }
 td.num2, th.num2 { text-align:right; font-variant-numeric:tabular-nums }
 tr.campeona td { background:#fbfbfc }
 pre { background:#1a1a1a; color:#e8e8e8; padding:14px; border-radius:8px; overflow:auto;
       max-height:380px; font-size:12.5px; line-height:1.45; white-space:pre-wrap; margin:0 }
 .pildora { display:inline-block; padding:2px 9px; border-radius:20px; font-size:12px; background:#f0f0f0 }
 .ok{color:var(--ok)} .mal{color:var(--mal)} .aviso{color:var(--aviso)}
 .falta { color:#aaa; cursor:help; border-bottom:1px dotted #ccc }
 .barra { height:5px; background:#eee; border-radius:3px; overflow:hidden; margin-top:12px; display:none }
 .barra i { display:block; height:100%; background:var(--tinta); width:0; transition:width .2s }
 .fila { display:flex; gap:10px; align-items:center; flex-wrap:wrap }
 a { color:#0a58ca }
 .nota { font-size:12.5px; color:var(--gris); margin-top:8px }
 .porque { font-size:12px; color:var(--gris); margin-top:2px; max-width:420px }
 .mando { font-size:11px; background:var(--tinta); color:#fff; border-radius:4px;
          padding:1px 6px; margin-left:6px; vertical-align:1px }
</style></head><body>

<h1>Pipeline de churn</h1>
<p class="sub">Entra el csv de un mes, sale la lista de clientes a estimular.
Hace lo mismo que <code>cp &lt;mes&gt;.csv input/ &amp;&amp; uv run run.py &lt;mes&gt;</code>:
si esto falla, se corre a mano y no se pierde nada.</p>

<div class="banda" id="banda">Cargando…</div>

<div class="caja">
  <div class="paso" id="paso1">
    <div class="num">1</div>
    <div class="cuerpo">
      <div class="titulo">Subir el archivo del mes</div>
      <div class="zona" id="zona">Arrastrá el <b>&lt;yyyymm&gt;.csv</b> acá, o hacé clic para elegirlo</div>
      <input type="file" id="archivo" accept=".csv" hidden>
      <div class="barra" id="barra"><i id="progreso"></i></div>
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
      <div class="nota">Tarda unos 3 minutos. El límite de la cátedra es
        <span id="presupuesto">15</span> minutos por mes. Se procesa un mes por vez.</div>
    </div>
  </div>
</div>

<div class="caja" id="cajaLog" style="display:none">
  <div class="fila" style="justify-content:space-between; margin-bottom:10px">
    <b>Log de la corrida</b><span id="reloj" class="pildora">0 s</span>
  </div>
  <pre id="log"></pre>
</div>

<div class="caja">
  <div class="fila" style="justify-content:space-between; margin-bottom:4px">
    <b>Lo que el pipeline decidió cada mes</b>
    <span><a href="/reporte" target="_blank">Ver el reporte completo</a>
      <span class="nota" id="reporteAl" style="margin-top:0"></span></span>
  </div>
  <div class="nota" style="margin-bottom:10px">La ganancia esperada es la que el modelo
    cree que va a hacer, con sus propias probabilidades. No es plata contada.</div>
  <table><thead><tr>
    <th>mes</th><th>modelo que mandó</th>
    <th class="num2">a estimular</th><th class="num2">ganancia esperada</th>
    <th class="num2">seg</th><th class="num2">alertas</th><th>salida</th>
  </tr></thead><tbody id="tabla"></tbody></table>
</div>

<div class="caja">
  <b>Lo que pasó de verdad</b>
  <div class="nota" style="margin-bottom:10px">Un mes recién se puede corregir dos meses
    después, cuando se sabe quién se fue. Por eso los últimos dos no están acá todavía.
    Se evalúan <b>todos</b> los modelos, no sólo el que mandó: así se sabe si el otro
    hubiera ganado más.</div>
  <table><thead><tr>
    <th>mes</th><th>modelo</th>
    <th class="num2">BAJA+2 reales</th><th class="num2">estimulados</th>
    <th class="num2">aciertos</th><th class="num2">ganancia real</th>
    <th class="num2">AUC</th><th class="num2">% del techo</th>
  </tr></thead><tbody id="tablaModelos"></tbody></table>
  <div class="nota"><b>AUC</b> mide sólo el orden: si pone adelante a los que se van.
    <b>% del techo</b> mide el corte: cuánto de lo que ese mismo orden permitía se
    llegó a cobrar. Un modelo puede ordenar bien y perder plata por cortar mal.</div>
</div>

<script>
const $ = s => document.querySelector(s);
let corriendo = null, desde = 0, t0 = null;

const plata = v => v == null ? null
  : '$ ' + (v / 1e6).toFixed(1).replace('.', ',') + ' M';
const miles = v => v == null ? null : v.toLocaleString('es-AR');
const falta = por => '<span class="falta" title="' + por + '">falta</span>';
// El navegador se come cualquier cosa entre < y > si entra por innerHTML. Los
// mensajes del server hablan de <yyyymm>.csv, asi que sin esto el usuario leia
// "El archivo tiene que llamarse .csv", que no quiere decir nada.
const texto = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const oNo = (v, por) => v == null ? falta(por) : v;

function banda(e) {
  const b = $('#banda');
  if (e.corriendo) {
    b.className = 'banda corriendo';
    b.innerHTML = 'Procesando <b>' + e.corriendo + '</b>. Tarda unos 3 minutos; '
                + 'el log de abajo se actualiza solo.';
  } else if (e.enEspera.length) {
    b.className = 'banda lista';
    b.innerHTML = '<b>' + e.enEspera[0] + '</b> está listo para procesar. '
                + 'Apretá el botón del paso 2.';
  } else if (e.ultima && e.ultima.codigo === 0) {
    b.className = 'banda activa';
    b.innerHTML = '<b>' + e.ultima.mes + '</b> terminó bien en ' + e.ultima.segundos + ' s. '
                + 'Ya podés subir el mes siguiente.';
  } else if (e.ultima) {
    b.className = 'banda';
    b.innerHTML = '<b class="mal">' + e.ultima.mes + ' cortó con código '
                + e.ultima.codigo + '.</b> El csv sigue en input/ y el log dice qué pasó.';
  } else {
    b.className = 'banda';
    b.innerHTML = 'No hay nada pendiente. Arrastrá el csv del mes en el paso 1.';
  }
  $('#paso1').className = 'paso' + (e.corriendo ? ' dormido' : '');
  $('#paso2').className = 'paso' + (e.enEspera.length || e.corriendo ? '' : ' dormido');
}

async function traerEstado() {
  const e = await (await fetch('/estado')).json();
  $('#presupuesto').textContent = Math.round(e.presupuesto / 60);
  $('#correr').disabled = !e.enEspera.length || !!e.corriendo;
  $('#correr').textContent = e.enEspera.length ? 'Procesar ' + e.enEspera[0] : 'Procesar';
  $('#reporteAl').textContent = e.reporteAl ? '(actualizado ' + e.reporteAl + ')' : '';
  banda(e);

  $('#tabla').innerHTML = e.corridas.map(c => `<tr>
     <td><b>${c.mes}</b></td>
     <td>${texto(c.campeon)}<div class="porque">${texto(c.motivo)}</div></td>
     <td class="num2">${oNo(miles(c.aEstimular), 'no quedan scores de ese mes en la base')}</td>
     <td class="num2">${oNo(plata(c.gananciaEsperada), 'no quedan scores de ese mes en la base')}</td>
     <td class="num2">${c.segundos}</td>
     <td class="num2">${c.alertas ? '<span class="aviso">' + c.alertas + '</span>' : '0'}</td>
     <td><a href="/salida?mes=${c.mes}">csv</a></td></tr>`).join('')
     || '<tr><td colspan="7" class="nota">Todavía no se procesó ningún mes.</td></tr>';

  const sinCerrar = 'todavía no se puede saber: hace falta que entren dos meses más';
  $('#tablaModelos').innerHTML = (e.modelos || []).map(m => `<tr class="${m.mando ? 'campeona' : ''}">
     <td><b>${m.mes}</b></td>
     <td>${m.estrategia}${m.mando ? '<span class="mando">mandó</span>' : ''}</td>
     <td class="num2">${miles(m.baja2)}</td>
     <td class="num2">${miles(m.enviados)}</td>
     <td class="num2">${miles(m.aciertos)}</td>
     <td class="num2">${oNo(plata(m.ganancia), sinCerrar)}</td>
     <td class="num2">${oNo(m.auc == null ? null : m.auc.toFixed(4),
                            'se cerró antes de que el pipeline calculara AUC: tools/backfill_auc.py --si')}</td>
     <td class="num2">${oNo(m.pctTecho == null ? null : m.pctTecho + '%', sinCerrar)}</td>
     </tr>`).join('')
     || '<tr><td colspan="8" class="nota">Ningún mes se cerró todavía. '
      + 'Hacen falta tres meses seguidos para poder verificar el primero.</td></tr>';

  if (e.corriendo) {
    if (!corriendo) { corriendo = e.corriendo; t0 = Date.now(); desde = 0;
                      $('#log').textContent = ''; $('#cajaLog').style.display = 'block'; }
    $('#estadoCorrida').innerHTML = 'Procesando <b>' + e.corriendo + '</b>…';
  } else if (corriendo) {
    corriendo = null;
    await traerLog();
    const u = e.ultima;
    if (u) $('#estadoCorrida').innerHTML = u.codigo === 0
      ? `<span class="ok">${u.mes} terminó bien en ${u.segundos} s.</span>`
      : `<span class="mal">${u.mes} cortó con código ${u.codigo}.</span>`;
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

function subir(f) {
  $('#msgSubida').textContent = '';
  $('#barra').style.display = 'block';
  const x = new XMLHttpRequest();
  x.open('POST', '/subir?nombre=' + encodeURIComponent(f.name));
  x.upload.onprogress = ev => {
    if (ev.lengthComputable) {
      const pct = ev.loaded / ev.total * 100;
      $('#progreso').style.width = pct + '%';
      $('#msgSubida').textContent = 'Subiendo ' + f.name + '… ' + Math.round(pct) + '% de '
        + (f.size / 1048576).toFixed(0) + ' MB';
    }
  };
  x.onload = () => {
    $('#barra').style.display = 'none'; $('#progreso').style.width = '0';
    let r = {}; try { r = JSON.parse(x.responseText); } catch (e) {}
    $('#msgSubida').innerHTML = x.status === 200
      ? '<span class="ok">Quedó en input/' + r.mes + '.csv. Pasá al paso 2.</span>'
      : '<span class="mal">' + texto(r.error || 'no se pudo subir') + '</span>';
    traerEstado();
  };
  x.onerror = () => { $('#barra').style.display = 'none';
                      $('#msgSubida').innerHTML = '<span class="mal">se cortó la subida</span>'; };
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
