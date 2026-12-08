"""Paso 07 · Reporte de seguimiento.

Regenera dashboards/reporte.html desde DuckDB y la historia. Es ACUMULATIVO:
cada corrida agrega su mes, y el reporte trae TODOS los meses adentro, con un
selector arriba para pararse en cualquiera.

Dos vistas, cada una contesta sus preguntas:
  negocio          ¿mando la campaña de este mes? ¿a cuántos, cuánto cuesta?
                   ¿cuánto ganamos de verdad en los meses cerrados?
  data scientist   ¿entró bien el dato? ¿se corrió la población? ¿ordena bien?
                   ¿las probabilidades son creíbles? ¿cortamos en el lugar justo?

Cada mes dice si está CERRADO (su ganancia real ya se conoce) o PENDIENTE (se
cierra cuando entre M+2). Así, pararse en 202005 el día de la clase dice
"se cierra con 202007", y al procesar 202007 se completa solo.

Sin librerías de gráficos: el html es un archivo suelto, los datos van adentro
como JSON y los gráficos se dibujan en SVG con un poco de JavaScript. Se abre
con doble clic, sin servidor.

Owner: (completar)
"""
import json
import logging

import duckdb
import numpy as np
import pandas as pd

from . import config

log = logging.getLogger("pipeline")

PASO_CURVA = 50          # resolución de la curva de ganancia (cantidad de envíos)
MAX_CURVA = 20_000
BINS_PROB = np.concatenate([[0], 10 ** np.arange(-4, 0.01, 0.1)])   # escala log, 1e-4 a 1


# --------------------------------------------------------------- lo que se guarda por corrida

def _registrar(con, ctx) -> None:
    con.sql("CREATE TABLE IF NOT EXISTS corridas ("
            "periodo INTEGER, campeon VARCHAR, motivo VARCHAR, clientes INTEGER, "
            "variables INTEGER, segundos DOUBLE, alertas INTEGER)")
    con.sql(f"DELETE FROM corridas WHERE periodo = {ctx.periodo}")
    con.sql("INSERT INTO corridas VALUES (?, ?, ?, ?, ?, ?, ?)", params=[
        ctx.periodo, ctx.campeon or "—", ctx.resumen.get("motivo_campeon", ""),
        int(ctx.resumen.get("clientes_del_mes", 0)), int(ctx.resumen.get("variables", 0)),
        float(sum(ctx.tiempos.values())), len(ctx.alertas)])
    guardar_mes(con, ctx.periodo, ctx.alertas, ctx.tiempos,
                resumen_entrada(ctx.periodo, ctx.resumen.get("valores_no_numericos")))


def guardar_mes(con, periodo, alertas, tiempos, entrada) -> None:
    """Alertas, tiempos y resumen de entrada del mes, para que el reporte los tenga TODOS."""
    con.sql("CREATE TABLE IF NOT EXISTS alertas (periodo INTEGER, texto VARCHAR)")
    con.sql("CREATE TABLE IF NOT EXISTS tiempos (periodo INTEGER, paso VARCHAR, segundos DOUBLE)")
    con.sql("CREATE TABLE IF NOT EXISTS entrada (periodo INTEGER, datos VARCHAR)")
    for t in ("alertas", "tiempos", "entrada"):
        con.sql(f"DELETE FROM {t} WHERE periodo = {periodo}")
    for a in alertas:
        con.sql("INSERT INTO alertas VALUES (?, ?)", params=[periodo, a])
    for paso, s in tiempos.items():
        con.sql("INSERT INTO tiempos VALUES (?, ?, ?)", params=[periodo, paso, float(s)])
    con.sql("INSERT INTO entrada VALUES (?, ?)", params=[periodo, json.dumps(entrada)])


def resumen_entrada(periodo: int, rotos=None) -> dict:
    """El análisis del archivo que entró, contra el mes anterior.

    Mira lo que un archivo mal armado rompe sin hacer ruido: clientes que
    aparecen o desaparecen, columnas que se vacían y columnas que se APAGAN
    (pasan a valer siempre lo mismo). Lo último no lo ve un chequeo de vacíos:
    en 202006 el saldo de cuenta vale 0 para el 100% de los clientes.
    """
    hoy = pd.read_parquet(config.HISTORIA / f"{periodo}.parquet")
    arch_ant = config.HISTORIA / f"{config.mes_anterior(periodo)}.parquet"
    r = {"filas": len(hoy), "columnas": len(hoy.columns),
         "vacios_pct": round(100 * float(hoy.isna().mean().mean()), 2),
         "valores_no_numericos": rotos}
    if not arch_ant.exists():
        return r
    ant = pd.read_parquet(arch_ant)
    c_hoy, c_ant = set(hoy.numero_de_cliente), set(ant.numero_de_cliente)
    comunes = [c for c in hoy.columns if c in ant.columns and c not in ("numero_de_cliente", "foto_mes")]
    na_h, na_a = hoy[comunes].isna().mean(), ant[comunes].isna().mean()
    d = (na_h - na_a).abs().sort_values(ascending=False)
    nun_h, nun_a = hoy[comunes].nunique(), ant[comunes].nunique()
    apagadas = [c for c in comunes if nun_h[c] <= 1 and nun_a[c] > 1]
    r.update({
        "filas_ant": len(ant),
        "clientes_nuevos": len(c_hoy - c_ant), "clientes_perdidos": len(c_ant - c_hoy),
        "col_faltantes": [c for c in ant.columns if c not in hoy.columns],
        "col_nuevas": [c for c in hoy.columns if c not in ant.columns],
        "vacios_pct_ant": round(100 * float(ant.isna().mean().mean()), 2),
        "mas_cambio_vacios": [{"col": c, "hoy": round(100 * na_h[c], 1), "ant": round(100 * na_a[c], 1)}
                              for c in d.index[:8] if d[c] > 0.001],
        "apagadas": [{"col": c, "valor": None if pd.isna(hoy[c].iloc[0]) else float(hoy[c].iloc[0])}
                     for c in apagadas],
    })
    return r


# --------------------------------------------------------------- armado del reporte

def _leer(con, consulta):
    try:
        return con.sql(consulta).df()
    except duckdb.Error:
        return pd.DataFrame()


def _clientes(mes, cache={}):
    if mes not in cache:
        arch = config.HISTORIA / f"{mes}.parquet"
        cache[mes] = (set(pd.read_parquet(arch, columns=["numero_de_cliente"]).numero_de_cliente)
                      if arch.exists() else None)
    return cache[mes]


def _baja2(mes):
    """Los BAJA+2 reales de `mes`, o None si todavía no se puede saber."""
    m0, m1, m2 = _clientes(mes), _clientes(config.menos(mes, -1)), _clientes(config.menos(mes, -2))
    if m0 is None or m1 is None or m2 is None:
        return None
    return (m0 & m1) - m2


def _curva(prob, paga):
    orden = np.argsort(-prob, kind="stable")
    acum = np.cumsum(np.where(paga[orden], config.GANANCIA_ACIERTO, -config.COSTO_ESTIMULO))
    ks = np.arange(PASO_CURVA, min(MAX_CURVA, len(acum)) + 1, PASO_CURVA)
    k_opt = int(np.argmax(acum)) + 1
    return {"k": ks.tolist(), "g": np.round(acum[ks - 1] / 1e6, 2).tolist(),
            "k_opt": k_opt, "g_opt": round(float(acum[k_opt - 1]) / 1e6, 2)}


def armar_datos(con) -> dict:
    corridas = _leer(con, "SELECT * FROM corridas ORDER BY periodo")
    if corridas.empty:
        return {"meses": []}
    scores = _leer(con, "SELECT periodo, estrategia, numero_de_cliente, probabilidad, enviar, campeon "
                        "FROM scores")
    real = _leer(con, "SELECT * FROM ganancia")
    alertas = _leer(con, "SELECT * FROM alertas")
    tiempos = _leer(con, "SELECT * FROM tiempos")
    entrada = _leer(con, "SELECT * FROM entrada")
    psi = _leer(con, "SELECT periodo, replace(chequeo, 'psi:', '') AS var, valor FROM calidad "
                     "WHERE paso = '04_post' AND chequeo LIKE 'psi:%'")

    meses = {}
    for c in corridas.itertuples():
        p = int(c.periodo)
        sc = scores[scores.periodo == p]
        al = alertas[alertas.periodo == p].texto.tolist() if not alertas.empty else []
        est = {}
        for e, g in sc.groupby("estrategia"):
            prob, env = g.probabilidad.to_numpy(), g.enviar.to_numpy().astype(bool)
            hist = np.histogram(np.clip(prob, 0, 1), bins=BINS_PROB)[0] / max(1, len(prob))
            est[e] = {
                "envios": int(env.sum()), "prob_media": float(prob.mean()),
                "gan_esperada": float(np.sum(np.where(env, prob * config.GANANCIA_ACIERTO
                                                      - (1 - prob) * config.COSTO_ESTIMULO, 0))),
                "campeon": bool(g.campeon.any()),
                "vetada": any(a.startswith(f"Veto a '{e}'") for a in al),
                "hist": np.round(hist, 5).tolist(),
            }
        b2 = _baja2(p)
        cierre = None
        if b2 is not None:
            cierre = {"baja2": len(b2), "tasa": len(b2) / max(1, int(c.clientes)), "est": {}}
            for e, g in sc.groupby("estrategia"):
                paga = np.isin(g.numero_de_cliente.to_numpy(), np.fromiter(b2, dtype=np.int64))
                fila = real[(real.periodo == p) & (real.estrategia == e)] if not real.empty else real
                cierre["est"][e] = {**_curva(g.probabilidad.to_numpy(), paga),
                                    **({k: float(v) for k, v in fila.iloc[0][
                                        ["enviados", "aciertos", "ganancia", "techo", "auc"]].items()}
                                       if not fila.empty else {})}
        ent = entrada[entrada.periodo == p] if not entrada.empty else entrada
        ti = tiempos[tiempos.periodo == p] if not tiempos.empty else tiempos
        ps = psi[psi.periodo == p] if not psi.empty else psi
        meses[p] = {
            "campeon": c.campeon, "motivo": c.motivo, "clientes": int(c.clientes),
            "segundos": round(float(c.segundos), 1), "estrategias": est, "cierre": cierre,
            "cierra_con": config.menos(p, -2),
            "alertas": al,
            "tiempos": {r.paso: round(float(r.segundos), 1) for r in ti.itertuples()},
            "entrada": json.loads(ent.datos.iloc[0]) if not ent.empty else None,
            "psi": {r.var: round(float(r.valor), 3) for r in ps.itertuples() if np.isfinite(r.valor)},
        }
    # La historia sembrada (2019) no pasó por el pipeline: no tiene scores ni
    # ganancia, pero sí dato y cartera. Su análisis de entrada se calcula una
    # sola vez y queda en la base, así cada corrida no lo rehace.
    ya = set(entrada.periodo) if not entrada.empty else set()
    historia = sorted(int(a.stem) for a in config.HISTORIA.glob("*.parquet")
                      if a.stem.isdigit() and int(a.stem) not in meses)
    for p in historia:
        if p not in ya:
            e = resumen_entrada(p)
            con.sql("CREATE TABLE IF NOT EXISTS entrada (periodo INTEGER, datos VARCHAR)")
            con.sql("INSERT INTO entrada VALUES (?, ?)", params=[p, json.dumps(e)])
        else:
            e = json.loads(entrada[entrada.periodo == p].datos.iloc[0])
        b2 = _baja2(p)
        meses_h = {"historia": True, "clientes": e["filas"], "entrada": e,
                   "baja2": None if b2 is None else len(b2),
                   "tasa": None if b2 is None else len(b2) / max(1, e["filas"])}
        meses[p] = meses_h

    procesados = sorted(p for p in meses if not meses[p].get("historia"))
    return {"meses": procesados, "todos": sorted(meses), "datos": meses,
            "params": {"acierto": config.GANANCIA_ACIERTO, "costo": config.COSTO_ESTIMULO,
                       "umbral": config.UMBRAL, "presupuesto": config.PRESUPUESTO_SEG},
            "bins": [float(x) for x in BINS_PROB]}


def generar(con) -> int:
    datos = armar_datos(con)
    plantilla = (config.RAIZ / "src" / "reporte_plantilla.html").read_text(encoding="utf-8")
    doc = plantilla.replace("/*__DATOS__*/null", json.dumps(datos, ensure_ascii=False))
    config.DASHBOARDS.mkdir(parents=True, exist_ok=True)
    (config.DASHBOARDS / "reporte.html").write_text(doc, encoding="utf-8")
    return len(datos["meses"])


def run(ctx: config.Contexto) -> None:
    config.DB.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(config.DB))
    _registrar(con, ctx)
    n = generar(con)
    con.close()
    log.info("Reporte: reporte.html (%d meses acumulados)", n)
