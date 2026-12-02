"""
Reglas del prototipo de monitoreo ambiental del tranque El Torito.

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026

Este módulo no depende de Streamlit: contiene la validación de datos,
la línea base, las alertas, los indicadores (KPI) y el cálculo de la
matriz de impactos. Así se puede probar con pytest (test_reglas.py).
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Autores (UNA sola constante: la usan la pantalla de ingreso, la barra lateral, el menú «About», las
# instrucciones, el informe HTML y el Excel; test_reglas.py verifica que los encabezados .py coincidan)
# ---------------------------------------------------------------------------
AUTORES = {
    "institucion": "Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1",
    "autores": ("Cristóbal Carreño", "Fernando Neculqueo", "Elliot Acevedo", "Benjamin Aballay", "Cristian Vergara"),
    "profesora": "Carolina Parodi",
    "anio": 2026,
    # para el pie del sitio (sin sección ni número de grupo)
    "universidad": "Universidad Tecnológica Metropolitana (UTEM) · Facultad de Ingeniería · Ingeniería Ambiental",
}


def pie_sitio() -> str:
    """Pie de página del sitio: universidad y facultad, profesora y año (sin sección ni grupo)."""
    return f"{AUTORES['universidad']} · Profesora: {AUTORES['profesora']} · {AUTORES['anio']}"


def lineas_autores() -> list:
    """Las cuatro líneas de autoría, tal como deben mostrarse."""
    return [AUTORES["institucion"], "Autores: " + ", ".join(AUTORES["autores"]),
            "Profesora: " + AUTORES["profesora"], f"Año: {AUTORES['anio']}"]


def autores_markdown() -> str:
    """Bloque Markdown para el menú «About», las instrucciones y los pies de página."""
    return "**Monitoreo ambiental · Tranque El Torito**  \n" + "  \n".join(lineas_autores())


# ---------------------------------------------------------------------------
# Constantes del proyecto (fuente: informe del grupo y RCA N.º 02/2020)
# ---------------------------------------------------------------------------
PUNTOS = ["Laguna AO-3", "Dren AO-1", "Pozo 8/A", "ET-0F"]
DESCRIPCION_PUNTOS = {
    "Laguna AO-3": "Laguna de aguas claras: agua del propio depósito (origen)",
    "Dren AO-1": "Dren de captación de infiltraciones (parte de la mitigación)",
    "Pozo 8/A": "Pozo de monitoreo de agua subterránea aguas abajo",
    "ET-0F": "Estero El Cobre: cuerpo receptor superficial",
}

# Parámetros clave de los indicadores K9, K10 y K11
CLAVES = ["pH", "Conductividad", "Sulfato"]
UNIDAD_CLAVE = {"pH": "unidad pH", "Conductividad": "uS/cm", "Sulfato": "mg/L"}
KPI_CLAVE = {"pH": "K9", "Conductividad": "K10", "Sulfato": "K11"}

LIMITE_SULFATO_ET0F = 250.0      # mg/L, límite de referencia de la RCA para ET-0F
# Fecha de corte oficial de la línea base: último dato REAL de la carga inicial (datos/torito_4_puntos.csv).
# Es fija: los datos que se carguen después se evalúan contra ella y pueden generar alertas.
CORTE_OFICIAL = pd.Timestamp("2022-09-27").date()
SULFATO_AGUA_NATURAL = 200.0     # mg/L, condición natural del acuífero según la RCA

COLUMNAS = ["fuente", "fecha", "punto", "parametro", "valor", "unidad",
            "calificador", "grupo", "simulado"]
OBLIGATORIAS = ["fecha", "punto", "parametro", "valor", "unidad"]

# Parámetros que pueden ser negativos por naturaleza (no se marcan como inválidos)
PUEDEN_SER_NEGATIVOS = {"Temperatura", "Error del Balance Iónico", "Potencial Redox"}

# Nombres simples aceptados en la carga y su equivalente en la base
ALIAS_PARAMETRO = {
    "ph": ("Potencial de Hidrógeno", "Parámetros de terreno"),
    "ph (terreno)": ("Potencial de Hidrógeno", "Parámetros de terreno"),
    "conductividad": ("Conductividad Eléctrica", "Parámetros de terreno"),
    "conductividad (terreno)": ("Conductividad Eléctrica", "Parámetros de terreno"),
    "sulfato": ("Sulfato", "Aniones mayoritarios"),
}
ALIAS_PUNTO = {
    "laguna": "Laguna AO-3", "laguna ao-3": "Laguna AO-3", "ao-3": "Laguna AO-3",
    "laguna tranque el torito": "Laguna AO-3",
    "dren": "Dren AO-1", "dren ao-1": "Dren AO-1", "ao-1": "Dren AO-1",
    "dren de captación de infiltraciones": "Dren AO-1",
    "pozo": "Pozo 8/A", "pozo 8/a": "Pozo 8/A", "pozo n 8/a": "Pozo 8/A", "pozo n°8/a": "Pozo 8/A",
    "et-0f": "ET-0F", "et0f": "ET-0F", "estero": "ET-0F",
}


# Color fijo por punto de monitoreo (el mismo en el dashboard, el informe HTML y los gráficos nuevos).
# Se evita el rojo, reservado para límites y alertas; los cuatro se leen sobre fondo claro y oscuro.
COLOR_PUNTO = {"Laguna AO-3": "#2E86DE", "Dren AO-1": "#E67E22", "Pozo 8/A": "#8E44AD", "ET-0F": "#16A085"}


# ---------------------------------------------------------------------------
# 0. Formato chileno de números y fechas (solo para MOSTRAR; el código usa punto decimal)
# ---------------------------------------------------------------------------
def _es_vacio(x) -> bool:
    if x is None or x is pd.NA or x is pd.NaT:
        return True
    try:
        return bool(pd.isna(x))
    except (TypeError, ValueError):
        return False


def fmt_num(x, dec: int | None = None, suf: str = "", miles: bool = True) -> str:
    """Número con coma decimal y punto de miles: 1234.5 -> "1.234,5".

    dec=None: hasta 3 decimales, sin ceros sobrantes (1234.5 -> "1.234,5"; 7.0 -> "7").
    dec=n: exactamente n decimales (fmt_num(211.2, 0) -> "211"). miles=False: sin separador de miles
    (para ID y años). Los vacíos se muestran como "—".
    """
    if _es_vacio(x):
        return "—"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if np.isinf(v):
        return "∞"
    if dec is None:
        t = f"{v:,.3f}".rstrip("0").rstrip(".")
    else:
        t = f"{v:,.{dec}f}"
    if t in ("-0", "-0.0"):
        t = t[1:]
    t = t.replace(",", "X").replace(".", ",").replace("X", "." if miles else "")
    return t + suf


def fmt_fecha(x, hora: bool = True) -> str:
    """Fecha como dd/mm/aaaa (con hh:mm si hora=True). Vacío -> "—"."""
    if _es_vacio(x) or (isinstance(x, str) and not x.strip()):
        return "—"
    t = pd.to_datetime(x, errors="coerce")
    if pd.isna(t):
        return str(x)
    return t.strftime("%d/%m/%Y %H:%M" if hora else "%d/%m/%Y")


# Columnas que se muestran sin separador de miles (identificadores y años)
COLUMNAS_SIN_MILES = {"id", "ID", "año", "Año", "anio", "n.º", "N.º"}


def vacios_como_texto(df: pd.DataFrame, decimales: dict | None = None, sin_miles=(), fechas_sin_hora=()):
    """Copia de df donde las columnas con celdas vacías pasan a texto con formato chileno y "—" en los vacíos.

    Streamlit muestra las celdas nulas como "None" aunque el Styler tenga na_rep; las demás columnas
    conservan su tipo (y su orden numérico al ordenar la tabla)."""
    fmts = _formateadores(df, decimales, sin_miles, fechas_sin_hora)
    d = df.copy()
    for c in d.columns:
        if d[c].isna().any():
            f = fmts.get(c)
            d[c] = ["—" if _es_vacio(v) else (f(v) if f else str(v)) for v in d[c]]
    return d


def formato_cl(df: pd.DataFrame, decimales: dict | None = None, sin_miles=(), fechas_sin_hora=()):
    """Styler de pandas con formato chileno para st.dataframe / st.table / informe.

    - float -> coma decimal y punto de miles (decimales por columna en 'decimales', si no hasta 3);
    - int -> punto de miles, salvo ID y años (COLUMNAS_SIN_MILES y 'sin_miles');
    - fechas -> dd/mm/aaaa hh:mm (o dd/mm/aaaa si la columna está en 'fechas_sin_hora').
    """
    return df.style.format(_formateadores(df, decimales, sin_miles, fechas_sin_hora), na_rep="—")


def _formateadores(df: pd.DataFrame, decimales: dict | None = None, sin_miles=(), fechas_sin_hora=()) -> dict:
    """Función de formato chileno para cada columna de df (ver formato_cl)."""
    decimales = decimales or {}
    sin = COLUMNAS_SIN_MILES | set(sin_miles)
    formatos = {}
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_bool_dtype(s):
            formatos[c] = lambda v: "Sí" if v is True or v == 1 else ("No" if v is False or v == 0 else "—")
        elif pd.api.types.is_datetime64_any_dtype(s):
            formatos[c] = (lambda v, h=c not in fechas_sin_hora: fmt_fecha(v, hora=h))
        elif pd.api.types.is_numeric_dtype(s):
            entero = pd.api.types.is_integer_dtype(s)
            formatos[c] = (lambda v, d=(0 if entero else decimales.get(c)), m=(c not in sin):
                           fmt_num(v, d, miles=m))
        else:
            # columnas mixtas (texto y números, o con vacíos): vacíos como "—" y números con formato chileno
            formatos[c] = (lambda v, d=decimales.get(c), m=(c not in sin):
                           "—" if _es_vacio(v) else
                           ("Sí" if v is True else "No" if v is False else
                            fmt_num(v, d, miles=m) if isinstance(v, (int, float, np.integer, np.floating))
                            else v))
    return formatos


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def normalizar_unidad(u) -> str:
    if u is None or (isinstance(u, float) and np.isnan(u)):
        return ""
    return str(u).strip().lower().replace("µ", "u").replace("μ", "u").replace(" ", "")


# ---------------------------------------------------------------------------
# 1. Carga y normalización (variables de ingreso)
# ---------------------------------------------------------------------------
def normalizar(df: pd.DataFrame, fuente_por_defecto: str = "Carga manual") -> pd.DataFrame:
    """Lleva un DataFrame cargado al formato interno. Lanza ValueError si faltan columnas."""
    df = df.copy()
    df.columns = [_sin_tildes(str(c)).strip().lower() for c in df.columns]
    faltan = [c for c in OBLIGATORIAS if c not in df.columns]
    if faltan:
        raise ValueError("Faltan columnas obligatorias: " + ", ".join(faltan))
    if df.empty:
        raise ValueError("El archivo no tiene filas de datos.")

    if "fuente" not in df.columns:
        df["fuente"] = fuente_por_defecto
    if "calificador" not in df.columns:
        df["calificador"] = "Igual"
    if "grupo" not in df.columns:
        df["grupo"] = ""
    if "simulado" not in df.columns:
        df["simulado"] = 0

    # Puntos: se aceptan alias. Los vacíos (NaN o "") quedan como "" y validar() los marca "Punto vacío".
    df["punto"] = [ALIAS_PUNTO.get(p.lower(), p) for p in (texto_limpio(x) for x in df["punto"])]

    # Parámetros: se aceptan nombres simples (pH, Conductividad, Sulfato)
    def _param(row):
        clave = str(row["parametro"]).strip().lower()
        if clave in ALIAS_PARAMETRO:
            nombre, grupo = ALIAS_PARAMETRO[clave]
            return pd.Series([nombre, row["grupo"] if str(row["grupo"]).strip() else grupo])
        return pd.Series([str(row["parametro"]).strip(), row["grupo"]])

    df[["parametro", "grupo"]] = df.apply(_param, axis=1)
    df["fecha"] = leer_fechas(df["fecha"])
    # Texto con coma decimal y/o punto de miles ("7,5", "2.950", "1.400,5") -> número (ver a_numero)
    df["valor"] = pd.to_numeric(df["valor"].map(lambda v: a_numero(v) if isinstance(v, str) else v), errors="coerce")
    df["calificador"] = df["calificador"].fillna("Igual").astype(str).str.strip()
    df["simulado"] = pd.to_numeric(df["simulado"], errors="coerce").fillna(0).astype(int)
    df["fuente"] = df["fuente"].fillna(fuente_por_defecto).astype(str)
    df["unidad"] = df["unidad"].fillna("").astype(str)
    df["grupo"] = df["grupo"].fillna("").astype(str)
    return df[COLUMNAS]


def leer_fechas(serie: pd.Series) -> pd.Series:
    """Fechas ISO (AAAA-MM-DD) primero; el resto se lee con el día primero (dd/mm/aaaa, formato chileno).

    No se usa dayfirst=True sobre todo: con format="mixed" invierte día y mes también en fechas ISO.
    """
    if pd.api.types.is_datetime64_any_dtype(serie):
        return serie
    iso = pd.to_datetime(serie, format="ISO8601", errors="coerce")
    resto = iso.isna() & serie.notna()
    if resto.any():
        iso = iso.copy()
        iso[resto] = pd.to_datetime(serie[resto].astype(str), format="mixed", dayfirst=True, errors="coerce")
    return iso


def fin_del_dia(corte) -> pd.Timestamp:
    """Primer instante del día siguiente al corte: la línea base incluye todo el día del corte."""
    return pd.Timestamp(corte).normalize() + pd.Timedelta(days=1)


def texto_limpio(v) -> str:
    """Texto sin espacios; los vacíos (None, NaN, "") se devuelven como ""."""
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA or v is pd.NaT:
        return ""
    return str(v).strip()


# Punto de miles sin coma: 1 a 3 dígitos (sin cero inicial) seguidos de grupos ".ddd" ("2.950", "12.345.678")
_SOLO_MILES = re.compile(r"^[+-]?[1-9]\d{0,2}(\.\d{3})+$")


def a_numero(v):
    """Convierte a número un texto con formato chileno o internacional. Devuelve NaN si no se puede.

    - Si tiene coma, la coma es decimal y los puntos son de miles: "1.400,5" -> 1400.5; "0,02" -> 0.02.
    - Si no tiene coma y es de la forma 2.950 / 12.345.678, los puntos son de miles: "2.950" -> 2950.
    - En otro caso el punto es decimal: "7.4" -> 7.4; "0.02" -> 0.02; "2900.0" -> 2900.
    Ambigüedad: "1.234" sin coma se lee como 1234 (miles), no como 1,234 (ver README).
    """
    if isinstance(v, str):
        t = v.strip().replace(" ", "").replace(" ", "")
        if t == "":
            return np.nan
        if "," in t:
            t = t.replace(".", "").replace(",", ".")
        elif _SOLO_MILES.match(t):
            t = t.replace(".", "")
        v = t
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


# --------------------------- lectura de archivos y carga múltiple ---------------------------
def leer_archivo(nombre: str, datos: bytes) -> pd.DataFrame:
    """Lee un CSV (separador , o ; y codificación UTF-8 o latin-1) o un Excel. Errores en español."""
    import csv
    import io
    if nombre.lower().endswith(".csv"):
        if not datos.strip():
            raise ValueError("El archivo está vacío.")
        for codificacion in ("utf-8-sig", "latin-1"):
            try:
                return pd.read_csv(io.BytesIO(datos), sep=None, engine="python", encoding=codificacion)
            except UnicodeDecodeError:
                continue
            except pd.errors.EmptyDataError:
                raise ValueError("El archivo está vacío.")
            except (pd.errors.ParserError, csv.Error) as e:
                raise ValueError(f"No se pudo leer el CSV; revise el separador y las comillas ({e}).")
    if nombre.lower().endswith((".xlsx", ".xls")):
        try:
            return pd.read_excel(io.BytesIO(datos))
        except Exception:
            raise ValueError("No se pudo leer el archivo Excel: está dañado o no es un .xlsx válido.")
    raise ValueError("Formato no admitido: use un archivo .csv o .xlsx.")


def preparar_carga(archivos, existentes: pd.DataFrame):
    """Prepara la carga de varios archivos a la vez.

    archivos: lista de (nombre, bytes). existentes: registros ya guardados (columnas COLUMNAS).
    Devuelve (resumen, nuevos, chequeo):
      - resumen: una fila por archivo con registros leídos, inválidos y el error (si no se pudo leer);
      - nuevos: dict {nombre: DataFrame normalizado} solo con los archivos que se pudieron leer;
      - chequeo: vista previa combinada validada contra la base y entre los propios archivos.
    Un archivo con error (de cualquier tipo) no impide cargar los demás: el error queda en su fila, en español.
    La columna 'observaciones' resume los motivos de los registros inválidos de cada archivo.
    """
    filas, nuevos = [], {}
    for nombre, datos in archivos:
        try:
            nuevos[nombre] = normalizar(leer_archivo(nombre, datos), fuente_por_defecto=nombre)
        except ValueError as e:
            error = str(e)
        except Exception as e:  # noqa: BLE001 — un archivo raro nunca debe mostrar un traceback
            error = (f"No se pudo procesar el archivo ({type(e).__name__}). Revise que tenga las columnas y el "
                     "formato de la plantilla.")
        else:
            error = ""
        filas.append({"archivo": nombre, "registros leídos": len(nuevos[nombre]) if not error else 0,
                      "inválidos": 0, "observaciones": "", "error": error})
    chequeo = pd.DataFrame(columns=COLUMNAS + ["archivo", "valido", "motivo"])
    if nuevos:
        combinado = pd.concat([d.assign(archivo=n) for n, d in nuevos.items()], ignore_index=True)
        base = existentes[COLUMNAS].assign(archivo="")
        chequeo = validar(pd.concat([base, combinado], ignore_index=True)).tail(len(combinado))
        for f in filas:
            inv = chequeo[(chequeo["archivo"] == f["archivo"]) & ~chequeo["valido"]]
            f["inválidos"] = len(inv)
            f["observaciones"] = "; ".join(dict.fromkeys(m for ms in inv["motivo"] for m in ms.split("; ") if m))
    columnas = ["archivo", "registros leídos", "inválidos", "observaciones", "error"]
    return pd.DataFrame(filas, columns=columnas), nuevos, chequeo


# --------------------------- ingreso de campaña ---------------------------
# Parámetros de campaña que se muestran primero y su nombre en la base, grupo y unidad
CAMPANA_PRIMEROS = {
    "pH": ("Potencial de Hidrógeno", "Parámetros de terreno", "unidad pH"),
    "Conductividad": ("Conductividad Eléctrica", "Parámetros de terreno", "uS/cm"),
    "Sulfato": ("Sulfato", None, None),
    "Temperatura": ("Temperatura", "Parámetros de terreno", None),
}


def catalogo_parametros(registros: pd.DataFrame) -> pd.DataFrame:
    """Catálogo de parámetros para el ingreso de campaña, construido con los datos de la base.

    Columnas: etiqueta (lo que ve el usuario), parametro (nombre en la base), grupo y unidad
    (los que predominan en la base). pH, conductividad y temperatura van como "Parámetros de terreno".
    Orden: pH, Conductividad, Sulfato, Temperatura y luego el resto en orden alfabético.
    """
    d = registros[registros["parametro"].astype(str).str.strip() != ""]

    def predominante(serie):
        s = serie.dropna().astype(str)
        s = s[s.str.strip() != ""]
        return s.value_counts().idxmax() if len(s) else ""

    filas = []
    usados = set()
    for etiqueta, (nombre, grupo, unidad) in CAMPANA_PRIMEROS.items():
        g = d[d["parametro"] == nombre]
        if grupo:
            g_t = g[g["grupo"] == grupo]
            g = g_t if len(g_t) else g
        filas.append({"etiqueta": etiqueta, "parametro": nombre,
                      "grupo": grupo or predominante(g["grupo"]),
                      "unidad": unidad or predominante(g["unidad"])})
        usados.add(nombre)
    for nombre in sorted(set(d["parametro"]) - usados, key=lambda s: _sin_tildes(s).lower()):
        g = d[d["parametro"] == nombre]
        filas.append({"etiqueta": nombre, "parametro": nombre, "grupo": predominante(g["grupo"]),
                      "unidad": predominante(g["unidad"])})
    return pd.DataFrame(filas)


def registros_campana(punto: str, fecha_hora, filas: pd.DataFrame, simulado: bool, catalogo: pd.DataFrame,
                      fuente: str = "Ingreso de campaña") -> pd.DataFrame:
    """Convierte la tabla de la campaña (columnas Parámetro y Valor) en registros (formato COLUMNAS).

    Se ignoran las filas sin parámetro o sin valor. Todas comparten punto, fecha y hora. Acepta coma decimal.
    Un valor escrito que no es número se conserva como vacío (queda inválido al validar).
    """
    cat = catalogo.set_index("etiqueta")
    salida = []
    for _, f in filas.iterrows():
        etiqueta = f.get("Parámetro")
        texto = f.get("Valor")
        if etiqueta is None or (isinstance(etiqueta, float) and np.isnan(etiqueta)) or str(etiqueta).strip() == "":
            continue
        if texto is None or (isinstance(texto, float) and np.isnan(texto)) or str(texto).strip() == "":
            continue
        info = cat.loc[etiqueta]
        salida.append({"fuente": fuente, "fecha": pd.Timestamp(fecha_hora), "punto": punto,
                       "parametro": info["parametro"], "valor": a_numero(texto), "unidad": info["unidad"],
                       "calificador": "Igual", "grupo": info["grupo"], "simulado": int(bool(simulado))})
    return pd.DataFrame(salida, columns=COLUMNAS)


def parametro_clave(parametro: str, grupo: str):
    """Devuelve 'pH', 'Conductividad' o 'Sulfato' si el registro alimenta K9-K11."""
    if parametro == "Potencial de Hidrógeno" and grupo == "Parámetros de terreno":
        return "pH"
    if parametro == "Conductividad Eléctrica" and grupo == "Parámetros de terreno":
        return "Conductividad"
    if parametro == "Sulfato":
        return "Sulfato"
    return None


# ---------------------------------------------------------------------------
# 2. Validación (K1) y calidad de datos
# ---------------------------------------------------------------------------
def validar(df: pd.DataFrame) -> pd.DataFrame:
    """Agrega las columnas 'valido', 'motivo', 'anomalo', 'clave'.

    Inválido = falta un campo obligatorio, copia repetida exacta, unidad atípica,
    pH fuera de 0-14 o concentración negativa. Un valor anómalo NO es inválido:
    se marca para revisión.
    """
    d = df.copy().reset_index(drop=True)
    motivos = [[] for _ in range(len(d))]

    # a) campos obligatorios
    for i in d.index[d["fecha"].isna()]:
        motivos[i].append("Fecha no reconocida")
    puntos = [texto_limpio(p) for p in d["punto"]]
    for i, p in zip(d.index, puntos):
        if p == "":
            motivos[i].append("Punto vacío")
        elif p not in PUNTOS:
            motivos[i].append(f"Punto desconocido ({p})")
    falta = d["valor"].isna() | (d["parametro"].astype(str).str.strip() == "")
    for i in d.index[falta]:
        motivos[i].append("Campo obligatorio vacío o no numérico")

    # b) copias repetidas exactas (se conserva la primera)
    llave = ["fuente", "punto", "fecha", "parametro", "valor", "unidad", "calificador", "grupo"]
    dup = d.duplicated(subset=llave, keep="first")
    for i in d.index[dup]:
        motivos[i].append("Copia repetida exacta")

    # c) unidad atípica: distinta de la unidad predominante del parámetro
    un = d["unidad"].map(normalizar_unidad)
    predominante = un.groupby(d["parametro"]).agg(lambda x: x.value_counts().idxmax() if len(x) else "")
    for i in d.index:
        p = d.at[i, "parametro"]
        clave = parametro_clave(p, d.at[i, "grupo"])
        esperada = normalizar_unidad(UNIDAD_CLAVE[clave]) if clave else predominante.get(p, "")
        if esperada and un.iat[i] and un.iat[i] != esperada:
            motivos[i].append(f"Unidad atípica ({d.at[i, 'unidad']}; se espera {esperada})")

    # d) pH fuera de rango y e) negativos
    es_ph = d["parametro"] == "Potencial de Hidrógeno"
    for i in d.index[es_ph & ((d["valor"] < 0) | (d["valor"] > 14))]:
        motivos[i].append("pH fuera del rango 0-14")
    neg = (d["valor"] < 0) & ~d["parametro"].isin(PUEDEN_SER_NEGATIVOS) & ~es_ph
    for i in d.index[neg]:
        motivos[i].append("Concentración negativa")

    d["motivo"] = ["; ".join(m) for m in motivos]
    d["valido"] = d["motivo"] == ""
    d["clave"] = [parametro_clave(p, g) for p, g in zip(d["parametro"], d["grupo"])]

    # Anomalía: conductividad de terreno muy distinta de la de laboratorio del mismo día
    d["anomalo"] = ""
    lab = d[(d["parametro"] == "Conductividad Eléctrica") & (d["clave"].isna()) & d["valido"]]
    lab_dia = lab.assign(dia=lab["fecha"].dt.date).groupby(["punto", "dia"])["valor"].median()
    terreno = d.index[(d["clave"] == "Conductividad") & d["valido"]]
    for i in terreno:
        k = (d.at[i, "punto"], d.at[i, "fecha"].date())
        if k in lab_dia.index and lab_dia[k] > 0:
            razon = d.at[i, "valor"] / lab_dia[k]
            if razon < 0.2 or razon > 5:
                d.at[i, "anomalo"] = (f"Conductividad de terreno ({fmt_num(d.at[i, 'valor'])}) muy distinta "
                                      f"de la de laboratorio del mismo día ({fmt_num(lab_dia[k])}); en revisión")
    return d


def k1(dv: pd.DataFrame) -> float:
    """K1 = registros válidos / registros cargados x 100."""
    return 100.0 * dv["valido"].sum() / len(dv) if len(dv) else float("nan")


def k1_por_punto(dv: pd.DataFrame) -> pd.DataFrame:
    t = dv.groupby("punto").agg(registros=("valido", "size"), invalidos=("valido", lambda x: (~x).sum()))
    t["K1 (%)"] = 100 * (t["registros"] - t["invalidos"]) / t["registros"]
    tot = pd.DataFrame({"registros": [t["registros"].sum()], "invalidos": [t["invalidos"].sum()]},
                       index=["Total"])
    tot["K1 (%)"] = 100 * (tot["registros"] - tot["invalidos"]) / tot["registros"]
    return pd.concat([t, tot]).round({"K1 (%)": 1})


def serie_clave(dv: pd.DataFrame) -> pd.DataFrame:
    """Mediciones válidas de pH, conductividad y sulfato, cuantificadas y sin anomalías.

    'Menor a' (bajo el límite de detección) no entra al cálculo de rangos.
    'Mayor a' de la planilla AG1 se trata como valor cuantificado (ver informe).
    """
    s = dv[dv["valido"] & dv["clave"].notna() & (dv["anomalo"] == "")
           & dv["calificador"].isin(["Igual", "Mayor a"])]
    return s.sort_values("fecha")


PARAMETROS_DE_ALERTA = {"Potencial de Hidrógeno", "Conductividad Eléctrica", "Sulfato"}


def otros_parametros(dv: pd.DataFrame) -> list:
    """Parámetros con datos válidos que no generan alertas (solo visualización), en orden alfabético."""
    s = dv[dv["valido"] & ~dv["parametro"].isin(PARAMETROS_DE_ALERTA)]
    return sorted(s["parametro"].dropna().unique(), key=lambda x: _sin_tildes(str(x)).lower())


def serie_parametro(dv: pd.DataFrame, parametro: str, puntos) -> pd.DataFrame:
    """Valores válidos de un parámetro cualquiera en los puntos elegidos (solo visualización).

    Agrega la columna 'bajo_limite' (calificador "Menor a": el valor es el límite de detección).
    """
    s = dv[dv["valido"] & (dv["parametro"] == parametro) & dv["punto"].isin(puntos)].copy()
    s["bajo_limite"] = s["calificador"].eq("Menor a")
    return s.sort_values("fecha")


def unidad_predominante(dv: pd.DataFrame, parametro: str) -> str:
    u = dv.loc[dv["parametro"] == parametro, "unidad"].dropna().astype(str)
    u = u[u.str.strip() != ""]
    return u.value_counts().idxmax() if len(u) else ""


def meses_sin_datos(dv: pd.DataFrame) -> pd.DataFrame:
    """Meses sin ninguna medición válida de parámetros clave, por punto."""
    s = serie_clave(dv)
    if s.empty:
        return pd.DataFrame(columns=["punto", "mes"])
    meses = pd.period_range(s["fecha"].min().to_period("M"), s["fecha"].max().to_period("M"), freq="M")
    filas = []
    for p in PUNTOS:
        con = set(s.loc[s["punto"] == p, "fecha"].dt.to_period("M"))
        filas += [{"punto": p, "mes": str(m)} for m in meses if m not in con]
    return pd.DataFrame(filas)


# ---------------------------------------------------------------------------
# 3. Línea base, tendencias y alertas
# ---------------------------------------------------------------------------
def linea_base(dv: pd.DataFrame, corte=None) -> pd.DataFrame:
    """Mínimo, mediana y máximo por punto y parámetro, con datos reales hasta 'corte'."""
    s = serie_clave(dv)
    s = s[s["simulado"] == 0]
    if corte is not None:
        s = s[s["fecha"] < fin_del_dia(corte)]
    b = s.groupby(["punto", "clave"])["valor"].agg(n="count", minimo="min", mediana="median", maximo="max")
    return b.reset_index()


def tendencias(dv: pd.DataFrame) -> pd.DataFrame:
    """Pendiente (unidades/año) y variación entre la primera y la última medición. Descriptivo."""
    filas = []
    for (p, c), g in serie_clave(dv).groupby(["punto", "clave"]):
        if len(g) < 3:
            continue
        x = (g["fecha"] - g["fecha"].min()).dt.days.values / 365.25
        pend = np.polyfit(x, g["valor"].values, 1)[0] if x.max() > 0 else np.nan
        var = 100 * (g["valor"].iloc[-1] - g["valor"].iloc[0]) / g["valor"].iloc[0]
        filas.append({"punto": p, "parametro": c, "n": len(g), "pendiente_por_año": round(pend, 2),
                      "variación_primera_a_última_%": round(var, 1),
                      "tendencia_lineal": "al alza" if pend > 0 else "a la baja"})
    return pd.DataFrame(filas)


def id_alerta(punto, clave, fecha, tipo) -> str:
    base = f"{punto}|{clave}|{pd.Timestamp(fecha).isoformat()}|{tipo}"
    return hashlib.sha1(base.encode()).hexdigest()[:10]


MIN_DATOS_RANGO = 3   # mínimo de mediciones de la línea base para emitir alertas de Revisión


def rango_ampliado(minimo: float, maximo: float, margen_pct: float):
    """Rango histórico ampliado por el margen (% de su ancho; si el ancho es 0, % del máximo)."""
    ancho = (maximo - minimo) if maximo > minimo else abs(maximo)
    tol = ancho * margen_pct / 100.0
    return minimo - tol, maximo + tol


def rango_calidad(motivo: str, clave: str):
    """Rango válido de un dato inválido, cuando el motivo es un rango (si no, (None, None))."""
    motivo = motivo or ""
    if "pH fuera del rango" in motivo:
        return 0.0, 14.0
    if "Concentración negativa" in motivo:
        return 0.0, None
    return None, None


COLUMNAS_ALERTA = ["tipo", "punto", "parametro", "fecha", "valor", "criterio", "simulado",
                   "rango_min", "rango_max", "unidad"]


def generar_alertas(dv: pd.DataFrame, corte, margen_pct: float = 10.0,
                    limite_et0f: float = LIMITE_SULFATO_ET0F) -> pd.DataFrame:
    """Evalúa las mediciones posteriores a 'corte' contra la línea base hasta 'corte'.

    Tipos de alerta (umbral justificado):
      - "Posible superación normativa": sulfato en ET-0F sobre 250 mg/L (límite RCA).
      - "Revisión": valor fuera del rango histórico del punto, ampliado en 'margen_pct' %.
      - "Calidad del dato": registro inválido o anómalo posterior al corte.
    Una alerta de revisión indica la necesidad de revisar, no un incumplimiento.
    Cada alerta lleva el rango que debía cumplir el valor (rango_min, rango_max, unidad), el mismo que se
    usó para decidir: así queda guardado al emitirla aunque después cambien el margen o la línea base.
    """
    base = linea_base(dv, corte).set_index(["punto", "clave"])
    corte = fin_del_dia(corte)
    s = serie_clave(dv)
    nuevos = s[s["fecha"] >= corte]
    filas = []
    for _, r in nuevos.iterrows():
        p, c, v = r["punto"], r["clave"], r["valor"]
        if p == "ET-0F" and c == "Sulfato" and v > limite_et0f:
            filas.append(dict(tipo="Posible superación normativa", punto=p, parametro=c, fecha=r["fecha"],
                              valor=v, criterio=(f"Sulfato {fmt_num(v)} mg/L > límite RCA de "
                                                 f"{fmt_num(limite_et0f)} mg/L en ET-0F"),
                              simulado=r["simulado"], rango_min=None, rango_max=float(limite_et0f),
                              unidad=UNIDAD_CLAVE[c]))
            continue
        if (p, c) not in base.index or base.loc[(p, c), "n"] < MIN_DATOS_RANGO:
            continue
        lo, hi = base.loc[(p, c), "minimo"], base.loc[(p, c), "maximo"]
        r_lo, r_hi = rango_ampliado(lo, hi, margen_pct)
        if v < r_lo or v > r_hi:
            filas.append(dict(tipo="Revisión", punto=p, parametro=c, fecha=r["fecha"], valor=v,
                              criterio=(f"{fmt_num(v)} fuera del rango histórico [{fmt_num(lo)}; {fmt_num(hi)}] "
                                        f"(+/- {fmt_num(margen_pct)} % del ancho)"),
                              simulado=r["simulado"], rango_min=float(r_lo), rango_max=float(r_hi),
                              unidad=UNIDAD_CLAVE[c]))
    # calidad del dato posterior al corte
    q = dv[(dv["fecha"] >= corte) & (~dv["valido"] | (dv["anomalo"] != "")) & dv["clave"].notna()]
    for _, r in q.iterrows():
        r_lo, r_hi = rango_calidad(r["motivo"], r["clave"])
        filas.append(dict(tipo="Calidad del dato", punto=r["punto"], parametro=r["clave"], fecha=r["fecha"],
                          valor=r["valor"], criterio=r["motivo"] or r["anomalo"], simulado=r["simulado"],
                          rango_min=r_lo, rango_max=r_hi,
                          unidad=UNIDAD_CLAVE[r["clave"]] if (r_lo is not None or r_hi is not None) else None))
    a = pd.DataFrame(filas, columns=COLUMNAS_ALERTA)
    if not a.empty:
        a.insert(0, "id", [id_alerta(*x) for x in zip(a["punto"], a["parametro"], a["fecha"], a["tipo"])])
    else:
        a.insert(0, "id", [])
    return a


def rangos_vigentes(base: pd.DataFrame, margen_pct: float, limite_et0f: float = LIMITE_SULFATO_ET0F) -> pd.DataFrame:
    """Tabla "Rangos de alerta vigentes": por punto y parámetro, el rango histórico, el rango ampliado por el
    margen (el que decide las alertas de Revisión) y el límite normativo si existe."""
    filas = []
    b = base.set_index(["punto", "clave"]) if not base.empty else None
    for p in PUNTOS:
        for c in CLAVES:
            fila = {"Punto": p, "Parámetro": c, "Unidad": UNIDAD_CLAVE[c], "N.º datos": 0,
                    "Mínimo histórico": np.nan, "Máximo histórico": np.nan,
                    "Rango ampliado (mín.)": np.nan, "Rango ampliado (máx.)": np.nan,
                    "Límite normativo": np.nan, "Observación": ""}
            if b is not None and (p, c) in b.index:
                lo, hi, n = b.loc[(p, c), "minimo"], b.loc[(p, c), "maximo"], int(b.loc[(p, c), "n"])
                fila.update({"N.º datos": n, "Mínimo histórico": lo, "Máximo histórico": hi})
                if n >= MIN_DATOS_RANGO:
                    r_lo, r_hi = rango_ampliado(lo, hi, margen_pct)
                    fila.update({"Rango ampliado (mín.)": r_lo, "Rango ampliado (máx.)": r_hi})
                else:
                    fila["Observación"] = f"Menos de {MIN_DATOS_RANGO} datos: no emite alertas de Revisión"
            else:
                fila["Observación"] = "Sin datos en la línea base"
            if p == "ET-0F" and c == "Sulfato":
                fila["Límite normativo"] = float(limite_et0f)
                fila["Observación"] = (fila["Observación"] + "; " if fila["Observación"] else "") + \
                    "Límite RCA N.º 02/2020 (máximo)"
            filas.append(fila)
    return pd.DataFrame(filas)


def texto_rango(rmin, rmax, unidad=None) -> str:
    """'12,3 – 250 mg/L', '≤ 250 mg/L', '≥ 0 mg/L' o '—' si la alerta no tiene rango guardado."""
    u = f" {unidad}" if unidad and not _es_vacio(unidad) and str(unidad).strip() else ""
    lo, hi = (None if _es_vacio(rmin) else float(rmin)), (None if _es_vacio(rmax) else float(rmax))
    if lo is None and hi is None:
        return "—"
    if lo is None:
        return f"≤ {fmt_num(hi)}{u}"
    if hi is None:
        return f"≥ {fmt_num(lo)}{u}"
    return f"{fmt_num(lo)} – {fmt_num(hi)}{u}"


def desvio(valor, rmin, rmax, tipo: str = ""):
    """Cuánto se pasó el valor del rango aceptado: (unidades, %). (nan, nan) si no hay rango o valor.

    - Bajo el mínimo: negativo (valor − mínimo); sobre el máximo: positivo (valor − máximo); dentro: 0.
    - El % es relativo al límite que se pasó.
    - "Capacidad de la base": el rango guardado es el rango de uso en que entró (p. ej. 70–90 %); el desvío
      es cuánto supera el límite inferior de ese rango (el fin del rango Estable).
    """
    if _es_vacio(valor):
        return np.nan, np.nan
    v = float(valor)
    lo, hi = (None if _es_vacio(rmin) else float(rmin)), (None if _es_vacio(rmax) else float(rmax))
    if lo is None and hi is None:
        return np.nan, np.nan
    if tipo == TIPO_CAPACIDAD and lo is not None:
        ref = lo
    elif hi is not None and v > hi:
        ref = hi
    elif lo is not None and v < lo:
        ref = lo
    else:
        return 0.0, 0.0
    d = v - ref
    return d, (100.0 * d / abs(ref) if ref != 0 else np.nan)


def columnas_rango_alertas(alertas: pd.DataFrame) -> pd.DataFrame:
    """Agrega 'Rango aceptado', 'Desvío' (texto), 'desvio' y 'desvio_pct' (números) a una tabla de alertas.

    Las alertas antiguas, sin rango guardado, muestran '—' (no se inventan rangos)."""
    a = alertas.copy()
    for c in ("rango_min", "rango_max", "unidad"):
        if c not in a.columns:
            a[c] = None
    a["valor"] = pd.to_numeric(a["valor"], errors="coerce")
    a["Rango aceptado"] = [texto_rango(lo, hi, u) for lo, hi, u in zip(a["rango_min"], a["rango_max"], a["unidad"])]
    dd = [desvio(v, lo, hi, t) for v, lo, hi, t in zip(a["valor"], a["rango_min"], a["rango_max"], a["tipo"])]
    a["desvio"] = [x[0] for x in dd]
    a["desvio_pct"] = [x[1] for x in dd]

    def _txt(d, p, u):
        if _es_vacio(d):
            return "—"
        uu = f" {u}" if u and not _es_vacio(u) and u != "%" else (" pp" if u == "%" else "")
        signo = "+" if d > 0 else ""
        return f"{signo}{fmt_num(d)}{uu}" + ("" if _es_vacio(p) else f" ({signo}{fmt_num(p, 1)} %)")
    a["Desvío"] = [_txt(d, p, u) for d, p, u in zip(a["desvio"], a["desvio_pct"], a["unidad"])]
    return a


ESTADOS = ["Abierta", "Revisada", "Acción registrada", "Cerrada"]


def k2_k3(alertas: pd.DataFrame):
    """K2 = promedio de horas entre emisión y acción; K3 = cerradas con verificación / emitidas x 100."""
    if alertas is None or alertas.empty:
        return float("nan"), float("nan")
    em = pd.to_datetime(alertas["emitida"], errors="coerce")
    ac = pd.to_datetime(alertas["fecha_accion"], errors="coerce")
    horas = ((ac - em).dt.total_seconds() / 3600).dropna()
    k2 = horas.mean() if len(horas) else float("nan")
    cerradas = ((alertas["estado"] == "Cerrada") & alertas["verificacion"].fillna("").astype(str).str.strip().ne("")).sum()
    k3 = 100.0 * cerradas / len(alertas)
    return k2, k3


# ---------------------------------------------------------------------------
# 4. Matriz de impactos calculada según los datos de ingreso
# ---------------------------------------------------------------------------
def prioridad(p: float) -> str:
    if p <= 4:
        return "Baja"
    if p <= 6:
        return "Media"
    return "Alta"


def prioridad_ponderada(p2: float) -> str:
    """Escala de sensibilidad P' = 2M + E + D (rango 4 a 12)."""
    if p2 <= 6:
        return "Baja"
    if p2 <= 9:
        return "Media"
    return "Alta"


def variables_desde_datos(dv: pd.DataFrame) -> dict:
    """Variables de la matriz principal que se calculan con los datos de agua."""
    s = serie_clave(dv)
    ph = s[s["clave"] == "pH"]["valor"]
    pozo = s[(s["punto"] == "Pozo 8/A") & (s["clave"] == "Sulfato")]["valor"]
    et = s[(s["punto"] == "ET-0F") & (s["clave"] == "Sulfato")]["valor"]
    return {
        "ph_min": float(ph.min()) if len(ph) else np.nan,
        "sulfato_pozo_mediana": float(pozo.median()) if len(pozo) else np.nan,
        "sulfato_et0f_max": float(et.max()) if len(et) else np.nan,
    }


def m_por_umbral(valor, u1, u2, ascendente=True) -> int:
    """1, 2 o 3 según dos umbrales. ascendente=False para variables donde menor es peor (pH)."""
    if valor is None or np.isnan(valor):
        return 2  # sin dato: se asume moderado y se informa
    if ascendente:
        return 1 if valor <= u1 else (2 if valor <= u2 else 3)
    return 1 if valor >= u1 else (2 if valor >= u2 else 3)


# Matriz principal: (ID, actividad, componente, aspecto, impacto, N.º RCA, E, D, M por defecto, regla)
MATRIZ_TRANQUE = [
    ("T1", "AT1", "Agua y suelo", "Posible generación de acidez del relave", "Alteración de la calidad del agua y del suelo", "—", 2, 3, 1, "ph"),
    ("T2", "AT2", "Agua subterránea", "Infiltración de agua de contacto hacia el acuífero", "Deterioro de la calidad del agua subterránea", "8", 2, 3, 3, "pozo"),
    ("T3", "AT2", "Agua superficial", "Llegada de las infiltraciones al estero El Cobre", "Alteración de la calidad del agua superficial", "9", 2, 3, 2, "et0f"),
    ("T4", "AT2", "Fauna (peces)", "Metales y sales en el agua del estero", "Alteración de la ictiofauna nativa", "10", 2, 3, 2, "et0f"),
    ("T5", "AT1", "Fauna (aves)", "Espejo de agua que atrae aves acuáticas", "Afectación y mortalidad de aves acuáticas", "6", 2, 3, 2, None),
    ("T6", "AT3", "Suelo", "Ocupación de terreno por la cubeta y las obras", "Pérdida de suelo de capacidad de uso II y III", "1", 1, 3, 2, None),
    ("T7", "AT3", "Flora", "Corta de vegetación nativa", "Pérdida de bosque nativo de preservación", "2", 1, 3, 2, None),
    ("T8", "AT3", "Flora", "Corta de vegetación nativa", "Pérdida de matorral singular", "3", 1, 3, 1, None),
    ("T9", "AT3", "Flora", "Corta de individuos en categoría de conservación", "Afectación de guayacán y naranjillo", "4", 1, 3, 1, None),
    ("T10", "AT3", "Fauna", "Movimiento de tierra y avance de la cubeta", "Afectación de fauna de baja movilidad", "5", 1, 3, 2, None),
    ("T11", "AT3", "Fauna", "Remoción de vegetación nativa", "Pérdida de hábitat de fauna silvestre", "7", 1, 3, 2, None),
    ("T12", "AT4", "Medio humano", "Presencia del depósito y antecedente de colapsos en 1965", "Percepción de riesgo en la población", "11", 2, 3, 2, None),
]

# Matriz complementaria: (ID, actividad, componente, aspecto, impacto, signo, E, D, M por defecto, regla)
MATRIZ_PLATAFORMA = [
    ("R1", "A1", "Clima", "Emisiones de fabricación y transporte de los equipos", "Contribución al cambio climático", "−", 3, 3, 1, "equipos"),
    ("R2", "A1", "Recursos", "Demanda de metales, plásticos, circuitos y baterías", "Agotamiento de recursos materiales", "−", 3, 3, 1, "equipos"),
    ("R3", "A2", "Clima", "Consumo de electricidad de notebooks y router", "Contribución al cambio climático", "−", 3, 3, 1, "kwh"),
    ("R4", "A2", "Recursos", "Electricidad generada en parte con combustibles fósiles", "Agotamiento de recursos no renovables", "−", 3, 3, 1, "kwh"),
    ("R5", "A3", "Clima", "Electricidad atribuible a servidores del proveedor", "Contribución al cambio climático", "−", 3, 3, 1, "vcpu"),
    ("R6", "A3", "Recursos", "Uso de infraestructura física del proveedor", "Agotamiento de recursos materiales", "−", 3, 3, 1, "vcpu"),
    ("R7", "A3", "Agua", "Agua de refrigeración atribuible al servicio, si aplica", "Presión sobre la disponibilidad hídrica local", "−", 2, 2, 1, "vcpu"),
    ("R8", "A4", "Recursos", "Residuos de embalaje y papel", "Pérdida de materiales recuperables", "−", 2, 3, 1, None),
    ("R9", "A4", "Suelo", "Residuos comunes en relleno sanitario", "Ocupación y alteración del suelo", "−", 1, 3, 1, None),
    ("R10", "A5", "Recursos", "Retiro de equipos sin recuperar materiales", "Pérdida de materiales recuperables", "−", 3, 3, 1, "equipos"),
    ("R11", "A6", "Suelo", "Posible liberación de metales de baterías", "Contaminación del suelo", "−", 1, 3, 1, None),
    ("R12", "A6", "Agua", "Lixiviación de esas mismas sustancias", "Contaminación del agua", "−", 2, 3, 1, None),
    ("R13", "A7", "Agua", "Información para detectar cambios y actuar a tiempo", "Posible reducción de afectaciones hídricas", "+", 2, 2, 1, None),
]

# Umbrales por defecto (criterio del grupo, ajustables en la aplicación)
UMBRALES = {
    "ph_u1": 6.0, "ph_u2": 4.5,            # pH mínimo >= 6 -> M1; 4,5-6 -> M2; < 4,5 -> M3
    "pozo_u1": 1.5, "pozo_u2": 3.0,        # razón sulfato pozo / 200 mg/L
    "et0f_u1": 0.8, "et0f_u2": 1.0,        # razón sulfato máx ET-0F / 250 mg/L
    "kwh_u1": 1000.0, "kwh_u2": 10000.0,   # kWh/año
    "equipos_u1": 10, "equipos_u2": 50,    # n.º de equipos
    "vcpu_u1": 4, "vcpu_u2": 16,           # vCPU contratadas
}


def calcular_matriz(variables: dict, umbrales: dict | None = None, ajustes: dict | None = None,
                    limite_et0f: float = LIMITE_SULFATO_ET0F):
    """Devuelve (matriz_tranque, matriz_plataforma) como DataFrames.

    variables: ph_min, sulfato_pozo_mediana, sulfato_et0f_max, kwh_anual, n_equipos, vcpu
      (kwh_anual = total de la Ecuación 1 por equipo; n_equipos = total de equipos activos)
    ajustes: {ID: {"M":..,"E":..,"D":..}} para modificar filas sin regla de datos.
    """
    u = dict(UMBRALES, **(umbrales or {}))
    ajustes = ajustes or {}
    razon_pozo = variables["sulfato_pozo_mediana"] / SULFATO_AGUA_NATURAL
    razon_et = variables["sulfato_et0f_max"] / limite_et0f
    f = fmt_num

    reglas_m = {
        "ph": (m_por_umbral(variables["ph_min"], u["ph_u1"], u["ph_u2"], ascendente=False),
               f"pH mínimo medido {f(variables['ph_min'], 2)} (M1 si ≥ {f(u['ph_u1'])}; M3 si < {f(u['ph_u2'])})"),
        "pozo": (m_por_umbral(razon_pozo, u["pozo_u1"], u["pozo_u2"]),
                 f"Sulfato mediano del pozo {f(variables['sulfato_pozo_mediana'], 0)} mg/L = {f(razon_pozo, 1)} veces "
                 f"el agua natural (200 mg/L) (M1 si ≤ {f(u['pozo_u1'])}; M3 si > {f(u['pozo_u2'])})"),
        "et0f": (m_por_umbral(razon_et, u["et0f_u1"], u["et0f_u2"]),
                 f"Sulfato máximo en ET-0F {f(variables['sulfato_et0f_max'], 0)} mg/L = {f(100*razon_et, 0)} % del "
                 f"límite RCA de {f(limite_et0f)} mg/L (M1 si ≤ {f(100*u['et0f_u1'])} %; M3 si > {f(100*u['et0f_u2'])} %)"),
        "kwh": (m_por_umbral(variables["kwh_anual"], u["kwh_u1"], u["kwh_u2"]),
                f"Consumo local estimado {f(variables['kwh_anual'], 0)} kWh/año, Ecuación 1 por equipo "
                f"(M1 si ≤ {f(u['kwh_u1'])})"),
        "equipos": (m_por_umbral(variables["n_equipos"], u["equipos_u1"], u["equipos_u2"]),
                    f"{f(variables['n_equipos'])} equipos activos (M1 si ≤ {f(u['equipos_u1'])})"),
        "vcpu": (m_por_umbral(variables["vcpu"], u["vcpu_u1"], u["vcpu_u2"]),
                 f"Servidor de {f(variables['vcpu'])} vCPU (M1 si ≤ {f(u['vcpu_u1'])})"),
    }

    def _armar(filas, es_tranque):
        out = []
        for f in filas:
            if es_tranque:
                id_, act, comp, asp, imp, rca, e, d, m0, regla = f
                signo = "−"
            else:
                id_, act, comp, asp, imp, signo, e, d, m0, regla = f
                rca = ""
            if regla:
                m, origen = reglas_m[regla]
                origen = ("Calculada con datos de agua: " if es_tranque else "Calculada con variables de ingreso: ") + origen
            else:
                m = m0
                origen = "Fija (RCA)" if es_tranque else "Fija (juicio del grupo)"
            aj = ajustes.get(id_, {})
            if not regla and "M" in aj:
                m = int(aj["M"])
                origen += " · ajustada"
            e = int(aj.get("E", e))
            d = int(aj.get("D", d))
            p = m + e + d
            p2 = 2 * m + e + d
            significativo = (m >= 2 and p >= 7) or (es_tranque and rca not in ("—", ""))
            fila = {"ID": id_, "Actividad": act, "Componente": comp, "Aspecto": asp, "Impacto": imp}
            if es_tranque:
                fila["N.º RCA"] = rca
            else:
                fila["Signo"] = signo
            fila.update({"M": m, "E": e, "D": d, "P = M+E+D": p, "Prioridad": prioridad(p),
                         "P' = 2M+E+D": p2, "Prioridad P'": prioridad_ponderada(p2),
                         "Significativo": "Sí" if significativo else "No", "Origen de M": origen})
            out.append(fila)
        return pd.DataFrame(out)

    return _armar(MATRIZ_TRANQUE, True), _armar(MATRIZ_PLATAFORMA, False)


# ---------------------------------------------------------------------------
# 5. Equipos de la plataforma (Ecuación 1 por equipo)
# ---------------------------------------------------------------------------
TIPOS_EQUIPO = ["Notebook", "Router", "Monitor", "Impresora", "Otro"]
COLUMNAS_EQUIPO = ["nombre", "tipo", "cantidad", "potencia_w", "horas_dia", "dias_mes", "activo"]

# Valores iniciales: los mismos que usaba la versión anterior (3 notebooks de 30 W + 1 router de 10 W,
# ambos 8 h/día y 22 días/mes). Dan exactamente energia_kwh_anual(3, 30, 10, 8, 22) = 211,2 kWh/año
# y 4 equipos (n_notebooks + 1 router).
EQUIPOS_INICIALES = [
    {"nombre": "Notebook del equipo de monitoreo", "tipo": "Notebook", "cantidad": 3, "potencia_w": 30.0,
     "horas_dia": 8.0, "dias_mes": 22, "activo": True},
    {"nombre": "Router de la oficina", "tipo": "Router", "cantidad": 1, "potencia_w": 10.0,
     "horas_dia": 8.0, "dias_mes": 22, "activo": True},
]


def energia_kwh_anual(n_notebooks, w_notebook, w_router, horas_dia, dias_mes, meses=12) -> float:
    """Ecuación 1 de la versión anterior (n notebooks iguales + 1 router). Se conserva como referencia."""
    return (n_notebooks * w_notebook + w_router) * horas_dia * dias_mes * meses / 1000.0


def _es_activo(v) -> bool:
    if _es_vacio(v):
        return False
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "sí", "si", "verdadero")
    return bool(v)


def validar_equipos(equipos: pd.DataFrame) -> list:
    """Errores (en español) de la tabla de equipos; lista vacía si es válida.

    Cantidad entera ≥ 0; potencia y horas > 0; horas ≤ 24; días entre 1 y 31; nombre y tipo obligatorios."""
    errores = []
    for i, (_, f) in enumerate(equipos.iterrows(), start=1):
        nombre = texto_limpio(f.get("nombre"))
        et = f"Fila {i}" + (f" ({nombre})" if nombre else "")
        if not nombre:
            errores.append(f"{et}: falta el nombre del equipo.")
        if texto_limpio(f.get("tipo")) not in TIPOS_EQUIPO:
            errores.append(f"{et}: el tipo debe ser uno de {', '.join(TIPOS_EQUIPO)}.")
        cant = a_numero(f.get("cantidad")) if isinstance(f.get("cantidad"), str) else f.get("cantidad")
        if _es_vacio(cant) or float(cant) < 0 or float(cant) != int(float(cant)):
            errores.append(f"{et}: la cantidad debe ser un número entero mayor o igual a 0.")
        pot = f.get("potencia_w")
        if _es_vacio(pot) or float(pot) <= 0:
            errores.append(f"{et}: la potencia debe ser mayor que 0 W.")
        hor = f.get("horas_dia")
        if _es_vacio(hor) or float(hor) <= 0 or float(hor) > 24:
            errores.append(f"{et}: las horas de uso por día deben ser mayores que 0 y como máximo 24.")
        dias = f.get("dias_mes")
        if _es_vacio(dias) or float(dias) <= 0 or float(dias) > 31:
            errores.append(f"{et}: los días de uso por mes deben ser mayores que 0 y como máximo 31.")
    return errores


def energia_por_equipo(equipos: pd.DataFrame) -> pd.DataFrame:
    """Ecuación 1 por equipo: kWh/año = cantidad · potencia_w · horas_dia · dias_mes · 12 / 1000.

    Devuelve la tabla con la columna 'kwh_anual' (0 para equipos inactivos) y 'aporte_pct'."""
    e = equipos.copy()
    for c in ("cantidad", "potencia_w", "horas_dia", "dias_mes"):
        e[c] = pd.to_numeric(e[c], errors="coerce").fillna(0)
    e["activo"] = e["activo"].map(_es_activo) if len(e) else pd.Series(dtype=bool)
    e["kwh_anual"] = np.where(e["activo"], e["cantidad"] * e["potencia_w"] * e["horas_dia"] * e["dias_mes"]
                              * 12 / 1000.0, 0.0)
    total = e["kwh_anual"].sum()
    e["aporte_pct"] = 100 * e["kwh_anual"] / total if total > 0 else 0.0
    return e


def kwh_anual_equipos(equipos: pd.DataFrame) -> float:
    """Total de la Ecuación 1 de los equipos activos (R3, R4 y K4).

    Se suman los Wh/año y se divide por 1000 al final (igual que la fórmula anterior): así los equipos
    iniciales dan exactamente 211,2 kWh/año, sin diferencias de redondeo."""
    if not len(equipos):
        return 0.0
    e = energia_por_equipo(equipos)
    wh = (e["cantidad"] * e["potencia_w"] * e["horas_dia"] * e["dias_mes"] * 12)[e["activo"]].sum()
    return float(wh) / 1000.0


def n_equipos_activos(equipos: pd.DataFrame) -> int:
    """Total de equipos activos (suma de cantidades; R1, R2, R10 y K6)."""
    if not len(equipos):
        return 0
    e = energia_por_equipo(equipos)
    return int(e.loc[e["activo"], "cantidad"].sum())


def resumen_equipos(equipos: pd.DataFrame) -> str:
    """Texto para K6: '3 Notebook + 1 Router' (solo activos)."""
    if not len(equipos):
        return "Sin equipos"
    e = energia_por_equipo(equipos)
    e = e[e["activo"] & (e["cantidad"] > 0)]
    if e.empty:
        return "Sin equipos activos"
    por_tipo = e.groupby("tipo", sort=False)["cantidad"].sum()
    return " + ".join(f"{int(n)} {t}" for t, n in por_tipo.items())


# ---------------------------------------------------------------------------
# 6. Configuración oficial (guardada en la base, compartida por todos los usuarios)
# ---------------------------------------------------------------------------
# clave: (valor por defecto, tipo, descripción)
CONFIG_DEFECTO = {
    "margen_pct": (10.0, "float", "Margen de tolerancia sobre el rango histórico (% del ancho)"),
    "corte_linea_base": (CORTE_OFICIAL, "fecha", "Fecha de corte de la línea base (oficial: 27/09/2022)"),
    "limite_sulfato_et0f": (LIMITE_SULFATO_ET0F, "float", "Límite de sulfato en ET-0F, RCA N.º 02/2020 (mg/L)"),
    **{f"u_{k}": (float(v), "float", f"Umbral de magnitud {k}") for k, v in UMBRALES.items()},
    "capacidad_mb": (500.0, "float", "Capacidad contratada de la base de datos (MB), ref. plan gratuito en la nube"),
    "cap_alerta_pct": (70.0, "float", "Uso de la base desde el cual el rango es Alerta (%)"),
    "cap_critico_pct": (90.0, "float", "Uso de la base sobre el cual el rango es Crítico (%)"),
}
# Quién puede modificar cada grupo de claves
CLAVES_CAPACIDAD = ["capacidad_mb", "cap_alerta_pct", "cap_critico_pct"]
CLAVES_ALERTAS = ["margen_pct", "corte_linea_base", "limite_sulfato_et0f"]
CLAVES_UMBRALES = [f"u_{k}" for k in UMBRALES]


def config_desde_texto(clave: str, texto):
    """Convierte el texto guardado en la base al tipo de la clave (si no se puede, usa el valor por defecto)."""
    defecto, tipo, _ = CONFIG_DEFECTO[clave]
    if _es_vacio(texto) or str(texto).strip() == "":
        return defecto
    try:
        if tipo == "float":
            return float(texto)
        if tipo == "int":
            return int(float(texto))
        if tipo == "fecha":
            return pd.Timestamp(texto).date()
    except (TypeError, ValueError):
        return defecto
    return texto


def config_a_texto(clave: str, valor) -> str:
    tipo = CONFIG_DEFECTO[clave][1]
    if _es_vacio(valor) or valor == "":
        return ""
    if tipo == "fecha":
        return pd.Timestamp(valor).strftime("%Y-%m-%d")
    if tipo == "float":
        return repr(float(valor))
    return str(valor)


def validar_config(cfg: dict) -> list:
    """Errores de una configuración completa (en español)."""
    e = []
    if not 0 <= cfg["margen_pct"] <= 100:
        e.append("El margen de tolerancia debe estar entre 0 y 100 %.")
    if cfg["limite_sulfato_et0f"] <= 0:
        e.append("El límite de sulfato en ET-0F debe ser mayor que 0 mg/L.")
    if cfg["capacidad_mb"] <= 0:
        e.append("La capacidad de la base debe ser mayor que 0 MB.")
    if not 0 < cfg["cap_alerta_pct"] < cfg["cap_critico_pct"] <= 100:
        e.append("Los rangos de uso deben cumplir 0 < Alerta < Crítico ≤ 100 %.")
    for a, b in [("ph_u2", "ph_u1"), ("pozo_u1", "pozo_u2"), ("et0f_u1", "et0f_u2"), ("kwh_u1", "kwh_u2"),
                 ("equipos_u1", "equipos_u2"), ("vcpu_u1", "vcpu_u2")]:
        if cfg[f"u_{a}"] > cfg[f"u_{b}"]:
            e.append(f"Umbral {a} debe ser menor o igual que {b}.")
    return e


def texto_config(clave: str, valor) -> str:
    """Valor de configuración para mostrar (fecha dd/mm/aaaa o número en formato chileno)."""
    v = config_desde_texto(clave, config_a_texto(clave, valor))
    return fmt_fecha(v, hora=False) if CONFIG_DEFECTO[clave][1] == "fecha" else fmt_num(v)


def cambios_config(actual: dict, propuesta: dict) -> dict:
    """Claves de 'propuesta' cuyo valor difiere del guardado en 'actual' (comparación normalizada:
    10 y 10.0 son iguales). Devuelve {clave: (anterior, nuevo)}."""
    return {k: (actual[k], v) for k, v in propuesta.items()
            if k in CONFIG_DEFECTO and config_a_texto(k, v) != config_a_texto(k, actual[k])}


def detalle_cambios_config(cambios: dict) -> str:
    """Texto de UNA entrada de bitácora con todos los cambios: 'Margen ... [margen_pct]: 10 → 15; ...'."""
    return "; ".join(f"{CONFIG_DEFECTO[k][2]} [{k}]: {texto_config(k, a)} → {texto_config(k, b)}"
                     for k, (a, b) in cambios.items())


def umbrales_de_config(cfg: dict) -> dict:
    return {k: cfg[f"u_{k}"] for k in UMBRALES}


# ---------------------------------------------------------------------------
# 7. Capacidad de la base de datos y proyección de llenado
# ---------------------------------------------------------------------------
TIPO_CAPACIDAD = "Capacidad de la base"
RANGOS_USO = ["Estable", "Alerta", "Crítico"]
COLOR_RANGO_USO = {"Estable": "#2E9E6B", "Alerta": "#E0A800", "Crítico": "#C0392B"}


def uso_pct(mb_usados: float, capacidad_mb: float) -> float:
    return 100.0 * mb_usados / capacidad_mb if capacidad_mb and capacidad_mb > 0 else float("nan")


def rango_uso(pct: float, alerta_pct: float = 70.0, critico_pct: float = 90.0):
    """('Estable'|'Alerta'|'Crítico', límite inferior, límite superior) del rango en que está el uso.

    Estable < alerta_pct; Alerta entre alerta_pct y critico_pct (incluidos); Crítico > critico_pct."""
    if pct < alerta_pct:
        return "Estable", 0.0, float(alerta_pct)
    if pct <= critico_pct:
        return "Alerta", float(alerta_pct), float(critico_pct)
    return "Crítico", float(critico_pct), 100.0


def crecimiento_cargas(cargas: pd.DataFrame) -> dict:
    """Crecimiento de la base por carga (MB): promedio, mínimo, máximo y n.º de cargas."""
    if cargas is None or cargas.empty:
        return {"n": 0, "promedio": np.nan, "minimo": np.nan, "maximo": np.nan, "total": 0.0}
    c = pd.to_numeric(cargas["mb_despues"], errors="coerce") - pd.to_numeric(cargas["mb_antes"], errors="coerce")
    c = c.dropna()
    if c.empty:
        return {"n": 0, "promedio": np.nan, "minimo": np.nan, "maximo": np.nan, "total": 0.0}
    return {"n": int(len(c)), "promedio": float(c.mean()), "minimo": float(c.min()), "maximo": float(c.max()),
            "total": float(c.sum())}


DIAS_POR_MES = 30.4375


def ritmo_mb_mes(cargas: pd.DataFrame) -> float:
    """Crecimiento de la base en MB por mes, al ritmo de las cargas registradas.

    = suma del crecimiento de las cargas / meses entre la primera y la última carga. Se necesitan al menos
    2 cargas; si ocurrieron el mismo día, el período se toma como 1 día (ritmo alto, proyección conservadora).
    Devuelve nan si no hay datos suficientes."""
    if cargas is None or len(cargas) < 2:
        return float("nan")
    t = pd.to_datetime(cargas["momento"], errors="coerce").dropna()
    if len(t) < 2:
        return float("nan")
    dias = max((t.max() - t.min()).total_seconds() / 86400.0, 1.0)
    return crecimiento_cargas(cargas)["total"] / (dias / DIAS_POR_MES)


def meses_hasta(mb_actual: float, capacidad_mb: float, pct_objetivo: float, ritmo: float) -> float:
    """Meses hasta que el uso llegue a pct_objetivo (%) al ritmo dado (MB/mes).

    0 si ya se alcanzó; inf si la base no crece; nan si no hay ritmo."""
    objetivo = capacidad_mb * pct_objetivo / 100.0
    if mb_actual >= objetivo:
        return 0.0
    if _es_vacio(ritmo):
        return float("nan")
    if ritmo <= 0:
        return float("inf")
    return (objetivo - mb_actual) / ritmo


def texto_meses(m: float) -> str:
    if _es_vacio(m):
        return "Sin datos suficientes (se necesitan 2 cargas)"
    if np.isinf(m):
        return "No se llena al ritmo actual"
    if m == 0:
        return "Ya alcanzado"
    if m < 1:
        return f"{fmt_num(m * DIAS_POR_MES, 0)} días"
    if m >= 120:
        return f"{fmt_num(m / 12, 0)} años"
    return f"{fmt_num(m, 1)} meses"


def alerta_capacidad(mb_usados: float, capacidad_mb: float, alerta_pct: float, critico_pct: float,
                     momento=None) -> pd.DataFrame:
    """Alerta de tipo 'Capacidad de la base' si el uso está en Alerta o Crítico (vacía si está Estable).

    El ID depende del rango y de la capacidad: mientras el uso siga en el mismo rango con la misma capacidad
    es la misma alerta (conserva su ciclo); si pasa de Alerta a Crítico o cambia la capacidad, se emite otra."""
    pct = uso_pct(mb_usados, capacidad_mb)
    columnas = ["id"] + COLUMNAS_ALERTA
    if _es_vacio(pct):
        return pd.DataFrame(columns=columnas)
    nivel, lo, hi = rango_uso(pct, alerta_pct, critico_pct)
    if nivel == "Estable":
        return pd.DataFrame(columns=columnas)
    momento = pd.Timestamp(momento) if momento is not None else pd.Timestamp.now().floor("s")
    ida = hashlib.sha1(f"capacidad|{nivel}|{lo:g}|{hi:g}|{capacidad_mb:g}".encode()).hexdigest()[:10]
    criterio = (f"Uso de la base {fmt_num(pct, 1)} % ({fmt_num(mb_usados, 2)} de {fmt_num(capacidad_mb)} MB): "
                f"rango {nivel} ({fmt_num(lo)}–{fmt_num(hi)} %). Evaluar ampliar la capacidad.")
    return pd.DataFrame([{"id": ida, "tipo": TIPO_CAPACIDAD, "punto": "Base de datos", "parametro": "Uso de la base",
                          "fecha": momento, "valor": float(pct), "criterio": criterio, "simulado": 0,
                          "rango_min": lo, "rango_max": hi, "unidad": "%"}], columns=columnas)


# ---------------------------------------------------------------------------
# 8. Dashboard: preparación de datos de los gráficos (app.py solo dibuja)
# ---------------------------------------------------------------------------
def fmt_capacidad(mb: float) -> str:
    """Capacidad en MB con los decimales necesarios: 500 -> "500"; 0.26 -> "0,26"; 1.5 -> "1,5"."""
    return fmt_num(mb)


def pares_sulfato_conductividad(dv: pd.DataFrame, puntos=None) -> pd.DataFrame:
    """Sulfato y conductividad del mismo punto y el mismo día (mediciones válidas de serie_clave).

    Si en un día hay más de una medición de un parámetro, se usa el promedio del día. simulado = 1 si alguna de
    las mediciones del par es simulada. Columnas: punto, dia, sulfato, conductividad, simulado.
    """
    columnas = ["punto", "dia", "sulfato", "conductividad", "simulado"]
    s = serie_clave(dv)
    s = s[s["clave"].isin(["Sulfato", "Conductividad"])]
    if puntos is not None:
        s = s[s["punto"].isin(puntos)]
    if s.empty:
        return pd.DataFrame(columns=columnas)
    s = s.assign(dia=s["fecha"].dt.normalize(), simulado=s["simulado"].astype(int))
    g = s.groupby(["punto", "dia", "clave"]).agg(valor=("valor", "mean"), simulado=("simulado", "max")).reset_index()
    v = g.pivot_table(index=["punto", "dia"], columns="clave", values="valor").reset_index()
    sim = g.groupby(["punto", "dia"])["simulado"].max().reset_index()
    if not {"Sulfato", "Conductividad"} <= set(v.columns):
        return pd.DataFrame(columns=columnas)
    p = v.merge(sim, on=["punto", "dia"]).rename(columns={"Sulfato": "sulfato", "Conductividad": "conductividad"})
    p = p.dropna(subset=["sulfato", "conductividad"])
    return p[columnas].sort_values(["punto", "dia"]).reset_index(drop=True)


MIN_PARES_CORRELACION = 3


def correlacion_por_punto(pares: pd.DataFrame) -> pd.DataFrame:
    """Coeficiente de correlación de Pearson (r) y recta de tendencia (conductividad = a + b · sulfato) por punto.

    r usa todos los pares válidos (reales y simulados); 'r_reales' solo los reales. Con menos de
    MIN_PARES_CORRELACION pares o sin variación, r queda vacío.
    Columnas: punto, n, r, n_reales, r_reales, pendiente, intercepto.
    """
    def _r(g):
        if len(g) < MIN_PARES_CORRELACION or g["sulfato"].nunique() < 2 or g["conductividad"].nunique() < 2:
            return np.nan
        return float(np.corrcoef(g["sulfato"], g["conductividad"])[0, 1])

    filas = []
    for p in [x for x in PUNTOS if x in set(pares["punto"])]:
        g = pares[pares["punto"] == p]
        reales = g[g["simulado"] == 0]
        r = _r(g)
        b, a = (np.polyfit(g["sulfato"], g["conductividad"], 1) if not _es_vacio(r) else (np.nan, np.nan))
        filas.append({"punto": p, "n": len(g), "r": r, "n_reales": len(reales), "r_reales": _r(reales),
                      "pendiente": float(b), "intercepto": float(a)})
    return pd.DataFrame(filas, columns=["punto", "n", "r", "n_reales", "r_reales", "pendiente", "intercepto"])


def texto_correlacion(r: float) -> str:
    """Lectura del valor de r (fuerza y sentido), solo descriptiva."""
    if _es_vacio(r):
        return "sin datos suficientes"
    a = abs(r)
    fuerza = "muy débil" if a < 0.2 else "débil" if a < 0.4 else "moderada" if a < 0.6 else "fuerte" if a < 0.8 \
        else "muy fuerte"
    return f"{fuerza}, {'positiva' if r > 0 else 'negativa'}"


def puntos_recta(pendiente: float, intercepto: float, xmin: float, xmax: float, log: bool = False, n: int = 30):
    """Puntos (x, y) para dibujar la recta y = intercepto + pendiente · x entre xmin y xmax.

    Con log=True los x se reparten en escala logarítmica (la recta se ve curva en ejes log, como corresponde) y se
    descartan los y ≤ 0, que no existen en esa escala."""
    if _es_vacio(pendiente) or _es_vacio(intercepto) or xmax <= xmin:
        return np.array([]), np.array([])
    xs = np.geomspace(xmin, xmax, n) if log and xmin > 0 else np.linspace(xmin, xmax, n)
    ys = intercepto + pendiente * xs
    if log:
        xs, ys = xs[ys > 0], ys[ys > 0]
    return xs, ys


PERIODO_BASE = "Hasta el corte (reales)"
PERIODO_POSTERIOR = "Posterior al corte"


def datos_cajas(dv: pd.DataFrame, parametro: str, corte, puntos=None) -> pd.DataFrame:
    """Mediciones válidas de un parámetro clave por punto, con su período respecto de la línea base.

    'Hasta el corte (reales)': datos reales hasta la fecha de corte (los mismos de la línea base).
    'Posterior al corte': mediciones después del corte (reales o simuladas). Los datos simulados anteriores al
    corte no entran (tampoco entran a la línea base). Columnas: punto, fecha, valor, simulado, periodo.
    """
    s = serie_clave(dv)
    s = s[s["clave"] == parametro]
    if puntos is not None:
        s = s[s["punto"].isin(puntos)]
    fin = fin_del_dia(corte)
    antes = (s["fecha"] < fin) & (s["simulado"] == 0)
    despues = s["fecha"] >= fin
    s = s.assign(periodo=np.where(antes, PERIODO_BASE, PERIODO_POSTERIOR))[antes | despues]
    return s[["punto", "fecha", "valor", "simulado", "periodo"]].reset_index(drop=True)


def resumen_cajas(cajas: pd.DataFrame) -> pd.DataFrame:
    """Mediana y n por punto y período (para la tabla bajo el diagrama de cajas)."""
    if cajas.empty:
        return pd.DataFrame(columns=["punto", "periodo", "n", "mediana", "maximo"])
    t = cajas.groupby(["punto", "periodo"])["valor"].agg(n="count", mediana="median", maximo="max").reset_index()
    t["_o"] = t["punto"].map({p: i for i, p in enumerate(PUNTOS)})
    t["_p"] = (t["periodo"] == PERIODO_POSTERIOR).astype(int)
    return t.sort_values(["_o", "_p"]).drop(columns=["_o", "_p"]).reset_index(drop=True)


def conteo_mensual(dv: pd.DataFrame, puntos=None) -> pd.DataFrame:
    """Número de mediciones válidas de pH, conductividad y sulfato por mes y punto.

    Incluye TODOS los meses entre la primera y la última medición (los meses sin datos quedan con 0) y todos los
    puntos pedidos. Columnas: mes (primer día del mes), punto, pH, Conductividad, Sulfato, total.
    """
    puntos = list(PUNTOS) if puntos is None else [p for p in PUNTOS if p in puntos]
    columnas = ["mes", "punto"] + CLAVES + ["total"]
    s = dv[dv["valido"] & dv["clave"].notna() & dv["punto"].isin(puntos) & dv["fecha"].notna()]
    if s.empty or not puntos:
        return pd.DataFrame(columns=columnas)
    s = s.assign(mes=s["fecha"].dt.to_period("M"))
    meses = pd.period_range(s["mes"].min(), s["mes"].max(), freq="M")
    idx = pd.MultiIndex.from_product([meses, puntos], names=["mes", "punto"])
    t = s.groupby(["mes", "punto", "clave"]).size().unstack("clave").reindex(idx).fillna(0)
    for c in CLAVES:
        if c not in t.columns:
            t[c] = 0
    t = t[CLAVES].astype(int).reset_index()
    t["total"] = t[CLAVES].sum(axis=1)
    t["mes"] = t["mes"].dt.to_timestamp()
    return t[columnas]


def matriz_conteo(conteo: pd.DataFrame, columna: str = "total") -> pd.DataFrame:
    """Tabla punto × mes con el número de mediciones de 'columna' (total, pH, Conductividad o Sulfato)."""
    if conteo.empty:
        return pd.DataFrame()
    m = conteo.pivot(index="punto", columns="mes", values=columna)
    return m.reindex([p for p in PUNTOS if p in m.index])


def detalle_conteo(conteo: pd.DataFrame) -> list:
    """[punto][mes] -> [n pH, n Conductividad, n Sulfato], alineado con matriz_conteo (texto de ayuda del mapa)."""
    if conteo.empty:
        return []
    return np.dstack([matriz_conteo(conteo, c).values for c in CLAVES]).astype(int).tolist()


BANDAS_LIMITE = {"Verde": "#2E9E6B", "Amarillo": "#E0A800", "Rojo": "#C0392B"}


def indicador_limite_et0f(dv: pd.DataFrame, limite: float, corte_verde: float = UMBRALES["et0f_u1"],
                          corte_rojo: float = UMBRALES["et0f_u2"]) -> dict | None:
    """Último sulfato válido de ET-0F como % del límite oficial, con su banda.

    Los cortes son los mismos de la fila T3/T4 de la matriz (razón sulfato / límite): por defecto 0,8 y 1,0.
    Verde: ≤ corte_verde (M1); Amarillo: hasta corte_rojo (M2); Rojo: sobre corte_rojo (M3).
    Devuelve None si no hay datos de sulfato en ET-0F.
    """
    s = serie_clave(dv)
    s = s[(s["punto"] == "ET-0F") & (s["clave"] == "Sulfato")]
    if s.empty or not limite or limite <= 0:
        return None
    u = s.iloc[-1]
    pct = 100.0 * float(u["valor"]) / float(limite)
    v_pct, r_pct = 100.0 * corte_verde, 100.0 * corte_rojo
    banda = "Verde" if pct <= v_pct else ("Amarillo" if pct <= r_pct else "Rojo")
    return {"valor": float(u["valor"]), "fecha": u["fecha"], "simulado": int(u["simulado"]), "pct": pct,
            "banda": banda, "corte_verde_pct": v_pct, "corte_rojo_pct": r_pct, "limite": float(limite)}


TIPOS_ALERTA = ["Posible superación normativa", "Revisión", "Calidad del dato", TIPO_CAPACIDAD]


def alertas_por_mes(alertas: pd.DataFrame) -> pd.DataFrame:
    """Alertas por MES DEL DATO (fecha_dato), separadas por tipo, y cuántas de ellas están cerradas.

    Las alertas de capacidad de la base no tienen fecha de dato: se agrupan por su fecha de emisión (también una
    alerta sin fecha_dato válida). Se incluyen todos los meses entre el primer y el último mes de los datos (los
    meses sin alertas quedan en 0); los meses que solo tienen alertas de capacidad se agregan sin rellenar el
    intervalo (suelen estar muy lejos de los datos).
    Columnas: mes (primer día del mes), una por tipo presente (en el orden de TIPOS_ALERTA), emitidas, cerradas.
    Sin alertas devuelve una tabla vacía.
    """
    vacia = pd.DataFrame(columns=["mes", "emitidas", "cerradas"])
    if alertas is None or alertas.empty:
        return vacia
    a = alertas.copy()
    dato = pd.to_datetime(a["fecha_dato"] if "fecha_dato" in a.columns else pd.Series(pd.NaT, index=a.index),
                          errors="coerce")
    emision = pd.to_datetime(a["emitida"] if "emitida" in a.columns else pd.Series(pd.NaT, index=a.index),
                             errors="coerce")
    por_emision = (a["tipo"] == TIPO_CAPACIDAD) | dato.isna()
    a["mes"] = dato.where(~por_emision, emision).dt.to_period("M")
    a = a[a["mes"].notna()]
    if a.empty:
        return vacia
    t = a.groupby(["mes", "tipo"]).size().unstack("tipo", fill_value=0)
    tipos = [x for x in TIPOS_ALERTA if x in t.columns] + [x for x in t.columns if x not in TIPOS_ALERTA]
    meses_dato = a.loc[~por_emision.loc[a.index], "mes"]
    meses = set(a["mes"])
    if len(meses_dato):
        meses |= set(pd.period_range(meses_dato.min(), meses_dato.max(), freq="M"))
    meses = pd.PeriodIndex(sorted(meses), freq="M")
    t = t.reindex(meses, fill_value=0)[tipos]
    t["emitidas"] = t[tipos].sum(axis=1)
    t["cerradas"] = a[a["estado"] == "Cerrada"].groupby("mes").size().reindex(meses, fill_value=0)
    t.index = t.index.to_timestamp()
    t.index.name = "mes"
    t.columns.name = None
    return t.reset_index()


def estado_alertas(alertas: pd.DataFrame) -> pd.DataFrame:
    """Cantidad de alertas en cada estado del ciclo (Abierta, Revisada, Acción registrada, Cerrada)."""
    if alertas is None or alertas.empty:
        return pd.DataFrame({"estado": ESTADOS, "alertas": [0] * len(ESTADOS)})
    n = alertas["estado"].value_counts()
    return pd.DataFrame({"estado": ESTADOS, "alertas": [int(n.get(e, 0)) for e in ESTADOS]})
