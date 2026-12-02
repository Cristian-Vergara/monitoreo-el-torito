"""
Informe de salida: genera un Excel y un informe HTML con los resultados del momento,
y el HTML descargable del dashboard.

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026

Formato: en el HTML los números se muestran con coma decimal y punto de miles y las fechas como dd/mm/aaaa.
En el Excel los números y las fechas se guardan como números y fechas (no como texto): Excel los muestra
según la configuración regional del equipo.
"""
from __future__ import annotations

import io
from datetime import datetime
from html import escape

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

import reglas as R

# Columnas de texto que contienen fechas (en la base se guardan como texto ISO)
COLUMNAS_FECHA = {"fecha", "fecha_dato", "emitida", "revisada", "fecha_accion", "cerrada", "momento",
                  "modificado_el", "Fecha", "Momento", "Emitida"}
FORMATO_FECHA_XLSX = "dd/mm/yyyy hh:mm"


def _con_fechas(df: pd.DataFrame) -> pd.DataFrame:
    """Convierte a fecha las columnas de fecha guardadas como texto."""
    d = df.copy()
    for c in d.columns:
        if c in COLUMNAS_FECHA and not pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = pd.to_datetime(d[c].replace("", None), errors="coerce")
    return d


def _excel_seguro(df: pd.DataFrame) -> pd.DataFrame:
    """Números como números y fechas como fechas (sin zona horaria), nunca como texto."""
    d = _con_fechas(df)
    for c in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = d[c].dt.tz_localize(None) if getattr(d[c].dt, "tz", None) is not None else d[c]
        elif d[c].dtype == object:
            # columnas de texto con solo números (p. ej. valor leído de la base) -> número
            num = pd.to_numeric(d[c], errors="coerce")
            if d[c].notna().any() and num.notna().sum() == d[c].notna().sum() and \
                    not d[c].dropna().map(lambda v: isinstance(v, str)).any():
                d[c] = num
    return d


def resumen_tabla(resumen: list) -> pd.DataFrame:
    """resumen: lista de dicts {Concepto, Valor (número o texto), Unidad, Texto (formato chileno)}."""
    return pd.DataFrame(resumen, columns=["Concepto", "Valor", "Unidad", "Texto"])


def alertas_para_salida(alertas: pd.DataFrame) -> pd.DataFrame:
    """Tabla de alertas con Valor, Rango aceptado y Desvío (unidades y %)."""
    if alertas is None or alertas.empty:
        return pd.DataFrame(columns=["id", "tipo", "punto", "parametro", "fecha_dato", "valor", "unidad",
                                     "Rango aceptado", "desvio", "desvio_pct", "criterio", "estado"])
    a = R.columnas_rango_alertas(alertas)
    orden = ["id", "tipo", "punto", "parametro", "fecha_dato", "valor", "unidad", "rango_min", "rango_max",
             "Rango aceptado", "desvio", "desvio_pct", "Desvío", "criterio", "simulado", "emitida", "estado",
             "responsable", "decision", "revisada", "accion", "fecha_accion", "verificacion", "cerrada"]
    return a[[c for c in orden if c in a.columns]]


def excel(resumen: list, mt, mp, alertas, kpi, base, invalidos, bitacora, datos, equipos=None,
          rangos=None, cargas=None) -> bytes:
    buf = io.BytesIO()
    al = alertas_para_salida(alertas).drop(columns=["Desvío"], errors="ignore").rename(
        columns={"valor": "Valor", "Rango aceptado": "Rango aceptado", "desvio": "Desvío (unidades)",
                 "desvio_pct": "Desvío (%)", "rango_min": "Rango mín.", "rango_max": "Rango máx.",
                 "unidad": "Unidad"})
    hojas = [
        ("Resumen", resumen_tabla(resumen)[["Concepto", "Valor", "Unidad"]]),
        ("Matriz tranque", mt), ("Matriz plataforma", mp), ("Indicadores", kpi),
        ("Alertas", al), ("Linea base", base),
    ]
    if rangos is not None:
        hojas.append(("Rangos de alerta", rangos))
    if equipos is not None:
        hojas.append(("Equipos", equipos))
    if cargas is not None:
        hojas.append(("Cargas de la base", cargas))
    hojas += [("Datos invalidos", invalidos), ("Bitacora", bitacora), ("Datos validados", datos)]
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for nombre, df in hojas:
            _excel_seguro(df).to_excel(xw, sheet_name=nombre, index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                largo = max(len(str(c.value)) if c.value is not None else 0 for c in col[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, largo + 2), 60)
                for c in col[1:]:
                    if isinstance(c.value, datetime):
                        c.number_format = FORMATO_FECHA_XLSX
            ws.freeze_panes = "A2"
    return buf.getvalue()


def _celda(c, v, sin_miles=()):
    if R._es_vacio(v) or (isinstance(v, str) and v == ""):
        return ""
    if isinstance(v, (pd.Timestamp, datetime)):
        return R.fmt_fecha(v)
    if isinstance(v, (bool, np.bool_)):
        return "Sí" if v else "No"
    if isinstance(v, (int, np.integer)):
        return R.fmt_num(v, 0, miles=c not in sin_miles)
    if isinstance(v, (float, np.floating)):
        return R.fmt_num(v, miles=c not in sin_miles)
    return str(v)


def _tabla(df: pd.DataFrame, colorear=None) -> str:
    df = _con_fechas(df)
    colores = {"Alta": "#fadbd8", "Media": "#fff1cc", "Baja": "#ddeee6",
               "Posible superación normativa": "#fadbd8", "Revisión": "#fff1cc", "Calidad del dato": "#e7edf3",
               R.TIPO_CAPACIDAD: "#f3e5f5"}
    sin_miles = R.COLUMNAS_SIN_MILES
    filas = []
    for _, r in df.iterrows():
        celdas = []
        for c in df.columns:
            v = r[c]
            estilo = ""
            if colorear and c in (colorear if isinstance(colorear, (list, tuple)) else [colorear]) and v in colores:
                estilo = f' style="background:{colores[v]}"'
            celdas.append(f"<td{estilo}>{escape(_celda(c, v, sin_miles))}</td>")
        filas.append("<tr>" + "".join(celdas) + "</tr>")
    cab = "".join(f"<th>{escape(str(c))}</th>" for c in df.columns)
    return f"<table><thead><tr>{cab}</tr></thead><tbody>{''.join(filas)}</tbody></table>"


ESTILO = """
body{font-family:Arial,Helvetica,sans-serif;color:#243b53;margin:32px auto;max-width:1100px;padding:0 16px;font-size:14px;background:#fff}
h1{font-size:22px} h2{font-size:17px;margin-top:28px;border-bottom:2px solid #243b53;padding-bottom:4px}
table{border-collapse:collapse;width:100%;margin:8px 0} th,td{border:1px solid #cfd8e3;padding:4px 6px;text-align:left;vertical-align:top}
th{background:#243b53;color:#fff} .nota{color:#52677c;font-size:12px}
.res th{background:#eef2f6;color:#243b53;width:40%}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:12px 0}
.kpi{border:1px solid #cfd8e3;border-radius:8px;padding:10px 12px;background:#f7f9fb}
.kpi .et{font-size:12px;color:#52677c} .kpi .v{font-size:22px;font-weight:bold;margin:2px 0}
.kpi .sub{font-size:13px;font-weight:bold;color:#243b53;margin-bottom:4px}
.kpi .ay{font-size:11px;color:#52677c}
@media print{.noprint{display:none}}
"""


def _pie_autores() -> str:
    """Pie de página con los autores (desde la constante R.AUTORES)."""
    return ('<hr><p class="nota autores">' + "<br>".join(escape(x) for x in R.lineas_autores()) + "</p>")


def ajustar_figura(fig, titulo_archivo: str | None = None):
    """Formato común de los gráficos: coma decimal, punto de miles y fechas dd/mm/aaaa."""
    fig.update_layout(separators=",.")
    # ejes de fecha: los de plotly.express no declaran type="date", así que se detectan por los datos
    ejes_fecha = set()
    for t in fig.data:
        x = getattr(t, "x", None)
        if x is not None and len(x) and pd.api.types.is_datetime64_any_dtype(pd.Series(list(x)).dropna().infer_objects()):
            ejes_fecha.add(getattr(t, "xaxis", None) or "x")
    for ax in fig.select_xaxes():
        nombre = "x" + ax.plotly_name[5:]   # xaxis -> x, xaxis2 -> x2
        if ax.type == "date" or nombre in ejes_fecha:
            ax.type = "date"
            ax.hoverformat = ax.hoverformat or "%d/%m/%Y %H:%M"
            ax.tickformat = ax.tickformat or "%d/%m/%Y"
    return fig


def config_grafico(nombre_archivo: str) -> dict:
    """Configuración de Plotly: nombre claro al descargar el gráfico como PNG desde la barra."""
    return {"displaylogo": False,
            "toImageButtonOptions": {"format": "png", "filename": nombre_archivo, "scale": 2}}


def figura_sulfato(serie_sulfato: pd.DataFrame, limite: float = R.LIMITE_SULFATO_ET0F):
    fig = px.line(serie_sulfato, x="fecha", y="valor", color="punto", markers=True, log_y=True,
                  labels={"valor": "Sulfato (mg/L, escala log)", "fecha": "Fecha", "punto": "Punto"},
                  title="Sulfato en los cuatro puntos", template="plotly_white",
                  color_discrete_map=R.COLOR_PUNTO, category_orders={"punto": R.PUNTOS})
    if not serie_sulfato.empty:
        fig.add_scatter(x=[serie_sulfato["fecha"].min(), serie_sulfato["fecha"].max()], y=[limite] * 2,
                        mode="lines", line=dict(color="#c0392b", dash="dash"),
                        name=f"Límite RCA ET-0F ({R.fmt_num(limite)} mg/L)")
    fig.update_xaxes(type="date")
    return ajustar_figura(fig)


def html(resumen: list, mt, mp, alertas, kpi, base, serie_sulfato: pd.DataFrame, corte, equipos=None,
         rangos=None, limite: float = R.LIMITE_SULFATO_ET0F, generado_por: str = "") -> str:
    fig = figura_sulfato(serie_sulfato, limite)
    graf = fig.to_html(full_html=False, include_plotlyjs=True,   # autocontenido: el gráfico se ve sin internet
                       config=config_grafico(f"sulfato_el_torito_{datetime.now():%Y%m%d}"))
    res = "".join(f"<tr><th>{escape(str(f['Concepto']))}</th><td>{escape(str(f['Texto']))}</td></tr>" for f in resumen)
    cols_m = ["ID", "Impacto", "M", "E", "D", "P = M+E+D", "Prioridad", "Prioridad P'", "Significativo", "Origen de M"]
    al = alertas_para_salida(alertas)
    if not al.empty:
        al = al[["tipo", "punto", "parametro", "fecha_dato", "valor", "Rango aceptado", "Desvío", "estado",
                 "responsable", "accion", "verificacion"]].rename(
            columns={"tipo": "Tipo", "punto": "Punto", "parametro": "Parámetro", "fecha_dato": "Fecha",
                     "valor": "Valor", "estado": "Estado", "responsable": "Responsable", "accion": "Acción",
                     "verificacion": "Verificación"})
    sec_eq = ""
    if equipos is not None:
        sec_eq = (f"<h2>4. Equipos de la plataforma (Ecuación 1 por equipo)</h2>{_tabla(equipos)}"
                  "<p class='nota'>kWh/año = cantidad · potencia (W) · horas/día · días/mes · 12 / 1000. "
                  "Solo los equipos activos suman al total (R3, R4 y K4) y al número de equipos (R1, R2, R10 y K6).</p>")
    sec_rangos = f"<h2>8. Rangos de alerta vigentes</h2>{_tabla(rangos)}" if rangos is not None else ""
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>Informe de salida · Monitoreo El Torito</title>
<style>{ESTILO}</style></head><body>
<h1>Informe de salida · Monitoreo ambiental del tranque El Torito</h1>
<p class="nota">Generado el {datetime.now():%d/%m/%Y %H:%M}{(" por " + escape(generado_por)) if generado_por else ""} con el prototipo académico. Línea base con datos hasta {pd.Timestamp(corte):%d/%m/%Y}.
Datos históricos reales (marzo 2021 a septiembre 2022); los registros marcados como simulados son de demostración. Una alerta indica revisión, no incumplimiento.</p>
<p class="noprint nota">Para guardarlo como PDF: Imprimir → Guardar como PDF.</p>
<h2>1. Resumen</h2><table class="res">{res}</table>
<h2>2. Matriz principal: impactos del tranque (P = M + E + D)</h2>{_tabla(mt[cols_m], ["Prioridad", "Prioridad P'"])}
<p class="nota">Significativo: M ≥ 2 y P ≥ 7, o declarado significativo por la RCA N.º 02/2020. P' = 2M + E + D es la prueba de sensibilidad (baja 4–6, media 7–9, alta 10–12).</p>
<h2>3. Matriz complementaria: impactos de la plataforma</h2>{_tabla(mp[cols_m], ["Prioridad", "Prioridad P'"])}
{sec_eq}
<h2>5. Indicadores</h2>{_tabla(kpi)}
<h2>6. Alertas vigentes</h2>{_tabla(al, "Tipo") if not al.empty else "<p>No hay alertas vigentes.</p>"}
<p class="nota">Rango aceptado: rango que debía cumplir el valor, guardado al emitir la alerta. Desvío: cuánto se pasó (en unidades y en % del límite superado). Las alertas antiguas sin rango guardado muestran «—».</p>
<h2>7. Línea base (rangos de K9 a K11)</h2>{_tabla(base)}
{sec_rangos}
<h2>9. Evolución del sulfato</h2>{graf}
{_pie_autores()}
</body></html>"""


ESTILO_DASHBOARD = """
.enc td,.enc th{font-size:13px} .enc th{background:#eef2f6;color:#243b53;width:22%}
h2.sub{font-size:19px;background:#243b53;color:#fff;border:0;padding:6px 10px;border-radius:4px;margin-top:34px}
.grafico{margin:14px 0 22px;padding:10px 12px;border:1px solid #cfd8e3;border-radius:8px;background:#fff}
.grafico h3{font-size:16px;margin:2px 0 4px} .grafico .nota{margin:4px 0 8px}
.grafico .fig{overflow-x:auto} .fila{display:flex;flex-wrap:nowrap} .grafico table{width:auto;min-width:50%}
.msg{background:#f7f9fb;border:1px dashed #9fb3c8;padding:14px;border-radius:6px;color:#243b53}
@page{size:A4 landscape;margin:10mm}
@media print{
  body{margin:0;max-width:none;padding:0;font-size:12px}
  .grafico,.kpis,.kpi,table.enc,.tabla{break-inside:avoid;page-break-inside:avoid}
  .grafico{border:0;padding:0;margin:0 0 6mm}
  h2,h3{break-after:avoid;page-break-after:avoid}
  h2.sub{break-before:page;page-break-before:always;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  h2.sub.primera{break-before:auto;page-break-before:auto}
  .kpi,th{-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .modebar-container{display:none!important}
}
"""
ANCHO_FIGURA_HTML = 1000   # px: cabe en una hoja A4 horizontal (277 mm útiles ≈ 1.047 px)
ALTO_MAX_FIGURA_HTML = 400  # px: gráfico + título + nota + tabla caben en una hoja (190 mm ≈ 718 px)


def html_dashboard(kpis: list, secciones: list, tablas: list, filtros: str = "", generado_por: str = "",
                   corte=None, margen=None) -> str:
    """HTML autocontenido del dashboard completo.

    kpis: (etiqueta, valor, subtítulo, ayuda). secciones: (nombre de la subpestaña, [gráfico, ...]); cada gráfico
    es un dict con titulo, nota, fig (o None), archivo, mensaje (si no hay gráfico) y tablas [(título, DataFrame)].
    tablas: (título, DataFrame) al final. plotly.js se incluye UNA sola vez en el encabezado (se abre sin internet).
    Estilos @media print: hoja A4 horizontal, cada gráfico sin cortarse entre páginas.
    """
    from plotly.offline import get_plotlyjs

    tarjetas = "".join(f"<div class='kpi'><div class='et'>{escape(e)}</div><div class='v'>{escape(v)}</div>"
                       f"<div class='sub'>{escape(s)}</div><div class='ay'>{escape(a)}</div></div>"
                       for e, v, s, a in kpis)
    cuerpo, n = "", 0
    for j, (nombre, graficos) in enumerate(secciones):
        cuerpo += f"<h2 class='sub{' primera' if j == 0 else ''}'>{escape(nombre)}</h2>"
        for g in graficos:
            bloque = f"<h3>{escape(g['titulo'])}</h3>"
            if g.get("nota"):
                bloque += f"<p class='nota'>{escape(g['nota'])}</p>"
            figs = list(g.get("figs", []))
            if g.get("fig") is not None:
                figs.insert(0, (g["fig"], g.get("archivo")))
            # varios gráficos de una misma pregunta van lado a lado (así el bloque cabe en una hoja)
            anchos = g.get("anchos") or [1 / max(len(figs), 1)] * len(figs)
            html_figs = ""
            for (fig, archivo), frac in zip(figs, anchos):
                fig = ajustar_figura(go.Figure(fig))   # copia: no altera la figura de la pantalla
                fig.update_layout(template="plotly_white", paper_bgcolor="#fff", plot_bgcolor="#fff",
                                  font_color="#243b53", width=int(ANCHO_FIGURA_HTML * frac), autosize=False,
                                  height=min(fig.layout.height or ALTO_MAX_FIGURA_HTML, ALTO_MAX_FIGURA_HTML))
                n += 1
                cfg = dict(config_grafico(archivo or f"grafico_{n}"), responsive=False)
                html_figs += "<div>" + fig.to_html(full_html=False, include_plotlyjs=False, config=cfg,
                                                   div_id=f"grafico_{n}") + "</div>"
            if html_figs:
                bloque += f"<div class='fig fila'>{html_figs}</div>"
            if g.get("detalle"):
                bloque += f"<p><b>{escape(g['detalle'])}</b></p>"
            if g.get("mensaje"):
                bloque += f"<div class='msg'>{escape(g['mensaje'])}</div>"
            for t, df in g.get("tablas", []):
                bloque += f"<p class='nota'><b>{escape(t)}</b></p><div class='tabla'>{_tabla(df)}</div>"
            cuerpo += f"<section class='grafico'>{bloque}</section>"
    tbl = "".join(f"<section class='grafico'><h3>{escape(t)}</h3>{_tabla(df)}</section>" for t, df in tablas)
    ahora = datetime.now()
    enc = [("Proyecto", "Monitoreo ambiental · Tranque de relaves El Torito"),
           ("Institución", R.AUTORES["institucion"]),
           ("Autores", ", ".join(R.AUTORES["autores"]) + f" · Profesora: {R.AUTORES['profesora']} · {R.AUTORES['anio']}"),
           ("Generado por", generado_por or "—"),
           ("Fecha de generación", f"{ahora:%d/%m/%Y %H:%M}")]
    if corte is not None:
        enc.append(("Línea base con datos hasta", f"{pd.Timestamp(corte):%d/%m/%Y}"))
    if margen is not None:
        enc.append(("Margen de tolerancia", R.fmt_num(margen, suf=" %")))
    if filtros:
        enc.append(("Filtros", filtros))
    filas_enc = "".join(f"<tr><th>{escape(a)}</th><td>{escape(str(b))}</td></tr>" for a, b in enc)
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>Dashboard · Monitoreo El Torito</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>{ESTILO}{ESTILO_DASHBOARD}</style>
<script type="text/javascript">{get_plotlyjs()}</script></head><body>
<h1>Dashboard · Monitoreo ambiental del tranque El Torito</h1>
<table class="res enc">{filas_enc}</table>
<p class="nota">Datos históricos reales (marzo 2021 a septiembre 2022); los registros simulados (X) son de demostración.
Solo se grafican datos válidos. Una alerta indica revisión, no incumplimiento.</p>
<p class="noprint nota">Para guardarlo como PDF: Imprimir → Guardar como PDF (hoja horizontal).</p>
<h2>Indicadores (KPI)</h2>
<div class="kpis">{tarjetas}</div>
{cuerpo}
{tbl}
{_pie_autores()}
</body></html>"""
