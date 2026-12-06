"""Paso 07 · Reporte de seguimiento.

Regenera dashboards/reporte.html desde DuckDB. Es ACUMULATIVO: cada corrida
agrega su mes y el reporte muestra la serie completa, que es lo que pide la
consigna ("como evoluciona el modelo en produccion").

Dos vistas:
  negocio          cuantos se estimulan, cuanta plata se espera, semaforo
  data scientist   las dos estrategias comparadas, tiempos, alertas, drift

Sin librerias de graficos: HTML y SVG a mano. La consigna dice que lo estetico
no puntua, y una dependencia menos es una cosa menos que se cuelgue en vivo.

OJO con la ganancia: el mes que se acaba de procesar NO tiene ganancia real,
porque la clase se conoce recien dos meses despues. Lo que se muestra el dia 1
es ganancia ESPERADA. La realizada la completa paso06 cuando llega M+2.

Owner: (completar)
"""
import html
import logging

import duckdb
import pandas as pd

from . import config

log = logging.getLogger("pipeline")


def _plata(v) -> str:
    if v is None or pd.isna(v):
        return "—"
    return "$ %s" % format(int(round(v)), ",d").replace(",", ".")


def _barras(filas, titulo, alto=150) -> str:
    """Un grafico de barras en SVG, sin dependencias."""
    if not filas:
        return ""
    tope = max(abs(v) for _, v in filas) or 1
    ancho_b, sep = 46, 16
    ancho = max(360, len(filas) * (ancho_b + sep) + sep)
    barras = []
    for i, (etiqueta, v) in enumerate(filas):
        h = int(alto * abs(v) / tope)
        x = sep + i * (ancho_b + sep)
        color = "#2f6f4f" if v >= 0 else "#a33"
        barras.append(
            f'<rect x="{x}" y="{alto - h + 20}" width="{ancho_b}" height="{h}" fill="{color}"/>'
            f'<text x="{x + ancho_b/2}" y="{alto + 34}" font-size="10" text-anchor="middle">{etiqueta}</text>'
            f'<text x="{x + ancho_b/2}" y="{alto - h + 14}" font-size="9" text-anchor="middle">{v:,.0f}</text>')
    return (f'<h3>{html.escape(titulo)}</h3>'
            f'<svg width="{ancho}" height="{alto + 44}" role="img">{"".join(barras)}</svg>')


def _tabla(df: pd.DataFrame) -> str:
    if df.empty:
        return "<p>Sin datos todavía.</p>"
    th = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    tr = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in fila) + "</tr>"
                 for fila in df.itertuples(index=False))
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"


def _leer(con, consulta, defecto=None):
    try:
        return con.sql(consulta).df()
    except Exception:
        return defecto if defecto is not None else pd.DataFrame()


def run(ctx: config.Contexto) -> None:
    config.DB.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(config.DB))

    # Cada corrida deja su huella, para que el reporte sea acumulativo.
    con.sql("CREATE TABLE IF NOT EXISTS corridas ("
            "periodo INTEGER, campeon VARCHAR, motivo VARCHAR, clientes INTEGER, "
            "variables INTEGER, segundos DOUBLE, alertas INTEGER)")
    con.sql(f"DELETE FROM corridas WHERE periodo = {ctx.periodo}")
    con.sql("INSERT INTO corridas VALUES (?, ?, ?, ?, ?, ?, ?)", params=[
        ctx.periodo, ctx.campeon or "—", ctx.resumen.get("motivo_campeon", ""),
        int(ctx.resumen.get("clientes_del_mes", 0)), int(ctx.resumen.get("variables", 0)),
        float(sum(ctx.tiempos.values())), len(ctx.alertas)])

    por_mes = _leer(con, """
        SELECT periodo, estrategia,
               sum(enviar) AS envios,
               round(avg(probabilidad), 5) AS prob_media,
               round(sum(CASE WHEN enviar = 1
                    THEN probabilidad * 1072500 - (1 - probabilidad) * 27500 END)) AS ganancia_esperada,
               max(campeon) AS campeon
        FROM scores GROUP BY periodo, estrategia ORDER BY periodo, estrategia""")

    real = _leer(con, """
        SELECT periodo, estrategia, enviados, aciertos, baja2_total,
               ganancia, techo, round(100.0 * ganancia / nullif(techo, 0)) AS pct_techo
        FROM ganancia ORDER BY periodo, ganancia DESC""")
    calidad = _leer(con, """
        SELECT periodo, paso, count(*) AS chequeos,
               round(median(valor), 4) AS valor_mediano
        FROM calidad GROUP BY periodo, paso ORDER BY periodo, paso""")
    corridas = _leer(con, "SELECT * FROM corridas ORDER BY periodo")
    con.close()

    camp = por_mes[por_mes.campeon == True] if not por_mes.empty else por_mes
    graf_envios = _barras([(str(r.periodo), r.envios) for r in camp.itertuples()],
                          "Clientes estimulados por mes (campeón)")
    graf_plata = _barras([(str(r.periodo), r.ganancia_esperada / 1e6) for r in camp.itertuples()],
                         "Ganancia esperada por mes, en millones (campeón)")

    etiquetas = [("%d %s" % (r.periodo, r.estrategia.split("_")[0]), r.ganancia / 1e6)
                 for r in real.itertuples()] if not real.empty else []
    graf_real = _barras(etiquetas, "Ganancia realizada por mes y estrategia, en millones")

    # Semaforo: lo que mas nos importa vigilar salio de lo medido. Si el modelo
    # empieza a mandar muchisimos mas clientes, sus probabilidades se pudrieron.
    envios_mes = int(ctx.resumen.get(f"envios_{ctx.campeon}", 0))
    clientes = int(ctx.resumen.get("clientes_del_mes", 1)) or 1
    tasa = envios_mes / clientes
    if ctx.alertas or tasa > 0.12:
        luz, texto = "#a33", "REVISAR"
    elif tasa > 0.08:
        luz, texto = "#c90", "ATENCIÓN"
    else:
        luz, texto = "#2f6f4f", "OK"

    alertas = "".join(f"<li>{html.escape(a)}</li>" for a in ctx.alertas) or "<li>Ninguna.</li>"
    tiempos = _tabla(pd.DataFrame({"paso": list(ctx.tiempos), 
                                   "segundos": [round(v, 1) for v in ctx.tiempos.values()]}))

    doc = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<title>Pipeline de churn · reporte de seguimiento</title>
<style>
 body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 70rem; color:#222; }}
 h1 {{ border-bottom: 2px solid #222; padding-bottom:.3rem; }}
 h2 {{ margin-top: 2.5rem; border-bottom:1px solid #ccc; }}
 table {{ border-collapse: collapse; margin:1rem 0; font-size:.9rem; }}
 th, td {{ border:1px solid #ccc; padding:.3rem .6rem; text-align:right; }}
 th {{ background:#f0f0f0; }} td:first-child, th:first-child {{ text-align:left; }}
 .semaforo {{ display:inline-block; padding:.4rem 1.2rem; color:#fff; font-weight:bold;
              border-radius:4px; background:{luz}; }}
 .tarjetas {{ display:flex; gap:1.5rem; flex-wrap:wrap; margin:1rem 0; }}
 .t {{ border:1px solid #ccc; padding:.8rem 1.2rem; border-radius:4px; min-width:11rem; }}
 .t b {{ display:block; font-size:1.5rem; }}
 .nota {{ background:#f7f7f0; border-left:4px solid #c90; padding:.7rem 1rem; font-size:.9rem; }}
</style></head><body>

<h1>Pipeline de churn · reporte de seguimiento</h1>
<p>Último mes procesado: <b>{ctx.periodo}</b> · Estado: <span class="semaforo">{texto}</span></p>

<h2>Vista negocio</h2>
<div class="tarjetas">
  <div class="t">Clientes a estimular<b>{envios_mes:,}</b>de {clientes:,}</div>
  <div class="t">Ganancia esperada<b>{_plata(ctx.resumen.get(f'ganancia_esperada_{ctx.campeon}'))}</b>del mes {ctx.periodo}</div>
  <div class="t">Estrategia que manda<b>{html.escape(str(ctx.campeon))}</b>{html.escape(ctx.resumen.get('motivo_campeon',''))}</div>
</div>

<p class="nota"><b>Por qué dice «esperada» y no «ganancia».</b> La clase de un mes se
conoce recién dos meses después: para saber quién se fue en {ctx.periodo} hay que esperar
a {config.menos(ctx.periodo, -2)}. Lo de arriba es la ganancia que el modelo espera.
La realizada aparece más abajo, con dos meses de atraso.</p>

{graf_envios}
{graf_plata}

<h2>Ganancia realizada (con dos meses de atraso)</h2>
<p style="font-size:.9rem;color:#555">Se calcula para <b>las dos</b> estrategias, no solo
para la que mandó: es la única forma de saber si el retador lo habría hecho mejor, y es
de lo que se alimenta el cambio de campeón. <code>techo</code> es lo que se habría ganado
con el corte perfecto de ese mes.</p>
{_tabla(real) if not real.empty else "<p>Todavía no hay ningún mes cerrado. El primero cierra cuando se procese M+2.</p>"}
{graf_real}

<h2>Vista data scientist</h2>
<h3>Las dos estrategias, mes a mes</h3>
{_tabla(por_mes)}
<h3>Tiempos de esta corrida (límite: {config.PRESUPUESTO_SEG // 60} minutos)</h3>
{tiempos}
<h3>Alertas de esta corrida</h3>
<ul>{alertas}</ul>
<h3>Chequeos de calidad acumulados</h3>
{_tabla(calidad)}
<h3>Historial de corridas</h3>
{_tabla(corridas)}

<hr><p style="font-size:.8rem;color:#666">
Generado por <code>src/paso07_dashboard.py</code>. Las decisiones de modelado y su
evidencia están en <code>docs/DECISIONES.md</code> y <code>docs/hallazgos.md</code>.</p>
</body></html>"""

    config.DASHBOARDS.mkdir(parents=True, exist_ok=True)
    destino = config.DASHBOARDS / "reporte.html"
    destino.write_text(doc, encoding="utf-8")
    log.info("Reporte: %s (%d meses acumulados)", destino.name,
             0 if por_mes.empty else por_mes.periodo.nunique())
