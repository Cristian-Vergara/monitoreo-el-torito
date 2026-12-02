"""
Almacenamiento en SQLite: registros de agua, alertas, bitácora, equipos, configuración y cargas.
La base se crea sola la primera vez con los datos reales de datos/torito_4_puntos.csv.

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026

Migración automática: una base creada con una versión anterior se actualiza al conectar, sin perder datos
(tablas nuevas con CREATE TABLE IF NOT EXISTS y columnas nuevas con ALTER TABLE si faltan).

La aplicación comparte una sola conexión entre las sesiones y las re-ejecuciones de Streamlit, que corren
en hilos distintos. Por eso todas las escrituras (y las lecturas) pasan por un candado de módulo: así dos
clics seguidos no usan la conexión al mismo tiempo ("sqlite3.InterfaceError: bad parameter or other API misuse").
En la versión oficial no hay funciones para borrar datos: los registros, las alertas y la bitácora se conservan.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime

import pandas as pd

import acceso as AC
import reglas as R

CARPETA = os.path.dirname(os.path.abspath(__file__))
RUTA_DB = os.environ.get("TORITO_DB", os.path.join(CARPETA, "datos", "monitoreo.db"))
RUTA_CSV = os.path.join(CARPETA, "datos", "torito_4_puntos.csv")

# RLock (reentrante): algunas funciones que escriben llaman a registrar(), que también toma el candado.
_CANDADO = threading.RLock()

ESQUEMA = """
CREATE TABLE IF NOT EXISTS registros (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fuente TEXT, fecha TEXT, punto TEXT, parametro TEXT, valor REAL,
    unidad TEXT, calificador TEXT, grupo TEXT, simulado INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS alertas (
    id TEXT PRIMARY KEY, tipo TEXT, punto TEXT, parametro TEXT, fecha_dato TEXT, valor REAL,
    criterio TEXT, simulado INTEGER, emitida TEXT, estado TEXT,
    responsable TEXT, decision TEXT, revisada TEXT, accion TEXT, fecha_accion TEXT,
    verificacion TEXT, cerrada TEXT
);
CREATE TABLE IF NOT EXISTS bitacora (
    id INTEGER PRIMARY KEY AUTOINCREMENT, momento TEXT, usuario TEXT, rol TEXT,
    evento TEXT, detalle TEXT
);
CREATE TABLE IF NOT EXISTS equipos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT NOT NULL, tipo TEXT NOT NULL,
    cantidad INTEGER NOT NULL, potencia_w REAL NOT NULL, horas_dia REAL NOT NULL,
    dias_mes INTEGER NOT NULL, activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS configuracion (
    clave TEXT PRIMARY KEY, valor TEXT, descripcion TEXT, modificado_por TEXT, modificado_el TEXT
);
CREATE TABLE IF NOT EXISTS cargas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, momento TEXT, usuario TEXT, origen TEXT,
    n_registros INTEGER, mb_antes REAL, mb_despues REAL
);
"""

# Columnas agregadas después de la primera versión: (tabla, columna, tipo)
COLUMNAS_NUEVAS = [
    ("alertas", "rango_min", "REAL"),
    ("alertas", "rango_max", "REAL"),
    ("alertas", "unidad", "TEXT"),
]


def ahora() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def conectar(ruta: str = None) -> sqlite3.Connection:
    ruta = ruta or RUTA_DB
    os.makedirs(os.path.dirname(ruta) or ".", exist_ok=True)
    con = sqlite3.connect(ruta, check_same_thread=False)
    with _CANDADO:
        con.executescript(ESQUEMA)
        migrar(con)
        if con.execute("SELECT COUNT(*) FROM registros").fetchone()[0] == 0:
            insertar_con_carga(con, _datos_reales(), "Sistema", "Base inicial (datos/torito_4_puntos.csv)")
        _sembrar_configuracion(con)
        _sembrar_equipos(con)
    return con


def columnas(con, tabla: str) -> list:
    return [r[1] for r in con.execute(f"PRAGMA table_info({tabla})")]


def migrar(con) -> list:
    """Agrega las columnas nuevas que falten (ALTER TABLE). Devuelve la lista de columnas agregadas."""
    agregadas = []
    with _CANDADO, con:
        for tabla, col, tipo in COLUMNAS_NUEVAS:
            if col not in columnas(con, tabla):
                con.execute(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}")
                agregadas.append(f"{tabla}.{col}")
    return agregadas


def _sembrar_configuracion(con):
    """Inserta los valores por defecto que falten (nunca sobrescribe los ya guardados)."""
    with _CANDADO, con:
        for clave, (defecto, _tipo, desc) in R.CONFIG_DEFECTO.items():
            con.execute("INSERT OR IGNORE INTO configuracion (clave, valor, descripcion, modificado_por, modificado_el)"
                        " VALUES (?,?,?,?,?)", (clave, R.config_a_texto(clave, defecto), desc, "Sistema", ahora()))
        # marca interna: los equipos iniciales se siembran una sola vez (si después se borran todos, no vuelven)
        con.execute("INSERT OR IGNORE INTO configuracion (clave, valor, descripcion, modificado_por, modificado_el)"
                    " VALUES ('_equipos_iniciales', '0', 'Equipos iniciales cargados (uso interno)', 'Sistema', ?)",
                    (ahora(),))


def _datos_reales() -> pd.DataFrame:
    return R.normalizar(pd.read_csv(RUTA_CSV))


def _insertar_sin_confirmar(con, df: pd.DataFrame) -> int:
    """Inserta filas dentro de la transacción en curso (no hace commit)."""
    d = df.copy()
    d["fecha"] = pd.to_datetime(d["fecha"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    d = d[R.COLUMNAS].astype(object).where(d[R.COLUMNAS].notna(), None)
    con.executemany(f"INSERT INTO registros ({', '.join(R.COLUMNAS)}) VALUES ({', '.join('?' * len(R.COLUMNAS))})",
                    d.itertuples(index=False, name=None))
    return len(d)


def cargar_base_real(con: sqlite3.Connection):
    insertar_registros(con, _datos_reales())


def insertar_registros(con, df: pd.DataFrame) -> int:
    with _CANDADO, con:
        return _insertar_sin_confirmar(con, df)


def insertar_con_carga(con, df: pd.DataFrame, usuario: str, origen: str, rol: str | None = None) -> int:
    """Inserta registros y deja la carga en la tabla 'cargas' (tamaño de la base antes y después, en MB)."""
    if rol is not None:                       # desde la app siempre se indica el rol de la sesión
        AC.exigir(rol, "cargar_datos")
    with _CANDADO:
        antes = tamano_mb(con)
        n = insertar_registros(con, df)
        despues = tamano_mb(con)
        with con:
            con.execute("INSERT INTO cargas (momento, usuario, origen, n_registros, mb_antes, mb_despues)"
                        " VALUES (?,?,?,?,?,?)", (ahora(), usuario, origen, n, antes, despues))
    return n


# ---------------- capacidad de la base ----------------
def tamano_mb(con) -> float:
    """Tamaño de la base = page_count × page_size (MB)."""
    with _CANDADO:
        paginas = con.execute("PRAGMA page_count").fetchone()[0]
        tam = con.execute("PRAGMA page_size").fetchone()[0]
    return paginas * tam / (1024 * 1024)


def conteo_tablas(con) -> dict:
    """N.º de filas por tabla."""
    with _CANDADO:
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("registros", "alertas", "bitacora", "equipos", "configuracion", "cargas")}


def leer_cargas(con) -> pd.DataFrame:
    with _CANDADO:
        return pd.read_sql("SELECT id, momento, usuario, origen, n_registros, mb_antes, mb_despues FROM cargas"
                           " ORDER BY id", con)


def leer_registros(con) -> pd.DataFrame:
    with _CANDADO:
        df = pd.read_sql("SELECT * FROM registros ORDER BY fecha, id", con)
    df["fecha"] = pd.to_datetime(df["fecha"], errors="coerce")
    return df


def actualizar_valor(con, id_registro: int, nuevo_valor: float, usuario: str, rol: str, motivo: str):
    AC.exigir(rol, "cargar_datos")
    with _CANDADO:
        anterior = con.execute("SELECT valor FROM registros WHERE id=?", (id_registro,)).fetchone()
        if anterior is None:
            raise ValueError(f"El registro {id_registro} no existe: no se corrigió nada.")
        with con:
            con.execute("UPDATE registros SET valor=? WHERE id=?", (nuevo_valor, id_registro))
        registrar(con, usuario, rol, "Corrección de dato",
                  f"Registro {id_registro}: {anterior[0]} -> {nuevo_valor}. Motivo: {motivo}")


# ---------------- alertas ----------------
def sincronizar_alertas(con, nuevas: pd.DataFrame) -> int:
    """Inserta las alertas nuevas (las ya existentes conservan su estado y su hora de emisión)."""
    n = 0
    with _CANDADO, con:
        for _, a in nuevas.iterrows():
            cur = con.execute(
                "INSERT OR IGNORE INTO alertas (id,tipo,punto,parametro,fecha_dato,valor,criterio,simulado,emitida,"
                "estado,rango_min,rango_max,unidad) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (a["id"], a["tipo"], a["punto"], a["parametro"], str(pd.Timestamp(a["fecha"])), float(a["valor"]),
                 a["criterio"], int(a["simulado"]), ahora(), "Abierta",
                 _num(a.get("rango_min")), _num(a.get("rango_max")), _txt(a.get("unidad"))))
            n += cur.rowcount
    return n


def _num(v):
    return None if R._es_vacio(v) else float(v)


def _txt(v):
    return None if R._es_vacio(v) or str(v).strip() == "" else str(v)


def leer_alertas(con) -> pd.DataFrame:
    with _CANDADO:
        return pd.read_sql("SELECT * FROM alertas ORDER BY emitida, fecha_dato", con)


def revisar_alerta(con, id_alerta, responsable, decision, usuario, rol):
    AC.exigir(rol, "gestionar_alertas")
    with _CANDADO:
        with con:
            con.execute("UPDATE alertas SET responsable=?, decision=?, revisada=?, estado=? WHERE id=?",
                        (responsable, decision, ahora(), "Revisada", id_alerta))
        registrar(con, usuario, rol, "Alerta revisada", f"{id_alerta}: {decision}; responsable {responsable}")


def accion_alerta(con, id_alerta, accion, usuario, rol):
    AC.exigir(rol, "gestionar_alertas")
    with _CANDADO:
        with con:
            con.execute("UPDATE alertas SET accion=?, fecha_accion=?, estado=? WHERE id=?",
                        (accion, ahora(), "Acción registrada", id_alerta))
        registrar(con, usuario, rol, "Acción registrada", f"{id_alerta}: {accion}")


def cerrar_alerta(con, id_alerta, verificacion, usuario, rol):
    AC.exigir(rol, "gestionar_alertas")
    with _CANDADO:
        with con:
            con.execute("UPDATE alertas SET verificacion=?, cerrada=?, estado=? WHERE id=?",
                        (verificacion, ahora(), "Cerrada", id_alerta))
        registrar(con, usuario, rol, "Alerta cerrada", f"{id_alerta}: {verificacion}")


# ---------------- bitácora ----------------
def registrar(con, usuario, rol, evento, detalle):
    with _CANDADO, con:
        con.execute("INSERT INTO bitacora (momento,usuario,rol,evento,detalle) VALUES (?,?,?,?,?)",
                    (ahora(), usuario, rol, evento, detalle))


def leer_bitacora(con) -> pd.DataFrame:
    with _CANDADO:
        return pd.read_sql("SELECT momento, usuario, rol, evento, detalle FROM bitacora ORDER BY id DESC", con)


# ---------------- equipos de la plataforma ----------------
def _sembrar_equipos(con):
    """Carga los equipos iniciales (los de la versión anterior) una sola vez, si la tabla está vacía."""
    with _CANDADO:
        hecho = con.execute("SELECT valor FROM configuracion WHERE clave='_equipos_iniciales'").fetchone()
        vacia = con.execute("SELECT COUNT(*) FROM equipos").fetchone()[0] == 0
        with con:
            if vacia and (hecho is None or hecho[0] != "1"):
                for e in R.EQUIPOS_INICIALES:
                    con.execute("INSERT INTO equipos (nombre,tipo,cantidad,potencia_w,horas_dia,dias_mes,activo)"
                                " VALUES (?,?,?,?,?,?,?)", tuple(_fila_equipo(e)))
            con.execute("UPDATE configuracion SET valor='1' WHERE clave='_equipos_iniciales'")


def _fila_equipo(e) -> list:
    return [str(e["nombre"]).strip(), str(e["tipo"]).strip(), int(float(e["cantidad"])), float(e["potencia_w"]),
            float(e["horas_dia"]), int(float(e["dias_mes"])), int(R._es_activo(e["activo"]))]


def leer_equipos(con) -> pd.DataFrame:
    with _CANDADO:
        e = pd.read_sql("SELECT id, nombre, tipo, cantidad, potencia_w, horas_dia, dias_mes, activo FROM equipos"
                        " ORDER BY id", con)
    e["activo"] = e["activo"].astype(bool)
    return e


def _desc_equipo(f) -> str:
    return (f"{f[0]} ({f[1]}): {f[2]} × {R.fmt_num(f[3])} W, {R.fmt_num(f[4])} h/día, {f[5]} días/mes, "
            f"{'activo' if f[6] else 'inactivo'}")


def guardar_equipos(con, equipos: pd.DataFrame, usuario: str, rol: str) -> int:
    """Reemplaza la tabla de equipos por 'equipos' (agrega, modifica y quita) en una transacción.

    Lanza ValueError con los errores en español si la tabla no es válida. Cada cambio queda en la bitácora
    con el valor anterior y el nuevo. Devuelve el número de cambios."""
    AC.exigir(rol, "configurar")
    errores = R.validar_equipos(equipos)
    if errores:
        raise ValueError("\n".join(errores))
    nombres_campo = ["nombre", "tipo", "cantidad", "potencia_w", "horas_dia", "dias_mes", "activo"]
    with _CANDADO:
        antes = {int(r[0]): list(r[1:]) for r in con.execute(
            "SELECT id, nombre, tipo, cantidad, potencia_w, horas_dia, dias_mes, activo FROM equipos")}
        cambios = []
        vistos = set()
        with con:
            for _, e in equipos.iterrows():
                nueva = _fila_equipo(e)
                ide = e.get("id")
                ide = None if R._es_vacio(ide) else int(ide)
                if ide is not None and ide in antes:
                    vistos.add(ide)
                    vieja = antes[ide]
                    dif = [f"{c}: {R.fmt_num(a) if isinstance(a, (int, float)) else a} → "
                           f"{R.fmt_num(b) if isinstance(b, (int, float)) else b}"
                           for c, a, b in zip(nombres_campo, vieja, nueva) if a != b]
                    if dif:
                        con.execute("UPDATE equipos SET nombre=?, tipo=?, cantidad=?, potencia_w=?, horas_dia=?,"
                                    " dias_mes=?, activo=? WHERE id=?", (*nueva, ide))
                        cambios.append(("Equipo modificado", f"Equipo {ide} «{vieja[0]}»: " + "; ".join(dif)))
                else:
                    cur = con.execute("INSERT INTO equipos (nombre,tipo,cantidad,potencia_w,horas_dia,dias_mes,activo)"
                                      " VALUES (?,?,?,?,?,?,?)", tuple(nueva))
                    cambios.append(("Equipo agregado", f"Equipo {cur.lastrowid}: — → {_desc_equipo(nueva)}"))
            for ide in set(antes) - vistos:
                con.execute("DELETE FROM equipos WHERE id=?", (ide,))
                cambios.append(("Equipo eliminado", f"Equipo {ide}: {_desc_equipo(antes[ide])} → —"))
        for evento, detalle in cambios:
            registrar(con, usuario, rol, evento, detalle)
    return len(cambios)


def restablecer_equipos(con, usuario: str, rol: str) -> bool:
    """Reemplaza la tabla de equipos por los equipos iniciales (una transacción) y deja UNA entrada en la
    bitácora con los equipos anteriores → iniciales. Devuelve False si ya estaban los iniciales."""
    AC.exigir(rol, "configurar")
    with _CANDADO:
        antes = [list(r) for r in con.execute(
            "SELECT nombre, tipo, cantidad, potencia_w, horas_dia, dias_mes, activo FROM equipos ORDER BY id")]
        iniciales = [_fila_equipo(e) for e in R.EQUIPOS_INICIALES]
        if antes == iniciales:
            return False
        with con:
            con.execute("DELETE FROM equipos")
            for f in iniciales:
                con.execute("INSERT INTO equipos (nombre,tipo,cantidad,potencia_w,horas_dia,dias_mes,activo)"
                            " VALUES (?,?,?,?,?,?,?)", tuple(f))
        registrar(con, usuario, rol, "Equipos restablecidos",
                  " | ".join(_desc_equipo(f) for f in antes) + " → " + " | ".join(_desc_equipo(f) for f in iniciales))
    return True


# ---------------- configuración oficial ----------------
def leer_config(con) -> dict:
    """Configuración vigente con su tipo (float/fecha). Un valor vacío o ilegible toma su valor por defecto."""
    with _CANDADO:
        filas = dict(con.execute("SELECT clave, valor FROM configuracion").fetchall())
    return {k: R.config_desde_texto(k, filas.get(k)) for k in R.CONFIG_DEFECTO}


def leer_config_tabla(con) -> pd.DataFrame:
    with _CANDADO:
        return pd.read_sql("SELECT clave, valor, descripcion, modificado_por, modificado_el FROM configuracion"
                           " WHERE clave NOT LIKE '\\_%' ESCAPE '\\' ORDER BY clave", con)


def _mostrar(clave, texto) -> str:
    return R.texto_config(clave, R.config_desde_texto(clave, texto))


def guardar_config(con, cambios: dict, usuario: str, rol: str) -> int:
    """Guarda juntas las claves que cambiaron y deja UNA entrada en la bitácora con todos los cambios
    (anterior → nuevo). Valida la configuración completa resultante; lanza ValueError (en español) si no es
    válida y entonces no guarda nada. Devuelve el número de claves cambiadas."""
    AC.exigir(rol, "configurar")
    if any(k in R.CLAVES_CAPACIDAD for k in cambios):
        AC.exigir(rol, "configurar_capacidad")
    with _CANDADO:
        actual = leer_config(con)
        nueva = dict(actual)
        for k, v in cambios.items():
            if k not in R.CONFIG_DEFECTO:
                raise ValueError(f"Clave de configuración desconocida: {k}")
            nueva[k] = R.config_desde_texto(k, R.config_a_texto(k, v))
        errores = R.validar_config(nueva)
        if errores:
            raise ValueError("\n".join(errores))
        dif = R.cambios_config(actual, {k: nueva[k] for k in cambios})
        if not dif:
            return 0
        with con:
            for k in dif:
                con.execute("INSERT INTO configuracion (clave, valor, descripcion, modificado_por, modificado_el)"
                            " VALUES (?,?,?,?,?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor,"
                            " modificado_por=excluded.modificado_por, modificado_el=excluded.modificado_el",
                            (k, R.config_a_texto(k, nueva[k]), R.CONFIG_DEFECTO[k][2], usuario, ahora()))
        registrar(con, usuario, rol, "Cambio de configuración", R.detalle_cambios_config(dif))
    return len(dif)


def restablecer_config(con, claves, usuario: str, rol: str) -> int:
    """Vuelve las claves indicadas a sus valores por defecto oficiales (corte: 27/09/2022), en una sola entrada."""
    return guardar_config(con, {k: R.CONFIG_DEFECTO[k][0] for k in claves}, usuario, rol)
