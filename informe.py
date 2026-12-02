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


def html_dashboard(kpis: list, figuras: list, tablas: list, filtros: str = "", generado_por: str = "") -> str:
    """HTML autocontenido del dashboard: KPIs (etiqueta, valor, subtítulo, ayuda), gráficos (título, figura, archivo PNG)
    y tablas (título, DataFrame). El primer gráfico incluye plotly.js para verse sin internet."""
    tarjetas = "".join(f"<div class='kpi'><div class='et'>{escape(e)}</div><div class='v'>{escape(v)}</div>"
                       f"<div class='sub'>{escape(s)}</div><div class='ay'>{escape(a)}</div></div>"
                       for e, v, s, a in kpis)
    graficos = ""
    for i, (titulo, fig, archivo) in enumerate(figuras):
        fig = ajustar_figura(fig)
        fig.update_layout(template="plotly_white", paper_bgcolor="#fff", plot_bgcolor="#fff", font_color="#243b53")
        graficos += f"<h2>{escape(titulo)}</h2>" + fig.to_html(full_html=False, include_plotlyjs=(i == 0),
                                                               config=config_grafico(archivo))
    tbl = "".join(f"<h2>{escape(t)}</h2>{_tabla(df)}" for t, df in tablas)
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>Dashboard · Monitoreo El Torito</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>{ESTILO}</style></head><body>
<h1>Dashboard · Monitoreo ambiental del tranque El Torito</h1>
<p class="nota">Generado el {datetime.now():%d/%m/%Y %H:%M}{(" por " + escape(generado_por)) if generado_por else ""}. {escape(filtros)}</p>
<div class="kpis">{tarjetas}</div>
{graficos}
{tbl}
{_pie_autores()}
</body></html>"""
