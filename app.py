"""
Prototipo de monitoreo ambiental · Tranque El Torito
Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026

Ejecutar:  streamlit run app.py

Este archivo solo dibuja la interfaz: la lógica está en reglas.py (cálculos) y almacen.py (base de datos).
"""
from __future__ import annotations

import re
import time as reloj
from datetime import date, datetime, time

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import acceso as AC
import almacen as A
import informe as INF
import reglas as R

st.set_page_config(page_title="Monitoreo El Torito", page_icon="💧", layout="wide",
                   menu_items={"About": R.autores_markdown()})

# Celdas coloreadas: el texto oscuro fijo (#1F2933) se lee sobre el fondo pastel en modo claro y oscuro
COLOR_PRIORIDAD = {"Alta": "background-color:#fadbd8;color:#1F2933", "Media": "background-color:#fff1cc;color:#1F2933",
                   "Baja": "background-color:#ddeee6;color:#1F2933"}
COLOR_TIPO = {"Posible superación normativa": "background-color:#fadbd8;color:#1F2933",
              "Revisión": "background-color:#fff1cc;color:#1F2933",
              "Calidad del dato": "background-color:#e7edf3;color:#1F2933",
              R.TIPO_CAPACIDAD: "background-color:#f3e5f5;color:#1F2933"}
COLOR_USO = {"Estable": "background-color:#ddeee6;color:#1F2933", "Alerta": "background-color:#fff1cc;color:#1F2933",
             "Crítico": "background-color:#fadbd8;color:#1F2933"}
GRIS_REFERENCIA = "#7B8DA0"   # línea y texto del corte: legible sobre fondo claro y oscuro
SEPARADOR_OTROS = "── Otros parámetros (solo visualización) ──"
PUNTO_BASE = "Base de datos"   # "punto" de las alertas de capacidad

@st.cache_resource
def conexion():
    return A.conectar()


con = conexion()

# ---------------------------------------------------------------------------
# Estado de la sesión (la configuración oficial NO vive aquí: está en la tabla "configuracion")
# ---------------------------------------------------------------------------
ss = st.session_state


@st.cache_resource
def control_intentos() -> AC.ControlIntentos:
    """Contador de intentos fallidos compartido por todas las sesiones del servidor."""
    return AC.ControlIntentos()


def cuentas_configuradas():
    try:
        return AC.leer_cuentas(st.secrets)
    except Exception:  # noqa: BLE001 — sin archivo de secrets
        return {}, []


CUENTAS, ERRORES_CUENTAS = cuentas_configuradas()


def cerrar_sesion(detalle: str = "Cierre de sesión por el usuario", aviso: str = "Sesión cerrada."):
    cuenta = ss.get("cuenta")
    if cuenta:
        A.registrar(con, cuenta["usuario"], cuenta["rol"], "Cierre de sesión", detalle)
    ss.clear()
    ss["aviso_ingreso"] = aviso


# Sesión: el usuario y el rol salen SIEMPRE de la cuenta (no hay ningún widget que los cambie). Se vuelven a
# tomar de los Secrets en cada ejecución: si la cuenta se borra o cambia de rol, se aplica de inmediato.
if ss.get("cuenta"):
    _cta = CUENTAS.get(ss["cuenta"]["usuario"])
    if _cta is None:
        cerrar_sesion("Cuenta eliminada de los Secrets", "Su cuenta ya no existe. Ingrese con otra cuenta.")
    elif AC.sesion_expirada(ss.get("ultima_actividad"), reloj.time()):
        cerrar_sesion("Cierre por inactividad (30 minutos)",
                      "Su sesión se cerró tras 30 minutos sin actividad. Vuelva a ingresar.")
    else:
        ss["cuenta"] = {k: _cta[k] for k in ("usuario", "nombre", "rol")}
        ss["ultima_actividad"] = reloj.time()
ss["usuario"] = ss["cuenta"]["usuario"] if ss.get("cuenta") else None
ss["rol"] = ss["cuenta"]["rol"] if ss.get("cuenta") else None
ss.setdefault("ajustes", {})
ss.setdefault("upl_n", 0)      # clave dinámica del cargador de archivos
ss.setdefault("camp_n", 0)     # clave dinámica de la tabla de campaña
ss.setdefault("eq_n", 0)       # clave dinámica de la tabla de equipos
ss.setdefault("eq_vcpu", 2)


def puede_configurar() -> bool:
    return AC.puede(ss.get("rol"), "configurar")


def es_admin() -> bool:
    return AC.puede(ss.get("rol"), "configurar_capacidad")


def fmt(x, dec=1, suf=""):
    return R.fmt_num(x, dec, suf)


def tabla(df, **kw):
    """st.dataframe con formato chileno (coma decimal, punto de miles, fechas dd/mm/aaaa)."""
    estilo = kw.pop("estilo", None)
    dec, sin = kw.pop("decimales", None), kw.pop("sin_miles", ())
    sty = R.formato_cl(R.vacios_como_texto(df, dec, sin), decimales=dec, sin_miles=sin)
    if estilo:
        sty = estilo(sty)
    kw.setdefault("width", "stretch")
    kw.setdefault("hide_index", True)
    return st.dataframe(sty, **kw)


def nombre_archivo(*partes) -> str:
    base = "_".join(str(p) for p in partes if p)
    return re.sub(r"[^A-Za-z0-9_-]+", "_", R._sin_tildes(base)).strip("_")[:90]


def grafico(fig, archivo: str, **kw):
    """Todos los gráficos: coma decimal, fechas dd/mm/aaaa y nombre claro al descargar como PNG."""
    INF.ajustar_figura(fig)
    st.plotly_chart(fig, width="stretch", config=INF.config_grafico(archivo), **kw)


# ---------------------------------------------------------------------------
# Configuración oficial: los controles NO guardan al moverlos. Los cambios quedan pendientes en la sesión y
# se guardan todos juntos con «💾 Guardar configuración» (una sola entrada en la bitácora).
# ---------------------------------------------------------------------------
CFG_WIDGET = {"corte_linea_base": "cfg_corte", "margen_pct": "cfg_margen", "limite_sulfato_et0f": "cfg_limite",
              **{f"u_{k}": f"cfg_u_{k}" for k in R.UMBRALES},
              "capacidad_mb": "cfg_capacidad_mb", "cap_alerta_pct": "cfg_cap_alerta_pct",
              "cap_critico_pct": "cfg_cap_critico_pct"}


def valor_widget(clave: str, valor):
    """Valor guardado -> valor del control (el margen es un slider de enteros 0–50)."""
    if clave == "margen_pct":
        return int(min(max(round(valor), 0), 50))
    if R.CONFIG_DEFECTO[clave][1] == "fecha":
        return valor
    return float(valor)


def claves_permitidas() -> set:
    if es_admin():
        return set(CFG_WIDGET)
    if puede_configurar():
        return set(CFG_WIDGET) - set(R.CLAVES_CAPACIDAD)
    return set()


def cambios_locales() -> dict:
    """{clave: (guardado, nuevo)} de los controles que este usuario cambió y aún no guarda."""
    base = ss.get("cfg_base", {})
    propuesta = {k: ss[w] for k, w in CFG_WIDGET.items() if k in claves_permitidas() and w in ss and k in base}
    return R.cambios_config(base, propuesta)


def guardar_configuracion():
    dif = cambios_locales()
    if not dif or not puede_configurar():
        return
    try:
        n = A.guardar_config(con, {k: nuevo for k, (_, nuevo) in dif.items()}, ss["usuario"], ss["rol"])
    except ValueError as e:
        ss["cfg_error"] = str(e)
    else:
        ss["msg"] = f"Configuración guardada: {n} cambio(s) en una entrada de la bitácora."


def descartar_configuracion():
    for k, w in CFG_WIDGET.items():
        if k in ss.get("cfg_base", {}):
            ss[w] = ss["cfg_base"][k]


def restablecer_cfg(claves):
    """Pone en los controles los valores por defecto oficiales; quedan pendientes hasta «Guardar configuración»."""
    for k in claves:
        if k in claves_permitidas():
            ss[CFG_WIDGET[k]] = valor_widget(k, R.CONFIG_DEFECTO[k][0])
    ss["msg"] = "Valores por defecto cargados en los controles: presione «💾 Guardar configuración» para aplicarlos."


def aviso_pendientes(claves, clave_boton: str):
    """Aviso y botón Guardar dentro de una sección, si alguno de sus controles tiene cambios sin guardar."""
    dif = {k: v for k, v in cambios_locales().items() if k in claves}
    if dif:
        st.warning("⚠️ Cambios sin guardar en esta sección: "
                   + "; ".join(f"{R.CONFIG_DEFECTO[k][2]}: {R.texto_config(k, a)} → {R.texto_config(k, b)}"
                               for k, (a, b) in dif.items())
                   + ". Los cálculos siguen usando la configuración guardada.")
        st.button("💾 Guardar configuración", type="primary", key=clave_boton, on_click=guardar_configuracion)


def corregir_valor(id_registro: int):
    """Callback del botón Corregir: toma el nuevo valor y el motivo del estado de los widgets."""
    nv = ss.get(f"corr_nv_{id_registro}")
    motivo = (ss.get("corr_motivo") or "").strip()
    if not AC.puede(ss.get("rol"), "cargar_datos") or not motivo:
        return
    try:
        A.actualizar_valor(con, int(id_registro), float(nv), ss["usuario"], ss["rol"], motivo)
    except ValueError as e:
        ss["corr_error"] = str(e)
    else:
        ss["corr_motivo"] = ""
        ss["msg"] = f"Registro {int(id_registro)} corregido."


def restablecer_puntajes():
    if not puede_configurar():
        return
    ss["ajustes"] = {}
    for _k in [k for k in list(ss.keys()) if re.fullmatch(r"[med]_[TR]\d+", str(k))]:
        del ss[_k]


# Configuración oficial vigente (compartida por todos los usuarios y sesiones). Los cálculos usan SIEMPRE
# la configuración guardada, no los cambios pendientes.
cfg = A.leer_config(con)
CORTE = cfg["corte_linea_base"]
MARGEN = cfg["margen_pct"]
LIMITE = cfg["limite_sulfato_et0f"]
# Sincronización de los controles (antes de dibujarlos): un control que este usuario no cambió (o que su rol no
# puede cambiar) muestra el valor guardado, así se ve lo que otro usuario guardó en otra sesión; uno con un cambio
# pendiente conserva el valor del usuario hasta que lo guarde o lo descarte.
_base_previa = ss.get("cfg_base", {})
for _k, _w in CFG_WIDGET.items():
    _guardado = valor_widget(_k, cfg[_k])
    _sin_cambio_local = (_w not in ss or _k not in _base_previa
                         or R.config_a_texto(_k, ss[_w]) == R.config_a_texto(_k, _base_previa[_k]))
    if _sin_cambio_local or _k not in claves_permitidas():
        ss[_w] = _guardado
ss["cfg_base"] = {k: valor_widget(k, cfg[k]) for k in CFG_WIDGET}


@st.dialog("Restablecer equipos iniciales")
def confirmar_restablecer_equipos():
    st.write("Se reemplazará la tabla de equipos por los **equipos iniciales**: 3 notebooks de 30 W y 1 router de "
             "10 W, 8 h/día y 22 días/mes (211,2 kWh/año, 4 equipos). Los equipos actuales se perderán; el cambio "
             "queda en la bitácora.")
    c1, c2 = st.columns(2)
    if c1.button("Sí, restablecer", type="primary", width="stretch"):
        if puede_configurar():
            cambio = A.restablecer_equipos(con, ss["usuario"], ss["rol"])
            ss["msg"] = ("Equipos iniciales restablecidos (queda en la bitácora)." if cambio
                         else "La tabla ya tenía los equipos iniciales: no hubo cambios.")
            ss["eq_n"] += 1
        st.rerun()
    if c2.button("Cancelar", width="stretch"):
        st.rerun()


@st.dialog("Instrucciones de uso", width="large")
def instrucciones():
    st.markdown(f"""
La plataforma hace el **seguimiento y control** de las variables ambientales del tranque de relaves El Torito
(faena El Soldado, Nogales): **pH, conductividad eléctrica y sulfato** en cuatro puntos de monitoreo, y calcula la
**matriz de impactos ambientales** con los datos ingresados.

#### 1. Antes de empezar
- **Ingreso**: escriba su **usuario** (no distingue mayúsculas) y su **contraseña**. El rol viene de su cuenta y no se
  puede cambiar dentro de la aplicación. Tras {AC.MAX_INTENTOS} intentos fallidos seguidos el usuario queda bloqueado
  {AC.BLOQUEO_SEG // 60} minutos, y tras {AC.INACTIVIDAD_SEG // 60} minutos sin actividad se vuelve a pedir el ingreso.
  Su nombre, usuario y rol se ven en la barra lateral, con el botón **Cerrar sesión**. Cada acción queda en la
  bitácora con su usuario (también los ingresos, cierres e intentos fallidos).
- Las cuentas las crea el administrador de la plataforma (en los Secrets de Streamlit; ver README).
- **Línea base con datos hasta** (fecha oficial: {R.fmt_fecha(R.CORTE_OFICIAL, hora=False)}) y **margen de tolerancia**
  son parte de la **configuración oficial**, guardada en la base y compartida por todos los usuarios, junto con el
  límite de sulfato, los umbrales de la matriz y la capacidad de la base. Solo el Encargado ambiental y el
  Administrador pueden cambiarla (la capacidad, solo el Administrador). Los controles **no guardan al moverlos**:
  aparece un aviso de cambios sin guardar y se aplican todos juntos con **💾 Guardar configuración**, que deja
  una entrada en la bitácora (quién, cuándo, valor anterior → nuevo). *Restablecer* carga los valores oficiales.
- Los números se muestran con **coma decimal y punto de miles** (1.234,5) y las fechas como dd/mm/aaaa.

#### 2. Ingresar datos (pestaña *Datos de ingreso*)
- **Archivos**: uno o varios CSV o Excel a la vez, con las columnas `fecha, punto, parametro, valor, unidad`
  (opcionales: `calificador, grupo, fuente`). Puntos: {", ".join(R.PUNTOS)}. Descargue la plantilla para ver el
  formato. Se aceptan la coma decimal y las fechas dd/mm/aaaa. Antes de guardar se muestra qué registros son
  válidos y por qué se rechaza el resto.
- **Campaña**: elija punto, fecha y hora, y anote en la tabla los valores medidos. La unidad se asigna sola.
- **Corregir un valor**: busque el registro, revise su ficha e indique el nuevo valor y el motivo.
- Cada carga (archivo o campaña) queda registrada en la pestaña *Base de datos* con el tamaño antes y después.

#### 3. Revisar resultados
- **Dashboard**: el filtro de **puntos** (arriba) se aplica a tres subpestañas; cada punto tiene su color fijo y cada
  gráfico lleva como título la pregunta que responde y una nota de cómo leerlo. Solo se grafican datos válidos (X = simulado).
  - *Evolución*: evolución por punto y parámetro, con el rango histórico y el límite de sulfato en ET-0F, y la tabla
    de tendencias.
  - *Comparación*: **¿Suben juntos el sulfato y la conductividad?** (dispersión por punto con su línea de tendencia y
    el coeficiente r; correlación no implica causa) · **¿Qué punto está peor?** (cajas de pH, conductividad o sulfato
    con los datos reales hasta el corte y las mediciones posteriores marcadas) · **¿Estamos muestreando lo que
    deberíamos?** (mapa de calor mes × punto con el n.º de mediciones; los meses sin datos en rosado).
  - *Gestión*: **¿Qué tan cerca está ET-0F del límite?** (medidor con el último sulfato como % del límite; verde,
    amarillo y rojo con los cortes T3/T4 de la matriz) · **¿Estamos gestionando las alertas?** (alertas por mes del
    dato y tipo, cuántas están cerradas y el estado actual del ciclo).
  - **⬇️ Descargar dashboard (HTML)**: un solo archivo con los KPIs y **todos** los gráficos de las tres
    subpestañas, que se abre sin internet y se imprime a PDF (hoja horizontal) sin cortar los gráficos.
- **Calidad de datos (K1)**: registros válidos, inválidos y anómalos, y meses sin mediciones.
- **Alertas**: 🟡 *Revisión* (fuera del rango histórico; **no es incumplimiento**) · 🔴 *Posible superación
  normativa* (sulfato > {R.fmt_num(LIMITE)} mg/L en ET-0F, RCA N.º 02/2020) · ⚪ *Calidad del dato* · 🟣 *Capacidad
  de la base*. Cada alerta muestra el **rango aceptado** y el **desvío**, y sigue el ciclo
  Abierta → Revisada → Acción registrada → Cerrada (con verificación).
- **Matriz ambiental**: P = M + E + D. La magnitud M de T1–T4 y de la plataforma se calcula con los datos; los
  **equipos de la plataforma** se registran uno por uno en una tabla editable (Ecuación 1 por equipo:
  kWh/año = cantidad · potencia · horas/día · días/mes · 12 / 1000) y se guardan con *Guardar equipos*;
  *Restablecer equipos iniciales* (con confirmación) vuelve a 3 notebooks y 1 router.
- **Indicadores** (K1–K19) y la tabla **Rangos de alerta vigentes** (pestaña Alertas).
- **Base de datos**: % de uso de la capacidad contratada (🟢 Estable < 70 %, 🟡 Alerta 70–90 %, 🔴 Crítico > 90 %),
  crecimiento por carga, proyección de llenado y registro de cada carga. Si el uso entra en Alerta o Crítico se
  emite una alerta «Capacidad de la base».
- **Informe de salida** (Excel y HTML imprimible a PDF).

#### 4. Roles
| Rol | Puede |
|---|---|
| Operador | Cargar archivos, ingresar campañas y corregir datos. Ve las alertas y la configuración, sin gestionarlas ni cambiarlas |
| Encargado ambiental | Revisar, registrar acciones y cerrar alertas; cambiar y guardar margen, línea base, límite, umbrales, puntajes y equipos. No carga ni corrige datos |
| Administrador | Todo lo anterior, incluida la carga de datos, y la capacidad y los rangos de uso de la base de datos |

El rol se verifica en el servidor en cada acción: no basta con ocultar botones.

**Modo oscuro**: menú ⋮ (arriba a la derecha) → *Settings* → *Light*, *Dark* o *System*.
""")
    st.caption("Alcance: datos históricos reales del seguimiento ambiental (marzo 2021 – septiembre 2022). La "
               "plataforma apoya el seguimiento, pero no evalúa oficialmente el cumplimiento normativo.")
    st.divider()
    st.caption("  \n".join(R.lineas_autores()))


# ---------------------------------------------------------------------------
# Pantalla de ingreso: sin sesión no se muestra ningún dato
# ---------------------------------------------------------------------------
def _minutos(seg: float) -> int:
    return max(1, int(-(-seg // 60)))


def pantalla_ingreso():
    st.title("Monitoreo ambiental · Tranque El Torito")
    st.caption("Prototipo académico de monitoreo ambiental")
    if not CUENTAS:
        st.error("**No hay cuentas de usuario configuradas**, por lo que la plataforma no puede abrirse.\n\n"
                 "- **En su computador**: copie `.streamlit/secrets.toml.ejemplo` como `.streamlit/secrets.toml` "
                 "(trae tres cuentas de demostración) y vuelva a cargar la página.\n"
                 "- **En Streamlit Cloud**: pegue las cuentas en *Settings → Secrets*.\n"
                 "- Para crear una cuenta: `py crear_usuario.py` (ver README).")
        if ERRORES_CUENTAS:
            st.warning("Cuentas con errores en los Secrets:\n\n" + "\n".join(f"- {e}" for e in ERRORES_CUENTAS))
        st.stop()
    if ERRORES_CUENTAS:
        st.warning(f"{len(ERRORES_CUENTAS)} problema(s) en las cuentas de los Secrets: esas cuentas no pueden "
                   "ingresar. El administrador debe revisarlas.")
    _, centro, _ = st.columns([1, 1.4, 1])
    with centro:
        if ss.get("aviso_ingreso"):
            st.info(ss.pop("aviso_ingreso"))
        with st.form("ingreso", clear_on_submit=True):
            st.markdown("#### Ingreso")
            usuario_in = st.text_input("Usuario", key="ingreso_usuario", autocomplete="username")
            clave_in = st.text_input("Contraseña", type="password", key="ingreso_clave",
                                     autocomplete="current-password")
            enviar = st.form_submit_button("Ingresar", type="primary", width="stretch")
        if st.button("📖 Instrucciones de uso", width="stretch", key="instrucciones_ingreso"):
            instrucciones()
        if enviar:
            control = control_intentos()
            intentado = AC.normalizar_usuario(usuario_in) or "(vacío)"
            resultado, cuenta = AC.autenticar(CUENTAS, usuario_in, clave_in, control)
            if resultado == "ok":
                ss.clear()
                ss["cuenta"] = {k: cuenta[k] for k in ("usuario", "nombre", "rol")}
                ss["ultima_actividad"] = reloj.time()
                A.registrar(con, cuenta["usuario"], cuenta["rol"], "Inicio de sesión", f"Ingreso de {cuenta['nombre']}")
                st.rerun()
            A.registrar(con, "—", "—", "Intento fallido", f"Usuario intentado: «{intentado}»"
                        + (" (usuario bloqueado)" if resultado == "bloqueado" else ""))
            if resultado == "bloqueado_ahora":
                A.registrar(con, "—", "—", "Bloqueo por intentos fallidos",
                            f"Usuario «{intentado}» bloqueado {AC.BLOQUEO_SEG // 60} minutos tras "
                            f"{AC.MAX_INTENTOS} intentos fallidos")
            if resultado in ("bloqueado", "bloqueado_ahora"):
                st.error(f"Por seguridad, el usuario quedó bloqueado tras {AC.MAX_INTENTOS} intentos fallidos. "
                         f"Intente nuevamente en {_minutos(control.segundos_bloqueo(intentado))} minuto(s).")
            else:
                st.error("Usuario o contraseña incorrectos.")
    st.caption("Datos históricos reales (mar 2021 – sep 2022). No es un diagnóstico actual del tranque.")
    st.divider()
    st.caption("Autores: " + ", ".join(R.AUTORES["autores"]) + "  \n" + R.pie_sitio())


if not ss.get("cuenta"):
    pantalla_ingreso()
    st.stop()

# ---------------------------------------------------------------------------
# Barra lateral
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### 💧 Monitoreo El Torito")
    with st.container(border=True):
        st.markdown(f"👤 **{ss['cuenta']['nombre']}**")
        st.caption(f"Usuario: {ss['usuario']} · Rol: **{ss['rol']}**")
        st.button("Cerrar sesión", width="stretch", on_click=cerrar_sesion, key="cerrar_sesion")
    if st.button("📖 Instrucciones de uso", width="stretch"):
        instrucciones()
    st.divider()
    st.markdown("**Parámetros de las alertas** (configuración oficial)")
    if puede_configurar():
        st.date_input("Línea base con datos hasta", key="cfg_corte", format="DD/MM/YYYY",
                      help="Se calcula el rango histórico con los datos reales hasta esta fecha y se evalúan las "
                           f"mediciones posteriores. Fecha oficial: {R.fmt_fecha(R.CORTE_OFICIAL, hora=False)}.")
        st.slider("Margen de tolerancia sobre el rango (%)", 0, 50, key="cfg_margen",
                  help="Amplía el rango histórico en este porcentaje de su ancho para evitar alertas por "
                       "variaciones pequeñas.")
        st.button("Restablecer línea base y margen", width="stretch", on_click=restablecer_cfg,
                  args=(["corte_linea_base", "margen_pct"],),
                  help=f"Carga los valores oficiales ({R.fmt_fecha(R.CORTE_OFICIAL, hora=False)} y 10 %); "
                       "luego hay que guardar.")
        pendientes = cambios_locales()
        if pendientes:
            st.warning(f"⚠️ {len(pendientes)} cambio(s) de configuración sin guardar:\n\n"
                       + "\n".join(f"- {R.CONFIG_DEFECTO[k][2]}: {R.texto_config(k, a)} → {R.texto_config(k, b)}"
                                    for k, (a, b) in pendientes.items()))
        st.button("💾 Guardar configuración", type="primary", width="stretch", disabled=not pendientes,
                  on_click=guardar_configuracion, key="cfg_guardar_lateral",
                  help="Guarda juntos todos los cambios de configuración (barra lateral, alertas, umbrales y "
                       "capacidad) y deja una sola entrada en la bitácora.")
        st.button("Descartar cambios", width="stretch", disabled=not pendientes, on_click=descartar_configuracion)
    else:
        st.caption(f"Línea base con datos hasta **{pd.Timestamp(CORTE):%d/%m/%Y}** · Margen de tolerancia "
                   f"**{R.fmt_num(MARGEN)} %**")
        st.caption("🔒 Solo el Encargado ambiental o el Administrador pueden cambiar la configuración oficial.")
    if ss.get("cfg_error"):
        st.error("No se guardó la configuración: " + ss.pop("cfg_error"))
    st.divider()
    st.caption("Datos históricos reales (mar 2021 – sep 2022). No es un diagnóstico actual del tranque. "
               "Una alerta indica revisión, no incumplimiento.")


# ---------------------------------------------------------------------------
# Cálculos comunes
# ---------------------------------------------------------------------------
registros = A.leer_registros(con)
dv = R.validar(registros)

# Capacidad de la base (cambio 2)
MB_USADOS = A.tamano_mb(con)
CAPACIDAD = cfg["capacidad_mb"]
USO_PCT = R.uso_pct(MB_USADOS, CAPACIDAD)
NIVEL_USO, _, _ = R.rango_uso(USO_PCT, cfg["cap_alerta_pct"], cfg["cap_critico_pct"])

alertas_calc = pd.concat([R.generar_alertas(dv, CORTE, MARGEN, LIMITE),
                          R.alerta_capacidad(MB_USADOS, CAPACIDAD, cfg["cap_alerta_pct"], cfg["cap_critico_pct"])],
                         ignore_index=True)
A.sincronizar_alertas(con, alertas_calc)
todas = A.leer_alertas(con)
vigentes = todas[todas["id"].isin(alertas_calc["id"])].copy()
k2, k3 = R.k2_k3(vigentes)
base = R.linea_base(dv, CORTE)
rangos = R.rangos_vigentes(base, MARGEN, LIMITE)
AVISO_BASE_VACIA = (f"No hay datos reales hasta el {pd.Timestamp(CORTE):%d/%m/%Y}: la línea base está vacía y "
                    "no se pueden emitir alertas de Revisión. Elija una fecha de corte posterior (los datos reales "
                    "comienzan en marzo de 2021).")
if base.empty:
    st.sidebar.warning(AVISO_BASE_VACIA)

# Equipos de la plataforma (cambio 1)
equipos = A.leer_equipos(con)
equipos_kwh = R.energia_por_equipo(equipos)
kwh = R.kwh_anual_equipos(equipos)
n_equipos = R.n_equipos_activos(equipos)

umbrales = R.umbrales_de_config(cfg)
variables = R.variables_desde_datos(dv)
variables.update(kwh_anual=kwh, n_equipos=n_equipos, vcpu=ss["eq_vcpu"])
mt, mp = R.calcular_matriz(variables, umbrales, ss["ajustes"], LIMITE)


ORDEN_MATRIZ = ["ID", "Impacto", "M", "E", "D", "P = M+E+D", "Prioridad", "Significativo", "P' = 2M+E+D",
                "Prioridad P'", "Origen de M", "N.º RCA", "Signo", "Componente", "Aspecto", "Actividad"]


def estilo_matriz(df):
    df = df[[c for c in ORDEN_MATRIZ if c in df.columns]]
    return R.formato_cl(df).map(lambda v: COLOR_PRIORIDAD.get(v, ""), subset=["Prioridad", "Prioridad P'"])


def tabla_equipos_salida() -> pd.DataFrame:
    """Equipos con su aporte (Ecuación 1) y una fila de total."""
    e = equipos_kwh.rename(columns={"id": "ID", "nombre": "Equipo", "tipo": "Tipo", "cantidad": "Cantidad",
                                    "potencia_w": "Potencia (W)", "horas_dia": "Horas/día", "dias_mes": "Días/mes",
                                    "activo": "Activo", "kwh_anual": "kWh/año", "aporte_pct": "Aporte (%)"})
    e["Activo"] = e["Activo"].map({True: "Sí", False: "No"})
    total = pd.DataFrame([{"ID": float("nan"), "Equipo": "TOTAL equipos activos", "Tipo": "", "Activo": "",
                           "Cantidad": n_equipos, "kWh/año": kwh, "Aporte (%)": 100.0 if kwh > 0 else 0.0}])
    t = pd.concat([e, total], ignore_index=True)
    for c in ("Potencia (W)", "Horas/día", "Días/mes", "Cantidad", "kWh/año", "Aporte (%)"):
        t[c] = pd.to_numeric(t[c], errors="coerce")
    return t


def tabla_kpi():
    fuera = vigentes[vigentes["tipo"] == "Revisión"].groupby("parametro").size()
    n_sup = int((vigentes["tipo"] == "Posible superación normativa").sum())
    filas = [
        ("K1", "A", "Porcentaje de datos válidos", fmt(R.k1(dv), 1, " %"), "≥ 99 %", "Calculado", R.k1(dv)),
        ("K2", "A", "Tiempo de respuesta a alertas (h, emisión → acción)", fmt(k2, 2, " h"), "Revisión ≤ 24 h; acción ≤ 5 días hábiles", "Calculado con las alertas registradas", k2),
        ("K3", "A", "Alertas cerradas con verificación / emitidas", fmt(k3, 1, " %"), "100 % en ≤ 15 días hábiles", "Calculado con las alertas registradas", k3),
        ("K4", "B", "Consumo eléctrico local (Ecuación 1 por equipo, equipos activos)", fmt(kwh, 1, " kWh/año"), "Medición del primer mes", f"Estimado con {len(equipos)} equipo(s) registrados en la tabla de equipos", kwh),
        ("K5", "B", "Energía y agua atribuibles en la nube", "Dato del proveedor", "Sin referencia", "Propuesto (dato faltante ≠ cero)", None),
        ("K6", "B", "Equipos adquiridos (activos)", f"{n_equipos} equipos: {R.resumen_equipos(equipos)}", "3 notebooks y 1 router", "Tabla de equipos (variable de ingreso)", n_equipos),
        ("K7", "B", "Equipos reutilizados o entregados a gestor / retirados", "Al cierre", "100 %", "Propuesto", None),
        ("K8", "B", "Baterías entregadas a gestor / retiradas", "Al cierre", "100 %", "Propuesto", None),
        ("K9", "C", "pH fuera del rango histórico (alertas vigentes)", str(int(fuera.get("pH", 0))), "Rango histórico del punto", "Calculado", int(fuera.get("pH", 0))),
        ("K10", "C", "Conductividad fuera del rango histórico (alertas vigentes)", str(int(fuera.get("Conductividad", 0))), "Rango histórico del punto", "Calculado", int(fuera.get("Conductividad", 0))),
        ("K11", "C", f"Sulfato fuera de rango o sobre {R.fmt_num(LIMITE)} mg/L en ET-0F (alertas vigentes)",
         str(int(fuera.get("Sulfato", 0)) + n_sup), f"Rango histórico; ET-0F {R.fmt_num(LIMITE)} mg/L", "Calculado",
         int(fuera.get("Sulfato", 0)) + n_sup),
        ("K12", "C", "Muestras de relave no generadoras de ácido (NAG 2018)", "6 de 6 (100 %)", "Se informa por método", "Dato del informe (Anexo 24 Adenda)", 100.0),
        ("K13", "B", "Residuos de embalaje y papel", "Pesaje", "Papel mínimo", "Propuesto", None),
        ("K14–K19", "D", "Seguimiento del titular (aves, superficie, flora, fauna, peces, gestión de riesgo)", "Fuera de la plataforma", "Ver informe, Tabla 25", "Propuesto", None),
    ]
    return pd.DataFrame(filas, columns=["KPI", "Grupo", "Indicador", "Valor actual", "Referencia", "Estado",
                                        "Valor (número)"])


# ---------------------------------------------------------------------------
# Encabezado con tarjetas de KPI
# ---------------------------------------------------------------------------
st.title("Monitoreo ambiental · Tranque El Torito")
st.caption(f"Usuario: {ss['usuario']} · Rol: {ss['rol']} · Línea base hasta {pd.Timestamp(CORTE):%d/%m/%Y} "
           f"· Margen {R.fmt_num(MARGEN)} % · Límite ET-0F {R.fmt_num(LIMITE)} mg/L")
if ss.get("msg"):
    # st.toast no ocupa lugar antes de las pestañas: así no se recrean ni saltan a la primera
    st.toast(ss.pop("msg"))

n_sin_cerrar = int((vigentes["estado"] != "Cerrada").sum())
n_superacion = int((vigentes["tipo"] == "Posible superación normativa").sum())
KPIS = [
    ("Registros", fmt(len(dv), 0), f"{int(registros['simulado'].sum())} simulados",
     "Total de registros de calidad de agua en la base (válidos e inválidos). Debajo, cuántos son simulados."),
    ("K1 · datos válidos", fmt(R.k1(dv), 1, " %"), "Meta ≥ 99 %",
     "K1 = registros válidos / registros cargados × 100. Inválido: campo vacío, copia repetida, unidad atípica, "
     "pH fuera de 0–14 o concentración negativa."),
    ("Alertas vigentes", fmt(len(vigentes), 0), f"{n_sin_cerrar} sin cerrar",
     "Alertas emitidas con la línea base, el margen y la capacidad actuales. Debajo, las que aún no se cierran."),
    ("Superación normativa", fmt(n_superacion, 0), f"Sulfato > {R.fmt_num(LIMITE)} mg/L en ET-0F",
     "Posibles superaciones del límite de sulfato en ET-0F (RCA N.º 02/2020). Requieren verificar la vigencia "
     "del límite y el calificador del dato."),
    ("K2 · respuesta", fmt(k2, 2, " h"), "Emisión → acción",
     "K2 = horas promedio entre la emisión de una alerta y el registro de su acción."),
    ("K3 · cerradas", fmt(k3, 1, " %"), "Con verificación",
     "K3 = alertas cerradas con verificación / alertas emitidas × 100."),
    ("K4 · consumo local (kWh/año)", fmt(kwh, 1), f"{n_equipos} equipos activos",
     "Ecuación 1 por equipo: Σ cantidad · potencia (W) · horas/día · días/mes · 12 / 1000, solo equipos activos."),
    ("Uso de la base", fmt(USO_PCT, 1, " %"), f"{NIVEL_USO} · {fmt(MB_USADOS, 2)} de {R.fmt_capacidad(CAPACIDAD)} MB",
     f"Tamaño de la base (page_count × page_size) / capacidad contratada. Estable < {R.fmt_num(cfg['cap_alerta_pct'])} %, "
     f"Alerta {R.fmt_num(cfg['cap_alerta_pct'])}–{R.fmt_num(cfg['cap_critico_pct'])} %, "
     f"Crítico > {R.fmt_num(cfg['cap_critico_pct'])} %."),
]
for fila_kpi in (KPIS[:4], KPIS[4:]):
    for col, (etq, val, sub, ayuda) in zip(st.columns(4), fila_kpi):
        col.metric(etq, val, sub, delta_color="off", delta_arrow="off", help=ayuda, border=True)

tabs = st.tabs(["📥 Datos de ingreso", "📈 Dashboard", "🧪 Calidad de datos", "🚨 Alertas",
                "🧮 Matriz ambiental", "📊 Indicadores", "💾 Base de datos", "📄 Informe de salida"])

# ---------------------------------------------------------------------------
# 1. Datos de ingreso
# ---------------------------------------------------------------------------
with tabs[0]:
    st.subheader("Datos de calidad de agua")
    puede_cargar = AC.puede(ss["rol"], "cargar_datos")
    if not puede_cargar:
        st.info("La carga de archivos y el ingreso de campañas corresponden al Operador o al Administrador.")
    else:
        col_a, col_b = st.columns([1, 1], gap="large")
        # ---------------- Carga de uno o varios archivos ----------------
        with col_a:
            st.markdown("**Cargar archivos (CSV o Excel, uno o varios a la vez)**")
            plantilla = pd.DataFrame([
                {"fecha": "2022-10-20 09:00", "punto": "ET-0F", "parametro": "Sulfato", "valor": 120, "unidad": "mg/L",
                 "calificador": "Igual", "fuente": "Campaña octubre"},
                {"fecha": "2022-10-20 09:00", "punto": "Pozo 8/A", "parametro": "pH", "valor": 7.5, "unidad": "unidad pH",
                 "calificador": "Igual", "fuente": "Campaña octubre"},
            ])
            st.download_button("Descargar plantilla CSV", plantilla.to_csv(index=False).encode("utf-8"),
                               "plantilla_carga.csv", "text/csv")
            archivos = st.file_uploader("Archivos", type=["csv", "xlsx"], accept_multiple_files=True,
                                        key=f"upl_{ss['upl_n']}")
            if archivos:
                resumen_carga, nuevos, chequeo = R.preparar_carga([(a.name, a.getvalue()) for a in archivos],
                                                                  registros)
                tabla(resumen_carga)
                for _, f in resumen_carga[resumen_carga["error"] != ""].iterrows():
                    st.error(f"{f['archivo']}: {f['error']}")
                for _, f in resumen_carga[(resumen_carga["error"] == "") & (resumen_carga["inválidos"] > 0)].iterrows():
                    st.warning(f"{f['archivo']}: {f['inválidos']} registro(s) inválido(s) — {f['observaciones']}. "
                               "Se guardan marcados como inválidos y no entran a los cálculos.")
                if nuevos:
                    n_nuevos = sum(len(d) for d in nuevos.values())
                    st.write(f"{len(nuevos)} archivo(s) válido(s) · {fmt(n_nuevos, 0)} registros leídos · "
                             f"{fmt(int((~chequeo['valido']).sum()), 0)} inválidos")
                    tabla(chequeo[["archivo", "fecha", "punto", "parametro", "valor", "unidad", "valido", "motivo"]],
                          height=240)
                    if st.button("Agregar a la base", type="primary") and puede_cargar:
                        for nombre, df in nuevos.items():
                            A.insertar_con_carga(con, df, ss["usuario"], f"Archivo: {nombre}", rol=ss["rol"])
                            A.registrar(con, ss["usuario"], ss["rol"], "Carga de archivo",
                                        f"{nombre}: {len(df)} registros")
                        ss["msg"] = (f"Se agregaron {fmt(n_nuevos, 0)} registros desde {len(nuevos)} archivo(s). "
                                     "La carga quedó registrada en la pestaña Base de datos.")
                        ss["upl_n"] += 1   # clave nueva: el cargador queda vacío y no se puede agregar dos veces
                        st.rerun()

        # ---------------- Ingreso de campaña ----------------
        with col_b:
            st.markdown("**Ingreso de campaña** (varios parámetros medidos en un mismo punto y momento)")
            catalogo = R.catalogo_parametros(registros)
            c1, c2 = st.columns(2)
            punto_c = c1.selectbox("Punto", R.PUNTOS, key="camp_punto")
            sim_c = c2.checkbox("Marcar como dato simulado", value=False, key="camp_sim")
            c3, c4 = st.columns(2)
            fecha_c = c3.date_input("Fecha", value=date.today(), key="camp_fecha", format="DD/MM/YYYY")
            hora_c = c4.time_input("Hora", value=time(10, 0), step=300, key="camp_hora")
            inicial = pd.DataFrame({"Parámetro": ["pH", "Conductividad", "Temperatura"], "Valor": ["", "", ""]})
            tabla_c = st.data_editor(
                inicial, key=f"camp_tabla_{ss['camp_n']}", num_rows="dynamic", hide_index=True, width="stretch",
                column_config={
                    "Parámetro": st.column_config.SelectboxColumn("Parámetro", options=list(catalogo["etiqueta"]),
                                                                  required=True, width="medium"),
                    "Valor": st.column_config.TextColumn("Valor", help="Se acepta coma decimal (7,5)."),
                })
            momento = datetime.combine(fecha_c, hora_c)
            nuevos_c = R.registros_campana(punto_c, momento, tabla_c, sim_c, catalogo)
            elegidos = [p for p in tabla_c["Parámetro"].dropna().unique() if p in set(catalogo["etiqueta"])]
            unidades = catalogo.set_index("etiqueta")["unidad"]
            if elegidos:
                st.caption("Unidad que se asigna: " + " · ".join(f"{p} → {unidades[p] or 'sin unidad'}"
                                                                 for p in elegidos))
            if ss.get("camp_resultado"):
                st.success(ss["camp_resultado"])
            if st.button("Guardar campaña", type="primary", disabled=nuevos_c.empty,
                         help="Se ignoran las filas sin valor.") and puede_cargar:
                chequeo_c = R.validar(pd.concat([registros[R.COLUMNAS], nuevos_c], ignore_index=True)).tail(len(nuevos_c))
                invalidos_c = int((~chequeo_c["valido"]).sum())
                A.insertar_con_carga(con, nuevos_c, ss["usuario"], f"Campaña: {punto_c}, {momento:%d/%m/%Y %H:%M}",
                                     rol=ss["rol"])
                A.registrar(con, ss["usuario"], ss["rol"], "Ingreso de campaña",
                            f"Campaña: {punto_c}, {momento:%d/%m/%Y %H:%M}, {len(nuevos_c)} parámetros "
                            f"({'simulado' if sim_c else 'real'})")
                ss["camp_resultado"] = (f"Campaña guardada en {punto_c} ({momento:%d/%m/%Y %H:%M}): "
                                        f"{len(nuevos_c)} registros guardados, {invalidos_c} inválidos.")
                ss["msg"] = ss["camp_resultado"]
                ss["camp_n"] += 1   # la tabla vuelve a su estado inicial
                st.rerun()

    st.divider()
    st.markdown("**Registros en la base**")
    f1, f2, f3 = st.columns(3)
    fp = f1.multiselect("Punto", R.PUNTOS, default=R.PUNTOS)
    solo_clave = f2.checkbox("Solo pH, conductividad y sulfato", value=True)
    solo_sim = f3.checkbox("Solo simulados", value=False)
    vista = dv[dv["punto"].isin(fp)]
    if solo_clave:
        vista = vista[vista["clave"].notna()]
    if solo_sim:
        vista = vista[vista["simulado"] == 1]
    vista = vista[["id", "fecha", "punto", "parametro", "valor", "unidad", "calificador", "fuente",
                   "simulado", "valido", "motivo"]].reset_index(drop=True)
    if puede_cargar:
        st.caption("Seleccione una fila (casilla a la izquierda) para cargarla en «Corregir un valor».")
        evento = tabla(vista, height=300, on_select="rerun", selection_mode="single-row", key="tabla_registros")
        filas_sel = list(evento.selection.rows) if evento is not None else []
        id_tabla = int(vista.iloc[filas_sel[0]]["id"]) if filas_sel else None
        if id_tabla is not None and id_tabla != ss.get("_id_tabla_previo"):
            ss["corr_modo"] = "Escribir el ID"   # aún no se dibujan esos widgets: se pueden fijar aquí
            ss["corr_id"] = id_tabla
        ss["_id_tabla_previo"] = id_tabla
    else:
        tabla(vista, height=300)

    # ---------------- Corregir un valor ----------------
    st.markdown("**Corregir un valor** (queda registrado en la bitácora)")
    if not puede_cargar:
        st.info("La corrección de datos corresponde al Operador o al Administrador.")
    else:
        with st.container(border=True):
            modo = st.radio("Elegir el registro", ["Escribir el ID", "Buscar por punto y parámetro"],
                            horizontal=True, key="corr_modo")
            if modo == "Escribir el ID":
                id_sel = int(st.number_input("ID del registro", min_value=1, step=1, key="corr_id"))
            else:
                b1, b2 = st.columns(2)
                p_pt = b1.selectbox("Punto", R.PUNTOS, key="corr_punto")
                params = sorted(dv.loc[dv["punto"] == p_pt, "parametro"].dropna().unique(),
                                key=lambda s: R._sin_tildes(str(s)).lower())
                p_par = b2.selectbox("Parámetro", params, key="corr_param")
                cand = dv[(dv["punto"] == p_pt) & (dv["parametro"] == p_par)].sort_values("fecha", ascending=False)
                ids_por_etiqueta = {
                    (f"ID {int(r.id)} · {R.fmt_fecha(r.fecha)} · {r.punto} · {r.parametro} · "
                     f"{R.fmt_num(r.valor)} {r.unidad}"): int(r.id)
                    for r in cand.itertuples()}
                etiqueta_sel = st.selectbox("Registro", list(ids_por_etiqueta), key="corr_lista")
                id_sel = ids_por_etiqueta.get(etiqueta_sel, 0)
            fila = dv[dv["id"] == id_sel]
            if ss.get("corr_error"):
                st.error(ss.pop("corr_error"))
            if fila.empty:
                st.warning(f"El registro {id_sel} no existe.")
                actual = None
            else:
                r = fila.iloc[0]
                actual = None if pd.isna(r["valor"]) else float(r["valor"])
                ficha = {
                    "ID": str(int(r["id"])),
                    "Fecha": R.fmt_fecha(r["fecha"]),
                    "Punto": r["punto"], "Parámetro": r["parametro"],
                    "Valor actual": "— (vacío o no numérico)" if actual is None else R.fmt_num(actual),
                    "Unidad": r["unidad"] or "—", "Calificador": r["calificador"], "Fuente": r["fuente"],
                    "Simulado": "Sí" if int(r["simulado"]) else "No",
                    "Válido": "Sí" if r["valido"] else "No",
                    "Motivo de invalidez": r["motivo"] or "—",
                }
                st.table(pd.DataFrame(list(ficha.items()), columns=["Campo", "Registro actual"]).set_index("Campo"))
            if actual is not None or not fila.empty:
                nv = st.number_input("Nuevo valor", value=actual if actual is not None else 0.0, format="%g",
                                     key=f"corr_nv_{id_sel}")
            else:
                nv = None
            motivo = st.text_input("Motivo de la corrección", key="corr_motivo",
                                   help="Obligatorio. Presione Enter después de escribirlo.")
            if not fila.empty:
                st.markdown(f"**{'—' if actual is None else R.fmt_num(actual)} → {R.fmt_num(nv)}**")
            iguales = actual is not None and nv is not None and float(nv) == actual
            if iguales:
                st.caption("El nuevo valor es igual al actual.")
            st.button("Corregir", type="primary", on_click=corregir_valor, args=(id_sel,),
                      disabled=fila.empty or iguales or not (motivo or "").strip())

# ---------------------------------------------------------------------------
# 2. Dashboard: filtro de puntos arriba y tres subpestañas (Evolución, Comparación, Gestión).
#    La preparación de los datos de cada gráfico está en reglas.py; aquí solo se dibuja.
# ---------------------------------------------------------------------------
COLOR_TIPO_ALERTA = {"Posible superación normativa": "#C0392B", "Revisión": "#E0A800",
                     "Calidad del dato": "#7B8DA0", R.TIPO_CAPACIDAD: "#8E44AD"}
COLOR_ESTADO = {"Abierta": "#C0392B", "Revisada": "#E0A800", "Acción registrada": "#2E86DE", "Cerrada": "#2E9E6B"}
COLOR_SIN_DATOS = "#F4B6B0"     # meses sin mediciones (rosado): distinto de toda la escala azul


def pregunta(titulo: str, nota: str):
    """Título del gráfico (la pregunta que responde) y nota breve de cómo leerlo."""
    st.markdown(f"#### {titulo}")
    st.caption(nota)


with tabs[1]:
    f_p, f_d = st.columns([3, 1], vertical_alignment="bottom")
    puntos_sel = f_p.multiselect("Puntos (se aplica a las tres subpestañas)", R.PUNTOS, default=R.PUNTOS,
                                 key="dash_puntos")
    zona_descarga = f_d.container()   # el botón se llena al final, cuando ya están todos los gráficos
    hoy = datetime.now().strftime("%Y%m%d")
    sufijo_puntos = "_".join(puntos_sel) if len(puntos_sel) < 4 else "4_puntos"
    secciones = {"Evolución": [], "Comparación": [], "Gestión": []}   # para el HTML descargable
    sub = st.tabs(list(secciones))

    # ======================= a) Evolución =======================
    with sub[0]:
        st.subheader("Evolución de las variables")
        d2, d3 = st.columns([1, 1])
        otros = R.otros_parametros(dv)
        opciones_param = R.CLAVES + ([SEPARADOR_OTROS] + otros if otros else [])
        param_sel = d2.selectbox("Parámetro", opciones_param, index=2, key="dash_param",
                                 help="pH, Conductividad y Sulfato generan alertas. Los demás se muestran solo para consulta.")
        log = d3.checkbox("Escala logarítmica", value=(param_sel == "Sulfato"))
        serie = R.serie_clave(dv)
        serie = serie[(serie["clave"] == param_sel) & (serie["punto"].isin(puntos_sel))].copy()
        serie["origen"] = serie["simulado"].map({0: "Real", 1: "Simulado"})
        archivo_png = nombre_archivo("dashboard", param_sel, sufijo_puntos, hoy)
        titulo_evol = f"¿Cómo evoluciona {param_sel} en cada punto?"
        if param_sel == SEPARADOR_OTROS:
            st.info("Elija uno de los parámetros que aparecen debajo de este título en la lista.")
        elif param_sel not in R.CLAVES:
            # ---- Otros parámetros: solo visualización (sin bandas, límites ni alertas) ----
            s_otro = R.serie_parametro(dv, param_sel, puntos_sel)
            if s_otro.empty:
                st.warning(f"No hay datos válidos de {param_sel} en los puntos elegidos.")
                secciones["Evolución"].append({"titulo": titulo_evol, "mensaje":
                                               f"No hay datos válidos de {param_sel} en los puntos elegidos."})
            else:
                unidad = R.unidad_predominante(dv, param_sel)
                fig = go.Figure()
                for p in [x for x in R.PUNTOS if x in puntos_sel]:
                    g = s_otro[s_otro["punto"] == p]
                    q, b = g[~g["bajo_limite"]], g[g["bajo_limite"]]
                    if len(q):
                        fig.add_trace(go.Scatter(
                            x=q["fecha"], y=q["valor"], mode="lines+markers", name=p, legendgroup=p,
                            line=dict(color=R.COLOR_PUNTO[p]),
                            marker=dict(color=R.COLOR_PUNTO[p], size=7,
                                        symbol=["x" if v else "circle" for v in q["simulado"]]),
                            hovertemplate=f"{p}<br>%{{x|%d/%m/%Y}}<br>%{{y}} {unidad}<extra></extra>"))
                    if len(b):
                        fig.add_trace(go.Scatter(
                            x=b["fecha"], y=b["valor"], mode="markers", name=f"{p} · bajo límite", legendgroup=p,
                            showlegend=not len(q),
                            marker=dict(symbol="triangle-down-open", size=11, color=R.COLOR_PUNTO[p], line=dict(width=2)),
                            hovertemplate=(f"{p}<br>%{{x|%d/%m/%Y}}<br>&lt; %{{y}} {unidad} "
                                           "(bajo límite de detección)<extra></extra>")))
                if s_otro["bajo_limite"].any():
                    # entrada de leyenda neutra que explica el símbolo
                    fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name="bajo límite de detección",
                                             marker=dict(symbol="triangle-down-open", size=11, color=GRIS_REFERENCIA,
                                                         line=dict(width=2))))
                fig.update_layout(height=460, legend_title_text="", margin=dict(t=30),
                                  xaxis_title="Fecha", yaxis_title=f"{param_sel} ({unidad})" if unidad else param_sel)
                if log:
                    fig.update_yaxes(type="log")
                grafico(fig, archivo_png)
                nota_otro = ("▽ = medición bajo el límite de detección («Menor a»): se grafica el valor del límite. "
                             "Las X son datos simulados.")
                st.info("Este parámetro no genera alertas en el prototipo; se muestra solo para consulta.")
                st.caption(nota_otro)
                secciones["Evolución"].append({"titulo": titulo_evol, "fig": fig, "archivo": archivo_png,
                                               "nota": "Parámetro solo de consulta (no genera alertas). " + nota_otro})
        elif serie.empty:
            st.info("No hay datos para la selección.")
            secciones["Evolución"].append({"titulo": titulo_evol, "mensaje": "No hay datos para la selección."})
        else:
            fig = px.line(serie, x="fecha", y="valor", color="punto", markers=True, log_y=log,
                          symbol="origen", symbol_map={"Real": "circle", "Simulado": "x"},
                          labels={"valor": f"{param_sel} ({R.UNIDAD_CLAVE[param_sel]})", "fecha": "Fecha",
                                  "punto": "Punto", "origen": "Origen"},
                          category_orders={"punto": R.PUNTOS}, color_discrete_map=R.COLOR_PUNTO)
            fig.add_vline(x=pd.Timestamp(CORTE), line_dash="dot", line_color=GRIS_REFERENCIA)
            fig.add_annotation(x=pd.Timestamp(CORTE), y=1.02, yref="paper", text="corte línea base",
                               showarrow=False, font=dict(size=11, color=GRIS_REFERENCIA))
            x0, x1 = serie["fecha"].min(), serie["fecha"].max()
            # Las líneas de referencia se dibujan como trazos (no como formas) para que funcionen en escala log
            if param_sel == "Sulfato" and "ET-0F" in puntos_sel:
                fig.add_trace(go.Scatter(x=[x0, x1], y=[LIMITE] * 2, mode="lines",
                                         line=dict(color="#c0392b", dash="dash"),
                                         name=f"Límite RCA ET-0F ({R.fmt_num(LIMITE)} mg/L)"))
            if len(puntos_sel) == 1:
                b = base[(base["punto"] == puntos_sel[0]) & (base["clave"] == param_sel)]
                if not b.empty:
                    lo, hi = b["minimo"].iat[0], b["maximo"].iat[0]
                    fig.add_trace(go.Scatter(x=[x0, x1, x1, x0, x0], y=[lo, lo, hi, hi, lo], fill="toself",
                                             fillcolor="rgba(46,134,222,0.12)", line=dict(width=0),
                                             name="Rango histórico (línea base)", hoverinfo="skip"))
            al = vigentes[(vigentes["parametro"] == param_sel) & (vigentes["punto"].isin(puntos_sel))]
            if not al.empty:
                fig.add_trace(go.Scatter(x=pd.to_datetime(al["fecha_dato"]), y=al["valor"], mode="markers",
                                         marker=dict(size=16, color="rgba(0,0,0,0)", line=dict(color="#c0392b", width=2)),
                                         name="Con alerta"))
            fig.update_layout(height=460, legend_title_text="", margin=dict(t=30))
            grafico(fig, archivo_png)
            nota_evol = ("Seleccione un solo punto para ver la banda del rango histórico. Los círculos rojos marcan "
                         "mediciones con alerta vigente; las X son datos simulados. Colores fijos por punto: "
                         + " · ".join(f"{p}" for p in R.PUNTOS) + ".")
            st.caption(nota_evol + " El ícono de cámara descarga el gráfico como PNG.")
            secciones["Evolución"].append({"titulo": titulo_evol, "fig": fig, "archivo": archivo_png,
                                           "nota": f"{R.UNIDAD_CLAVE[param_sel]} · puntos: {', '.join(puntos_sel)}. "
                                                   + nota_evol})

        titulo_tend = ("Tendencias del período (descriptivas: con 5 a 14 datos por punto no son "
                       "estadísticamente robustas)")
        st.markdown(f"**{titulo_tend}**")
        tend = R.tendencias(dv)
        tabla(tend, decimales={"pendiente_por_año": 2, "variación_primera_a_última_%": 1})

    # ======================= b) Comparación =======================
    with sub[1]:
        # ---- 2) Sulfato vs. conductividad ----
        t2 = "¿Suben juntos el sulfato y la conductividad?"
        n2 = ("Cada marca es un día en que se midieron sulfato y conductividad en el mismo punto (X = dato "
              "simulado). La línea punteada es la tendencia lineal de cada punto. r cerca de 1: suben juntos; cerca "
              "de −1: uno sube y el otro baja; cerca de 0: sin relación lineal. Correlación no implica causa.")
        pregunta(t2, n2)
        log_c = st.checkbox("Escala logarítmica", value=False, key="dash_log_corr")
        pares = R.pares_sulfato_conductividad(dv, puntos_sel)
        corr = R.correlacion_por_punto(pares)
        if pares.empty:
            st.info("No hay días con sulfato y conductividad medidos juntos en los puntos elegidos.")
            secciones["Comparación"].append({"titulo": t2, "nota": n2, "mensaje": "No hay días con sulfato y "
                                             "conductividad medidos juntos en los puntos elegidos."})
        else:
            fig2 = go.Figure()
            for c in corr.itertuples():
                g = pares[pares["punto"] == c.punto]
                color = R.COLOR_PUNTO[c.punto]
                fig2.add_trace(go.Scatter(
                    x=g["sulfato"], y=g["conductividad"], mode="markers", legendgroup=c.punto,
                    name=f"{c.punto} (r = {fmt(c.r, 2)}; n = {c.n})",
                    marker=dict(color=color, size=9, symbol=["x" if v else "circle" for v in g["simulado"]],
                                line=dict(width=1, color=color)),
                    customdata=g["dia"],
                    hovertemplate=(f"{c.punto}<br>%{{customdata|%d/%m/%Y}}<br>Sulfato %{{x:,.1f}} mg/L<br>"
                                   "Conductividad %{y:,.0f} uS/cm<extra></extra>")))
                xs, ys = R.puntos_recta(c.pendiente, c.intercepto, g["sulfato"].min(), g["sulfato"].max(), log=log_c)
                if len(xs):
                    fig2.add_trace(go.Scatter(x=xs, y=ys, mode="lines", legendgroup=c.punto, showlegend=False,
                                              line=dict(color=color, dash="dash", width=2), hoverinfo="skip"))
            fig2.update_layout(height=470, legend_title_text="", margin=dict(t=30),
                               xaxis_title="Sulfato (mg/L)", yaxis_title="Conductividad (uS/cm)")
            if log_c:
                fig2.update_xaxes(type="log")
                fig2.update_yaxes(type="log")
            archivo2 = nombre_archivo("sulfato_vs_conductividad", sufijo_puntos, hoy)
            grafico(fig2, archivo2)
            tabla_r = corr.assign(lectura=corr["r"].map(R.texto_correlacion))[
                ["punto", "n", "r", "lectura", "n_reales", "r_reales"]].rename(columns={
                    "punto": "Punto", "n": "Pares", "r": "r", "lectura": "Lectura de r",
                    "n_reales": "Pares reales", "r_reales": "r solo reales"})
            tabla(tabla_r, decimales={"r": 2, "r solo reales": 2})
            secciones["Comparación"].append({"titulo": t2, "nota": n2, "fig": fig2, "archivo": archivo2,
                                             "tablas": [("Coeficiente de correlación por punto",
                                                         tabla_r.round({"r": 2, "r solo reales": 2}))]})

        st.divider()
        # ---- 3) Diagrama de cajas por punto ----
        t3 = "¿Qué punto está peor?"
        param_caja = st.selectbox("Parámetro", R.CLAVES, index=2, key="dash_param_cajas")
        n3 = ("Cada caja resume los datos reales hasta el corte de la línea base: la línea central es la mediana, "
              "la caja contiene el 50 % central de los datos y los bigotes el resto (los puntos sueltos son valores "
              "atípicos). Las marcas con borde oscuro son las mediciones posteriores al corte (● real, X simulada). "
              + ("En sulfato y conductividad, más alto es peor; " if param_caja != "pH" else
                 "En pH, más bajo (más ácido) es peor; ")
              + "cada punto tiene un agua distinta, así que compare cada punto también con su propia caja.")
        pregunta(t3, n3)
        cajas = R.datos_cajas(dv, param_caja, CORTE, puntos_sel)
        unidad3 = R.UNIDAD_CLAVE[param_caja]
        if cajas.empty:
            st.info(f"No hay datos válidos de {param_caja} en los puntos elegidos.")
            secciones["Comparación"].append({"titulo": t3, "nota": n3,
                                             "mensaje": f"No hay datos válidos de {param_caja} en los puntos elegidos."})
        else:
            fig3 = go.Figure()
            for p in [x for x in R.PUNTOS if x in puntos_sel]:
                b = cajas[(cajas["punto"] == p) & (cajas["periodo"] == R.PERIODO_BASE)]
                if len(b):
                    fig3.add_trace(go.Box(y=b["valor"], name=p, marker_color=R.COLOR_PUNTO[p], boxpoints="outliers",
                                          showlegend=False, hovertemplate=f"{p}<br>%{{y:,.2f}} {unidad3}<extra></extra>"))
            post = cajas[cajas["periodo"] == R.PERIODO_POSTERIOR]
            if len(post):
                fig3.add_trace(go.Scatter(
                    x=post["punto"], y=post["valor"], mode="markers", name="Posterior al corte (● real, X simulada)",
                    marker=dict(size=11, color=[R.COLOR_PUNTO[p] for p in post["punto"]],
                                symbol=["x" if v else "circle" for v in post["simulado"]],
                                line=dict(width=1.5, color="#1F2933")),
                    customdata=post["fecha"],
                    hovertemplate=f"%{{x}}<br>%{{customdata|%d/%m/%Y}}<br>%{{y:,.2f}} {unidad3}<extra></extra>"))
            if param_caja == "Sulfato":
                fig3.add_hline(y=LIMITE, line_dash="dash", line_color="#c0392b",
                               annotation_text=f"Límite RCA ET-0F ({R.fmt_num(LIMITE)} mg/L)",
                               annotation_position="top left", annotation_font_color="#c0392b")
            fig3.update_layout(height=470, margin=dict(t=30), xaxis_title="Punto",
                               yaxis_title=f"{param_caja} ({unidad3})", legend_title_text="",
                               legend=dict(orientation="h", y=1.08, x=1, xanchor="right"))
            fig3.update_xaxes(categoryorder="array", categoryarray=[p for p in R.PUNTOS if p in puntos_sel])
            archivo3 = nombre_archivo("cajas", param_caja, sufijo_puntos, hoy)
            grafico(fig3, archivo3)
            res3 = R.resumen_cajas(cajas).rename(columns={"punto": "Punto", "periodo": "Período", "n": "N.º datos",
                                                          "mediana": "Mediana", "maximo": "Máximo"})
            tabla(res3, decimales={"Mediana": 2, "Máximo": 2})
            secciones["Comparación"].append({"titulo": f"{t3} ({param_caja}, {unidad3})", "nota": n3, "fig": fig3,
                                             "archivo": archivo3,
                                             "tablas": [("Mediana y máximo por punto y período", res3)]})

        st.divider()
        # ---- 4) Mapa de calor de muestreo ----
        t4 = "¿Estamos muestreando lo que deberíamos?"
        n4 = ("Cada celda es un mes y un punto; el número es la cantidad de mediciones válidas de pH, conductividad y "
              "sulfato (una campaña completa aporta al menos 3). Las celdas rosadas con 0 son meses sin ninguna "
              "medición: revise si la campaña se hizo y no se cargó, o si no se hizo.")
        pregunta(t4, n4)
        conteo = R.conteo_mensual(dv, puntos_sel)
        if conteo.empty:
            st.info("No hay mediciones válidas en los puntos elegidos.")
            secciones["Comparación"].append({"titulo": t4, "nota": n4,
                                             "mensaje": "No hay mediciones válidas en los puntos elegidos."})
        else:
            m_tot = R.matriz_conteo(conteo)
            zmax = max(float(m_tot.values.max()), 1.0)
            corte_color = 0.5 / zmax
            fig4 = go.Figure(go.Heatmap(
                z=m_tot.values, x=list(m_tot.columns), y=list(m_tot.index), zmin=0, zmax=zmax,
                colorscale=[[0, COLOR_SIN_DATOS], [corte_color, COLOR_SIN_DATOS], [corte_color, "#DCEBF7"],
                            [1, "#5B9BD5"]],
                xgap=2, ygap=2, texttemplate="%{z}", textfont=dict(color="#1F2933", size=11),
                customdata=R.detalle_conteo(conteo),
                colorbar=dict(title="Mediciones"),
                hovertemplate=("%{y}<br>%{x|%m/%Y}<br>%{z} mediciones<br>pH %{customdata[0]} · Conductividad "
                               "%{customdata[1]} · Sulfato %{customdata[2]}<extra></extra>")))
            fig4.update_layout(height=150 + 55 * len(m_tot), margin=dict(t=20), xaxis_title="Mes")
            fig4.update_xaxes(type="date", tickformat="%m/%Y", dtick="M2")
            fig4.update_yaxes(autorange="reversed")
            archivo4 = nombre_archivo("muestreo_mensual", sufijo_puntos, hoy)
            grafico(fig4, archivo4)
            vacios = int((conteo["total"] == 0).sum())
            st.caption(f"{vacios} combinaciones mes × punto sin mediciones entre "
                       f"{conteo['mes'].min():%m/%Y} y {conteo['mes'].max():%m/%Y}.")
            secciones["Comparación"].append({"titulo": t4, "nota": n4, "fig": fig4, "archivo": archivo4,
                                             "detalle": f"{vacios} combinaciones mes × punto sin mediciones entre "
                                                        f"{conteo['mes'].min():%m/%Y} y {conteo['mes'].max():%m/%Y}."})

    # ======================= c) Gestión =======================
    with sub[2]:
        # ---- 5) Medidor: último sulfato de ET-0F como % del límite ----
        corte_verde, corte_rojo = umbrales["et0f_u1"], umbrales["et0f_u2"]
        t5 = "¿Qué tan cerca está ET-0F del límite?"
        n5 = (f"Último sulfato válido de ET-0F como porcentaje del límite oficial ({R.fmt_num(LIMITE)} mg/L, RCA "
              f"N.º 02/2020). Verde ≤ {R.fmt_num(corte_verde * 100)} %, amarillo hasta {R.fmt_num(corte_rojo * 100)} %, "
              "rojo sobre ese valor: los mismos cortes del umbral T3/T4 de la matriz (configuración oficial). "
              "Es una señal para revisar, no una evaluación oficial de cumplimiento.")
        pregunta(t5, n5)
        ind = R.indicador_limite_et0f(dv, LIMITE, corte_verde, corte_rojo) if "ET-0F" in puntos_sel else None
        if "ET-0F" not in puntos_sel:
            st.info("ET-0F no está en el filtro de puntos: agréguelo para ver este indicador.")
            secciones["Gestión"].append({"titulo": t5, "nota": n5, "mensaje": "ET-0F no está en el filtro de puntos."})
        elif ind is None:
            st.info("No hay mediciones válidas de sulfato en ET-0F.")
            secciones["Gestión"].append({"titulo": t5, "nota": n5,
                                         "mensaje": "No hay mediciones válidas de sulfato en ET-0F."})
        else:
            v_pct, r_pct = ind["corte_verde_pct"], ind["corte_rojo_pct"]
            tope = max(150.0, r_pct * 1.3, ind["pct"] * 1.1)
            fig5 = go.Figure(go.Indicator(
                mode="gauge+number", value=ind["pct"],
                number={"suffix": " %", "valueformat": ",.1f", "font": {"size": 40}},
                title={"text": "Último sulfato de ET-0F (% del límite)", "font": {"size": 15}},
                gauge={"axis": {"range": [0, tope], "ticksuffix": " %"},
                       "bar": {"color": "#243B53", "thickness": 0.3},
                       "threshold": {"line": {"color": "#C0392B", "width": 4}, "thickness": 0.9, "value": 100},
                       "steps": [{"range": [0, v_pct], "color": R.BANDAS_LIMITE["Verde"]},
                                 {"range": [v_pct, r_pct], "color": R.BANDAS_LIMITE["Amarillo"]},
                                 {"range": [r_pct, tope], "color": R.BANDAS_LIMITE["Rojo"]}]}))
            fig5.update_layout(height=300, margin=dict(t=70, b=10, l=60, r=60))
            archivo5 = nombre_archivo("et0f_porcentaje_limite", hoy)
            g5, _ = st.columns([2, 1])
            with g5:
                grafico(fig5, archivo5)
            det5 = (f"Dato usado: {R.fmt_num(ind['valor'])} mg/L el {R.fmt_fecha(ind['fecha'], hora=False)} "
                    f"({'simulado' if ind['simulado'] else 'real'}) · {R.fmt_num(ind['pct'], 1)} % del límite de "
                    f"{R.fmt_num(LIMITE)} mg/L · banda {ind['banda'].lower()}")
            st.markdown(f"**{det5}**")
            secciones["Gestión"].append({"titulo": t5, "nota": n5, "fig": fig5, "archivo": archivo5, "detalle": det5})

        st.divider()
        # ---- 6) Gestión de alertas ----
        t6 = "¿Estamos gestionando las alertas?"
        n6 = ("Izquierda: alertas vigentes según el MES DEL DATO que las generó, apiladas por tipo; la línea verde "
              "indica cuántas de ellas ya están cerradas. Si la línea queda bajo la barra, hay alertas pendientes. "
              "Las alertas de capacidad de la base no tienen fecha de dato: se ubican en el mes en que la plataforma "
              "las emitió. Derecha: en qué estado del ciclo está cada alerta hoy. Las alertas de capacidad y las de "
              "un punto vacío o desconocido no pertenecen a un punto del filtro y se muestran siempre.")
        pregunta(t6, n6)
        # se excluyen solo las alertas de puntos conocidos que no están en el filtro: las de capacidad de la base y
        # las de calidad del dato con un punto vacío o desconocido no pertenecen a ningún punto y se muestran siempre
        al_dash = vigentes[vigentes["punto"].isin(puntos_sel) | ~vigentes["punto"].isin(R.PUNTOS)]
        if al_dash.empty:
            msg6 = ("No hay alertas vigentes para los puntos elegidos: no hay nada que gestionar. Las alertas aparecen "
                    "cuando se cargan mediciones posteriores al corte de la línea base que salen del rango histórico, "
                    "superan el límite de ET-0F o tienen problemas de calidad.")
            st.success(msg6)
            secciones["Gestión"].append({"titulo": t6, "nota": n6, "mensaje": msg6})
        else:
            pm = R.alertas_por_mes(al_dash)
            tipos6 = [c for c in pm.columns if c not in ("mes", "emitidas", "cerradas")]
            meses6 = pm["mes"].dt.strftime("%m/%Y")   # eje de categorías: barras de ancho normal aunque haya un mes
            fig6 = go.Figure()
            for tp in tipos6:
                fig6.add_trace(go.Bar(x=meses6, y=pm[tp], name=tp, marker_color=COLOR_TIPO_ALERTA.get(tp, GRIS_REFERENCIA),
                                      width=0.5, hovertemplate=f"{tp}<br>%{{x}}: %{{y}} alertas<extra></extra>"))
            fig6.add_trace(go.Scatter(x=meses6, y=pm["cerradas"], name="Cerradas", mode="lines+markers",
                                      line=dict(color="#2E9E6B", width=3), marker=dict(size=10, symbol="diamond"),
                                      hovertemplate="Cerradas<br>%{x}: %{y}<extra></extra>"))
            fig6.update_layout(barmode="stack", height=380, margin=dict(t=30), xaxis_title="Mes del dato (capacidad: mes de emisión)",
                               yaxis_title="Alertas", legend_title_text="",
                               legend=dict(orientation="h", y=-0.25))
            fig6.update_xaxes(type="category")
            fig6.update_yaxes(rangemode="tozero")
            est = R.estado_alertas(al_dash)
            fig6b = go.Figure(go.Bar(x=est["alertas"], y=est["estado"], orientation="h", text=est["alertas"],
                                     textposition="auto", marker_color=[COLOR_ESTADO[e] for e in est["estado"]],
                                     hovertemplate="%{y}: %{x}<extra></extra>"))
            fig6b.update_layout(height=380, margin=dict(t=30), xaxis_title="Alertas", yaxis_title="",
                                title=dict(text="Estado actual", font=dict(size=14)))
            fig6b.update_yaxes(autorange="reversed")
            archivo6, archivo6b = nombre_archivo("alertas_por_mes", hoy), nombre_archivo("estado_alertas", hoy)
            c6a, c6b = st.columns([1.6, 1])
            with c6a:
                grafico(fig6, archivo6)
            with c6b:
                grafico(fig6b, archivo6b)
            det6 = (f"{len(al_dash)} alertas vigentes · "
                    + " · ".join(f"{e}: {n}" for e, n in zip(est["estado"], est["alertas"])))
            st.caption(det6)
            secciones["Gestión"].append({"titulo": t6, "nota": n6, "figs": [(fig6, archivo6), (fig6b, archivo6b)],
                                         "anchos": [0.6, 0.4], "detalle": det6})

    # ---- Descarga del dashboard completo (todas las subpestañas, no solo la visible) ----
    dash_html = INF.html_dashboard(
        KPIS, list(secciones.items()), [(titulo_tend, tend)],
        generado_por=f"{ss['cuenta']['nombre']} ({ss['usuario']}, {ss['rol']})",
        filtros=f"Puntos: {', '.join(puntos_sel) or '—'} · Parámetro de Evolución: {param_sel} · Parámetro de "
                f"las cajas: {param_caja}",
        corte=CORTE, margen=MARGEN)
    zona_descarga.download_button(
        "⬇️ Descargar dashboard (HTML)", dash_html.encode("utf-8"),
        f"dashboard_el_torito_{datetime.now():%Y%m%d_%H%M}.html", "text/html", width="stretch",
        help="Un solo archivo con los KPIs, todos los gráficos de las tres subpestañas (con sus notas) y la tabla de "
             "tendencias. Se abre sin internet y se puede imprimir a PDF desde el navegador.")

# ---------------------------------------------------------------------------
# 3. Calidad de datos
# ---------------------------------------------------------------------------
with tabs[2]:
    st.subheader("Calidad de los datos (K1)")
    q1, q2 = st.columns([1, 2])
    with q1:
        tabla(R.k1_por_punto(dv), decimales={"K1 (%)": 1}, hide_index=False)
        st.caption("Inválido = copia repetida, unidad atípica, pH fuera de 0–14, concentración negativa o campo vacío.")
    with q2:
        inv = dv[~dv["valido"]]
        st.markdown(f"**Registros inválidos: {fmt(len(inv), 0)}** (se conservan, pero no entran a los cálculos)")
        tabla(inv[["id", "fecha", "punto", "parametro", "valor", "unidad", "motivo"]], height=220)
    an = dv[dv["anomalo"] != ""]
    st.markdown(f"**Valores anómalos en revisión: {fmt(len(an), 0)}** (no se descartan)")
    tabla(an[["id", "fecha", "punto", "parametro", "valor", "unidad", "anomalo"]])
    st.markdown("**Meses sin mediciones de pH, conductividad o sulfato** (la frecuencia de muestreo varía por punto; "
                "el vacío de junio a agosto de 2021 corresponde al cambio de planilla)")
    faltan = R.meses_sin_datos(dv)
    if not faltan.empty:
        tabla(faltan.groupby("punto")["mes"].apply(lambda x: ", ".join(x)).reset_index())

# ---------------------------------------------------------------------------
# 4. Alertas
# ---------------------------------------------------------------------------
with tabs[3]:
    st.subheader("Alertas y su ciclo: emisión → revisión → acción → cierre")
    st.markdown(f"🟡 **Revisión**: fuera del rango histórico, no es incumplimiento · "
                f"🔴 **Posible superación normativa**: sulfato > {R.fmt_num(LIMITE)} mg/L en ET-0F, requiere verificar "
                "vigencia del límite y calificador · ⚪ **Calidad del dato** · 🟣 **Capacidad de la base**: el uso de "
                "espacio entró en Alerta o Crítico")
    if base.empty:
        st.warning(AVISO_BASE_VACIA)
    if vigentes.empty:
        st.success("No hay alertas vigentes con la línea base, el margen y la capacidad actuales.")
    else:
        # además de los 4 puntos y la base, los puntos inválidos que tengan alertas de calidad ("Pozo 9", vacío)
        otros_pts = sorted(set(vigentes["punto"].fillna("")) - set(R.PUNTOS) - {PUNTO_BASE})
        opciones_punto = R.PUNTOS + [PUNTO_BASE] + otros_pts
        # la clave depende de las opciones: si aparecen puntos nuevos, el filtro se crea de nuevo con todos marcados
        fpunto = st.multiselect("Filtrar por punto", opciones_punto, default=opciones_punto,
                                key="al_puntos_" + "|".join(opciones_punto), format_func=lambda p: p or "(sin punto)")
        ver = R.columnas_rango_alertas(vigentes[vigentes["punto"].fillna("").isin(fpunto)])
        ver["fecha_dato"] = pd.to_datetime(ver["fecha_dato"], errors="coerce")
        cols = {"id": "id", "tipo": "Tipo", "punto": "Punto", "parametro": "Parámetro", "fecha_dato": "Fecha del dato",
                "valor": "Valor", "unidad": "Unidad", "Rango aceptado": "Rango aceptado", "Desvío": "Desvío",
                "criterio": "Criterio", "simulado": "Simulado", "estado": "Estado", "responsable": "Responsable",
                "accion": "Acción", "verificacion": "Verificación"}
        tabla(ver[list(cols)].rename(columns=cols).assign(Simulado=lambda d: d["Simulado"].map({1: "Sí", 0: "No"})),
              decimales={"Valor": 2}, height=300,
              estilo=lambda s: s.map(lambda v: COLOR_TIPO.get(v, ""), subset=["Tipo"]))
        st.caption("Rango aceptado: el rango que debía cumplir el valor, guardado al emitir la alerta. Desvío: cuánto "
                   "se pasó (unidades y % del límite superado; en la capacidad, puntos porcentuales sobre el fin del "
                   "rango Estable). Las alertas antiguas, emitidas sin rango guardado, muestran «—».")

        st.markdown("**Gestionar una alerta**")
        puede_gestionar = AC.puede(ss["rol"], "gestionar_alertas")
        if not puede_gestionar:
            st.info("La revisión, la acción y el cierre de alertas corresponden al Encargado ambiental o al "
                    "Administrador. Puede consultar la ficha de cada alerta.")
        etiquetas = {r.id: f"{r.id} · {r.tipo} · {r.punto} · {r.parametro} · {R.fmt_fecha(r.fecha_dato, False)} · {r.estado}"
                     for r in ver.itertuples()}
        if ss.get("alerta_sel") not in etiquetas:
            ss.pop("alerta_sel", None)
        if etiquetas:
            elegida = st.selectbox("Alerta", list(etiquetas), format_func=lambda i: etiquetas[i], key="alerta_sel")
            a = ver[ver["id"] == elegida].iloc[0]
            ficha_a = {
                "Tipo": a["tipo"], "Punto": a["punto"], "Parámetro": a["parametro"],
                "Fecha del dato": R.fmt_fecha(a["fecha_dato"]),
                "Valor": f"{R.fmt_num(a['valor'])} {a['unidad'] or ''}".strip(),
                "Rango aceptado": a["Rango aceptado"], "Desvío": a["Desvío"],
                "Criterio": a["criterio"], "Emitida": R.fmt_fecha(a["emitida"]), "Estado": a["estado"],
                "Dato simulado": "Sí ⚠️" if a["simulado"] else "No",
            }
            st.table(pd.DataFrame(list(ficha_a.items()), columns=["Campo", "Alerta seleccionada"]).set_index("Campo"))
            if puede_gestionar:
                g1, g2, g3 = st.columns(3)
                with g1.form("revisar"):
                    st.markdown("**1. Revisión**")
                    resp = st.text_input("Responsable", value=a["responsable"] or ss["usuario"])
                    dec = st.radio("Decisión", ["Confirmada: requiere acción", "Descartada: falso positivo"])
                    if st.form_submit_button("Guardar revisión", disabled=a["estado"] != "Abierta") \
                            and puede_gestionar:
                        A.revisar_alerta(con, a["id"], resp, dec, ss["usuario"], ss["rol"])
                        st.rerun()
                with g2.form("accion"):
                    st.markdown("**2. Acción**")
                    ejemplo = ("Ej.: solicitar ampliar el plan de la base de datos" if a["tipo"] == R.TIPO_CAPACIDAD
                               else "Ej.: solicitar remuestreo del Pozo 8/A y revisar el dren")
                    acc = st.text_area("Acción decidida", placeholder=ejemplo)
                    if st.form_submit_button("Registrar acción", disabled=a["estado"] != "Revisada") \
                            and puede_gestionar:
                        if acc.strip():
                            A.accion_alerta(con, a["id"], acc, ss["usuario"], ss["rol"])
                            st.rerun()
                        else:
                            st.error("Describa la acción.")
                with g3.form("cerrar"):
                    st.markdown("**3. Comprobación y cierre**")
                    ver_txt = st.text_area("Cómo se verificó el resultado", placeholder="Ej.: la medición siguiente volvió al rango")
                    if st.form_submit_button("Cerrar alerta", disabled=a["estado"] != "Acción registrada") \
                            and puede_gestionar:
                        if ver_txt.strip():
                            A.cerrar_alerta(con, a["id"], ver_txt, ss["usuario"], ss["rol"])
                            st.rerun()
                        else:
                            st.error("La verificación es obligatoria para cerrar.")
    m1, m2 = st.columns(2)
    m1.metric("K2 · tiempo de respuesta (h)", fmt(k2, 2), border=True,
              help="Horas promedio entre la emisión de la alerta y el registro de la acción.")
    m2.metric("K3 · alertas cerradas con verificación", fmt(k3, 1, " %"), border=True,
              help="Alertas cerradas con verificación / alertas emitidas × 100.")

    st.markdown("### Rangos de alerta vigentes")
    st.caption(f"Por punto y parámetro: rango histórico con datos reales hasta el {pd.Timestamp(CORTE):%d/%m/%Y}, "
               f"rango ampliado por el margen de {R.fmt_num(MARGEN)} % (fuera de él se emite una alerta de Revisión) "
               "y límite normativo cuando existe.")
    tabla(rangos, decimales={c: 2 for c in rangos.columns if "Rango" in c or "histórico" in c})

    with st.expander("⚙️ Configuración oficial de las alertas (guardada en la base)"):
        if puede_configurar():
            st.number_input("Límite de sulfato en ET-0F (mg/L, RCA N.º 02/2020)", min_value=1.0, step=10.0,
                            key="cfg_limite", format="%g")
            st.caption("La fecha de corte y el margen se cambian en la barra lateral. Los cambios se aplican al "
                       "presionar «💾 Guardar configuración».")
            aviso_pendientes(R.CLAVES_ALERTAS, "cfg_guardar_alertas")
            st.button("Restablecer línea base, margen y límite", on_click=restablecer_cfg, args=(R.CLAVES_ALERTAS,))
        else:
            st.caption("🔒 Solo el Encargado ambiental o el Administrador pueden cambiar estos valores. "
                       "Valores vigentes:")
        ct = A.leer_config_tabla(con)
        ct["modificado_el"] = pd.to_datetime(ct["modificado_el"], errors="coerce")
        ct["valor"] = [A._mostrar(k, v) for k, v in zip(ct["clave"], ct["valor"])]
        tabla(ct.rename(columns={"clave": "Clave", "valor": "Valor", "descripcion": "Descripción",
                                 "modificado_por": "Modificado por", "modificado_el": "Modificado el"}))

    with st.expander("Bitácora (trazabilidad de acciones)"):
        bit = A.leer_bitacora(con)
        bit["momento"] = pd.to_datetime(bit["momento"], errors="coerce")
        tabla(bit)

# ---------------------------------------------------------------------------
# 5. Matriz ambiental
# ---------------------------------------------------------------------------
with tabs[4]:
    st.subheader("Matriz de impactos calculada con los datos de ingreso")
    st.markdown("P = M + E + D, cada criterio de 1 a 3 · Prioridad: baja 3–4, media 5–6, alta 7–9 · "
                "**Significativo**: M ≥ 2 y P ≥ 7, o declarado significativo por la RCA N.º 02/2020 · "
                "**Sensibilidad**: P' = 2M + E + D (baja 4–6, media 7–9, alta 10–12)")

    with st.expander("Variables de ingreso de la matriz", expanded=True):
        v1, v2, v3, v4 = st.columns(4)
        v1.metric("pH mínimo medido (T1)", fmt(variables["ph_min"], 2), border=True)
        v2.metric("Sulfato mediano del Pozo 8/A (T2)", fmt(variables["sulfato_pozo_mediana"], 0, " mg/L"), border=True)
        v3.metric("Sulfato máximo en ET-0F (T3, T4)", fmt(variables["sulfato_et0f_max"], 0, " mg/L"), border=True)
        v4.number_input("vCPU del servidor en la nube (R5–R7)", 1, 256, key="eq_vcpu")

        st.markdown("**Equipos de la plataforma** (Ecuación 1 por equipo: kWh/año = cantidad · potencia · "
                    "horas/día · días/mes · 12 / 1000)")
        if puede_configurar():
            st.caption("Agregue filas con ➕ al final de la tabla, quítelas seleccionándolas y con 🗑️, y presione "
                       "**Guardar equipos**. Solo los equipos activos suman.")
            editado = st.data_editor(
                equipos, key=f"eq_editor_{ss['eq_n']}", num_rows="dynamic", hide_index=True, width="stretch",
                column_order=["nombre", "tipo", "cantidad", "potencia_w", "horas_dia", "dias_mes", "activo"],
                column_config={
                    "id": None,
                    "nombre": st.column_config.TextColumn("Equipo", required=True, width="large"),
                    "tipo": st.column_config.SelectboxColumn("Tipo", options=R.TIPOS_EQUIPO, required=True,
                                                             default="Notebook"),
                    "cantidad": st.column_config.NumberColumn("Cantidad", min_value=0, step=1, default=1, format="localized",
                                                              help="Número entero ≥ 0."),
                    "potencia_w": st.column_config.NumberColumn("Potencia (W)", min_value=0.0, step=1.0, default=30.0,
                                                                format="localized",
                                                                help="Potencia media por unidad, > 0."),
                    "horas_dia": st.column_config.NumberColumn("Horas/día", min_value=0.0, max_value=24.0, step=0.5,
                                                               default=8.0, format="localized", help="Mayor que 0 y como máximo 24."),
                    "dias_mes": st.column_config.NumberColumn("Días/mes", min_value=0, max_value=31, step=1,
                                                              default=22, format="localized", help="Mayor que 0 y como máximo 31."),
                    "activo": st.column_config.CheckboxColumn("Activo", default=True),
                })
            errores_eq = R.validar_equipos(editado)
            cambio_pend = not editado.reset_index(drop=True).equals(equipos.reset_index(drop=True))
            if cambio_pend and not errores_eq:
                st.info(f"Cambios sin guardar · con ellos el consumo sería {fmt(R.kwh_anual_equipos(editado), 1)} "
                        f"kWh/año y {R.n_equipos_activos(editado)} equipos activos.")
            b_eq1, b_eq2 = st.columns([1, 1])
            if b_eq2.button("↺ Restablecer equipos iniciales", help="Pide confirmación. Queda en la bitácora."):
                confirmar_restablecer_equipos()
            if b_eq1.button("Guardar equipos", type="primary", disabled=not cambio_pend) and puede_configurar():
                if errores_eq:
                    st.error("No se guardaron los equipos:\n\n" + "\n".join(f"- {e}" for e in errores_eq))
                else:
                    n = A.guardar_equipos(con, editado, ss["usuario"], ss["rol"])
                    ss["msg"] = f"Equipos guardados: {n} cambio(s) registrados en la bitácora."
                    ss["eq_n"] += 1
                    st.rerun()
        else:
            st.caption("🔒 Modo lectura: solo el Encargado ambiental o el Administrador pueden modificar los equipos.")
        st.markdown("**Aporte de cada equipo**")
        tabla(tabla_equipos_salida().drop(columns=["ID"]), decimales={"kWh/año": 1, "Aporte (%)": 1,
                                                                      "Potencia (W)": 1, "Horas/día": 1})
        e1, e2 = st.columns(2)
        e1.metric("Consumo local estimado (K4, R3, R4)", fmt(kwh, 1, " kWh/año"), border=True,
                  help="Suma de la Ecuación 1 de los equipos activos.")
        e2.metric("Equipos activos (K6, R1, R2, R10)", fmt(n_equipos, 0), border=True,
                  help="Suma de las cantidades de los equipos activos.")

    with st.expander("Umbrales para calcular la magnitud M (configuración oficial, guardada en la base)"):
        x1, x2, x3 = st.columns(3)
        etiquetas_u = [
            (x1, "ph_u1", "T1: pH bajo el cual M = 2", 0.1), (x1, "ph_u2", "T1: pH bajo el cual M = 3", 0.1),
            (x2, "pozo_u1", "T2: veces el agua natural sobre la cual M = 2", 0.1),
            (x2, "pozo_u2", "T2: veces el agua natural sobre la cual M = 3", 0.1),
            (x3, "et0f_u1", "T3/T4: fracción del límite sobre la cual M = 2", 0.05),
            (x3, "et0f_u2", "T3/T4: fracción del límite sobre la cual M = 3", 0.05),
            (x1, "kwh_u1", "R3/R4: kWh/año sobre los cuales M = 2", 100.0),
            (x1, "kwh_u2", "R3/R4: kWh/año sobre los cuales M = 3", 1000.0),
            (x2, "equipos_u1", "R1/R2/R10: equipos sobre los cuales M = 2", 1.0),
            (x2, "equipos_u2", "R1/R2/R10: equipos sobre los cuales M = 3", 1.0),
            (x3, "vcpu_u1", "R5–R7: vCPU sobre las cuales M = 2", 1.0),
            (x3, "vcpu_u2", "R5–R7: vCPU sobre las cuales M = 3", 1.0),
        ]
        if puede_configurar():
            for col, k, etq, paso in etiquetas_u:
                col.number_input(etq, step=paso, key="cfg_u_" + k, format="%g")
            aviso_pendientes(R.CLAVES_UMBRALES, "cfg_guardar_umbrales")
            st.button("Restablecer umbrales", on_click=restablecer_cfg, args=(R.CLAVES_UMBRALES,))
        else:
            st.caption("🔒 Solo el Encargado ambiental o el Administrador pueden cambiar los umbrales.")
            st.table(pd.DataFrame([(etq, R.fmt_num(cfg["u_" + k])) for _, k, etq, _ in etiquetas_u],
                                  columns=["Umbral", "Valor vigente"]).set_index("Umbral"))
        st.caption(f"Referencias: agua natural del acuífero ≈ 200 mg/L de sulfato y límite de {R.fmt_num(LIMITE)} mg/L "
                   "en ET-0F (RCA N.º 02/2020). Los cortes de pH y de las razones son criterio del grupo.")

    with st.expander("Ajustar puntajes de filas sin regla de datos"):
        fijas = [f[0] for f in R.MATRIZ_TRANQUE + R.MATRIZ_PLATAFORMA if not f[-1]]
        y1, y2, y3, y4 = st.columns(4)
        fila = y1.selectbox("Fila", fijas)
        actual = pd.concat([mt, mp]).set_index("ID").loc[fila]
        nm = y2.selectbox("M", [1, 2, 3], index=int(actual["M"]) - 1, key=f"m_{fila}")
        ne = y3.selectbox("E", [1, 2, 3], index=int(actual["E"]) - 1, key=f"e_{fila}")
        nd = y4.selectbox("D", [1, 2, 3], index=int(actual["D"]) - 1, key=f"d_{fila}")
        b1, b2 = st.columns(2)
        if not puede_configurar():
            st.caption("🔒 Solo el Encargado ambiental o el Administrador pueden ajustar puntajes.")
        if b1.button("Aplicar ajuste", disabled=not puede_configurar()) and puede_configurar():
            ss["ajustes"][fila] = {"M": nm, "E": ne, "D": nd}
            A.registrar(con, ss["usuario"], ss["rol"], "Ajuste de matriz", f"{fila}: M{nm} E{ne} D{nd}")
            st.rerun()
        b2.button("Restablecer todos los puntajes", on_click=restablecer_puntajes, disabled=not puede_configurar())

    st.markdown("### Matriz principal: impactos del tranque (T1–T12)")
    st.dataframe(estilo_matriz(mt), width="stretch", hide_index=True, height=36 * (len(mt) + 1) + 4)
    st.markdown("### Matriz complementaria: impactos de la plataforma (R1–R13)")
    st.dataframe(estilo_matriz(mp), width="stretch", hide_index=True, height=36 * (len(mp) + 1) + 4)

    st.markdown("### Resumen y sensibilidad")
    r1, r2 = st.columns(2)
    for col, nombre, m in [(r1, "Tranque", mt), (r2, "Plataforma", mp)]:
        resumen_m = pd.DataFrame({
            "P = M+E+D": m["Prioridad"].value_counts(),
            "P' = 2M+E+D": m["Prioridad P'"].value_counts()}).reindex(["Alta", "Media", "Baja"]).fillna(0).astype(int)
        col.markdown(f"**{nombre}** · significativos: {int((m['Significativo'] == 'Sí').sum())} de {len(m)}")
        col.dataframe(R.formato_cl(resumen_m), width="stretch")
    st.caption("Con P' (magnitud con doble peso) las filas de la plataforma, todas de magnitud pequeña, dejan de ser "
               "prioridad alta, mientras que T2 se mantiene alta: las prioridades altas de la plataforma se deben a "
               "la extensión y duración globales de los impactos sobre clima y recursos, no a su magnitud.")

# ---------------------------------------------------------------------------
# 6. Indicadores
# ---------------------------------------------------------------------------
with tabs[5]:
    st.subheader("Indicadores (KPI)")
    kpi = tabla_kpi()
    tabla(kpi.drop(columns=["Valor (número)"]))
    st.markdown("**Línea base de K9 a K11** (rango histórico con datos reales hasta el corte)")
    tabla(base, decimales={"minimo": 2, "mediana": 2, "maximo": 2})
    st.caption("La tabla «Rangos de alerta vigentes», con el rango ampliado por el margen y el límite normativo, "
               "está en la pestaña Alertas.")

# ---------------------------------------------------------------------------
# 7. Base de datos: capacidad y alerta de llenado
# ---------------------------------------------------------------------------
with tabs[6]:
    st.subheader("Capacidad de la base de datos")
    cargas = A.leer_cargas(con)
    conteo = A.conteo_tablas(con)
    crec = R.crecimiento_cargas(cargas)
    ritmo = R.ritmo_mb_mes(cargas)
    m70 = R.meses_hasta(MB_USADOS, CAPACIDAD, cfg["cap_alerta_pct"], ritmo)
    m100 = R.meses_hasta(MB_USADOS, CAPACIDAD, 100.0, ritmo)

    g_col, i_col = st.columns([1, 1.4])
    with g_col:
        gauge = go.Figure(go.Indicator(
            mode="gauge+number", value=USO_PCT,
            number={"suffix": " %", "valueformat": ",.1f"},
            title={"text": f"Uso de la base · {NIVEL_USO}"},
            gauge={"axis": {"range": [0, 100], "ticksuffix": " %"},
                   "bar": {"color": "#243B53", "thickness": 0.3},
                   "steps": [{"range": [0, cfg["cap_alerta_pct"]], "color": R.COLOR_RANGO_USO["Estable"]},
                             {"range": [cfg["cap_alerta_pct"], cfg["cap_critico_pct"]], "color": R.COLOR_RANGO_USO["Alerta"]},
                             {"range": [cfg["cap_critico_pct"], 100], "color": R.COLOR_RANGO_USO["Crítico"]}]}))
        gauge.update_layout(height=270, margin=dict(t=60, b=10, l=45, r=45))
        grafico(gauge, nombre_archivo("uso_base_de_datos", datetime.now().strftime("%Y%m%d")))
        st.caption(f"🟢 Estable < {R.fmt_num(cfg['cap_alerta_pct'])} % · 🟡 Alerta "
                   f"{R.fmt_num(cfg['cap_alerta_pct'])}–{R.fmt_num(cfg['cap_critico_pct'])} % · 🔴 Crítico > "
                   f"{R.fmt_num(cfg['cap_critico_pct'])} %")
    with i_col:
        a1, a2 = st.columns(2)
        a1.metric("Espacio usado", f"{fmt(MB_USADOS, 2)} MB", f"de {R.fmt_capacidad(CAPACIDAD)} MB contratados",
                  delta_color="off", delta_arrow="off", border=True,
                  help="page_count × page_size de SQLite. La capacidad contratada es configurable (Administrador).")
        a2.metric("Registros", fmt(conteo["registros"], 0),
                  f"{fmt(sum(conteo.values()), 0)} filas en todas las tablas", delta_color="off", delta_arrow="off",
                  border=True, help="Registros de calidad de agua; debajo, el total de filas de todas las tablas.")
        a3, a4 = st.columns(2)
        a3.metric("Crecimiento por carga (promedio)",
                  "—" if crec["n"] == 0 else f"{fmt(crec['promedio'] * 1024, 1)} kB",
                  "0 cargas" if crec["n"] == 0 else
                  f"mín. {fmt(crec['minimo'] * 1024, 1)} · máx. {fmt(crec['maximo'] * 1024, 1)} kB · "
                  f"{crec['n']} carga{'s' if crec['n'] != 1 else ''}",
                  delta_color="off", delta_arrow="off", border=True,
                  help="Tamaño después − tamaño antes de cada carga registrada (archivo o campaña).")
        a4.metric("Ritmo de crecimiento", "—" if pd.isna(ritmo) else f"{fmt(ritmo * 1024, 1)} kB/mes",
                  "entre la primera y la última carga", delta_color="off", delta_arrow="off", border=True,
                  help="Suma del crecimiento de las cargas / meses entre la primera y la última carga.")
        a5, a6 = st.columns(2)
        a5.metric(f"Proyección: llegar al {R.fmt_num(cfg['cap_alerta_pct'])} %", R.texto_meses(m70), border=True,
                  help="Tiempo hasta el inicio del rango Alerta, al ritmo actual.")
        a6.metric("Proyección: llenarse (100 %)", R.texto_meses(m100), border=True,
                  help="Tiempo hasta usar toda la capacidad contratada, al ritmo actual.")
        if NIVEL_USO != "Estable":
            st.warning(f"El uso de la base está en rango **{NIVEL_USO}**: se emitió una alerta de tipo «Capacidad de "
                       "la base» en la pestaña Alertas. Evalúe ampliar la capacidad contratada.")

    st.markdown("**Tamaño de la base en el tiempo** (una medición antes y después de cada carga)")
    if cargas.empty:
        st.info("Todavía no hay cargas registradas (las cargas se registran desde esta versión).")
    else:
        hist = pd.concat([pd.DataFrame({"momento": [cargas["momento"].iat[0]], "MB": [cargas["mb_antes"].iat[0]]}),
                          cargas.rename(columns={"mb_despues": "MB"})[["momento", "MB"]]], ignore_index=True)
        hist["momento"] = pd.to_datetime(hist["momento"])
        hist = pd.concat([hist, pd.DataFrame({"momento": [pd.Timestamp.now()], "MB": [MB_USADOS]})], ignore_index=True)
        fig_t = go.Figure(go.Scatter(x=hist["momento"], y=hist["MB"], mode="lines+markers", line_shape="hv",
                                     name="Tamaño (MB)", line=dict(color="#2E86DE"),
                                     hovertemplate="%{x|%d/%m/%Y %H:%M}<br>%{y:,.3f} MB<extra></extra>"))
        for etq, pct, color in [("Alerta", cfg["cap_alerta_pct"], R.COLOR_RANGO_USO["Alerta"]),
                                ("Crítico", cfg["cap_critico_pct"], R.COLOR_RANGO_USO["Crítico"])]:
            mb_lim = CAPACIDAD * pct / 100
            if mb_lim <= 3 * max(hist["MB"].max(), 1e-9):   # solo si la línea no aplasta el gráfico
                fig_t.add_hline(y=mb_lim, line_dash="dash", line_color=color,
                                annotation_text=f"{etq} ({R.fmt_num(pct)} %)", annotation_position="top left")
        fig_t.update_layout(height=320, margin=dict(t=30), xaxis_title="Fecha", yaxis_title="MB", showlegend=False)
        fig_t.update_xaxes(type="date", tickformat="%d/%m/%Y %H:%M")
        grafico(fig_t, nombre_archivo("tamano_base_de_datos", datetime.now().strftime("%Y%m%d")))
        st.markdown("**Cargas registradas**")
        tc = cargas.assign(crecimiento_kb=(cargas["mb_despues"] - cargas["mb_antes"]) * 1024)
        tc["momento"] = pd.to_datetime(tc["momento"])
        tabla(tc.rename(columns={"id": "ID", "momento": "Momento", "usuario": "Usuario", "origen": "Origen",
                                 "n_registros": "N.º registros", "mb_antes": "MB antes", "mb_despues": "MB después",
                                 "crecimiento_kb": "Crecimiento (kB)"}).sort_values("ID", ascending=False),
              decimales={"MB antes": 3, "MB después": 3, "Crecimiento (kB)": 1})

    st.markdown("**Capacidad contratada y rangos de uso** (configuración oficial)")
    if es_admin():
        k1c, k2c, k3c = st.columns(3)
        k1c.number_input("Capacidad contratada (MB)", min_value=0.01, step=50.0, format="%g", key="cfg_capacidad_mb",
                         help="Por defecto 500 MB (referencia de un plan gratuito en la nube). "
                         "Para probar la alerta, bájela por ejemplo a 0,25 MB y guarde.")
        k2c.number_input("Inicio del rango Alerta (%)", min_value=1.0, max_value=99.0, step=5.0, format="%g",
                         key="cfg_cap_alerta_pct")
        k3c.number_input("Inicio del rango Crítico (%)", min_value=1.0, max_value=100.0, step=5.0, format="%g",
                         key="cfg_cap_critico_pct")
        aviso_pendientes(R.CLAVES_CAPACIDAD, "cfg_guardar_capacidad")
        st.button("Restablecer capacidad y rangos por defecto (500 MB, 70 %, 90 %)", on_click=restablecer_cfg,
                  args=(R.CLAVES_CAPACIDAD,))
    else:
        st.caption(f"Capacidad {R.fmt_capacidad(CAPACIDAD)} MB · Alerta desde {R.fmt_num(cfg['cap_alerta_pct'])} % · Crítico "
                   f"sobre {R.fmt_num(cfg['cap_critico_pct'])} %. 🔒 Solo el Administrador puede cambiarlos.")

# ---------------------------------------------------------------------------
# 8. Informe de salida
# ---------------------------------------------------------------------------
with tabs[7]:
    st.subheader("Informe de salida")
    kpi = tabla_kpi()

    def _fila(concepto, valor, unidad="", texto=None):
        if texto is None:
            texto = (R.fmt_num(valor) + (f" {unidad}" if unidad else "")) if isinstance(valor, (int, float)) else str(valor)
        return {"Concepto": concepto, "Valor": valor, "Unidad": unidad, "Texto": texto}

    k1v = R.k1(dv)
    resumen = [
        _fila("Fecha del informe", datetime.now().replace(microsecond=0), "", datetime.now().strftime("%d/%m/%Y %H:%M")),
        _fila("Proyecto", R.AUTORES["institucion"]),
        _fila("Autores", ", ".join(R.AUTORES["autores"])),
        _fila("Profesora", R.AUTORES["profesora"]),
        _fila("Año", R.AUTORES["anio"], "", str(R.AUTORES["anio"])),
        _fila("Generado por", f"{ss['cuenta']['nombre']} (usuario {ss['usuario']}) · rol {ss['rol']}"),
        _fila("Registros cargados", len(dv), "registros"),
        _fila("Registros simulados", int(registros["simulado"].sum()), "registros"),
        _fila("K1 datos válidos", round(k1v, 1), "%"),
        _fila("Línea base hasta", pd.Timestamp(CORTE).to_pydatetime(), "", f"{pd.Timestamp(CORTE):%d/%m/%Y}"),
        _fila("Margen de tolerancia", float(MARGEN), "%"),
        _fila("Límite de sulfato en ET-0F", float(LIMITE), "mg/L"),
        _fila("Alertas vigentes", len(vigentes), "alertas"),
        _fila("Posibles superaciones normativas", n_superacion, "alertas"),
        _fila("K2 tiempo de respuesta", None if pd.isna(k2) else round(k2, 2), "h", fmt(k2, 2, " h")),
        _fila("K3 alertas cerradas con verificación", None if pd.isna(k3) else round(k3, 1), "%", fmt(k3, 1, " %")),
        _fila("Matriz del tranque (alta/media/baja)",
              "/".join(str(int((mt["Prioridad"] == p).sum())) for p in ["Alta", "Media", "Baja"])),
        _fila("Matriz de la plataforma (alta/media/baja)",
              "/".join(str(int((mp["Prioridad"] == p).sum())) for p in ["Alta", "Media", "Baja"])),
        _fila("Impactos significativos del tranque", int((mt["Significativo"] == "Sí").sum()), "impactos"),
        _fila("Equipos activos de la plataforma", n_equipos, "equipos"),
        _fila("Consumo eléctrico local estimado", round(kwh, 1), "kWh/año"),
        _fila("Uso de la base de datos", round(USO_PCT, 2), "%",
              f"{fmt(USO_PCT, 1, ' %')} ({fmt(MB_USADOS, 2)} de {R.fmt_capacidad(CAPACIDAD)} MB, rango {NIVEL_USO})"),
    ]
    st.table(pd.DataFrame([(f["Concepto"], f["Texto"]) for f in resumen], columns=["Concepto", "Valor"]).set_index("Concepto"))
    serie_s = R.serie_clave(dv)
    serie_s = serie_s[serie_s["clave"] == "Sulfato"]
    eq_salida = tabla_equipos_salida()
    cargas_salida = A.leer_cargas(con)
    bit_salida = A.leer_bitacora(con)
    xls = INF.excel(resumen, mt, mp, vigentes, kpi, base, dv[~dv["valido"]], bit_salida, dv.drop(columns=["clave"]),
                    equipos=eq_salida, rangos=rangos, cargas=cargas_salida)
    htm = INF.html(resumen, mt, mp, vigentes, kpi.drop(columns=["Valor (número)"]), base, serie_s, CORTE,
                   equipos=eq_salida.drop(columns=["ID"]), rangos=rangos, limite=LIMITE,
                   generado_por=f"{ss['cuenta']['nombre']} ({ss['usuario']}, {ss['rol']})")
    sello = datetime.now().strftime("%Y%m%d_%H%M")
    d1, d2 = st.columns(2)
    d1.download_button("📊 Descargar informe Excel", xls, f"informe_el_torito_{sello}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
    d2.download_button("📄 Descargar informe HTML (imprimible a PDF)", htm.encode("utf-8"),
                       f"informe_el_torito_{sello}.html", "text/html", width="stretch")
    st.caption("El Excel incluye las hojas Resumen, Matriz tranque, Matriz plataforma, Indicadores, Alertas (con rango "
               "aceptado y desvío), Línea base, Rangos de alerta, Equipos, Cargas de la base, Datos inválidos, "
               "Bitácora y Datos validados. Los números y fechas se guardan como números y fechas.")

# ---------------------------------------------------------------------------
# Pie del sitio (debajo de todas las pestañas): autores, universidad y facultad, sin sección ni número de grupo
# ---------------------------------------------------------------------------
st.divider()
st.caption("Autores: " + ", ".join(R.AUTORES["autores"]) + "  \n" + R.pie_sitio())
