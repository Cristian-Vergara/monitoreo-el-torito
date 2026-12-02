"""
Acceso a la plataforma: cuentas de usuario, contraseñas cifradas, permisos por rol y bloqueo por intentos.

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026

No depende de Streamlit (se prueba con pytest). Las cuentas se definen en los Secrets de Streamlit
(.streamlit/secrets.toml en local, "Secrets" en Streamlit Cloud), no en la base de datos:

    [usuarios.operador1]
    nombre = "Nombre Apellido"
    rol = "Operador"            # Operador | Encargado ambiental | Administrador
    clave = "pbkdf2_sha256$<iteraciones>$<sal>$<hash>"

Las contraseñas se guardan cifradas con PBKDF2-HMAC-SHA256 (sal aleatoria de 16 bytes, 260.000 iteraciones)
y se comparan con hmac.compare_digest. Para crear una cuenta: python crear_usuario.py
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time

ROLES = ("Operador", "Encargado ambiental", "Administrador")
ALGORITMO = "pbkdf2_sha256"
ITERACIONES = 260_000
MIN_ITERACIONES = 200_000
LARGO_SAL = 16                 # bytes
LARGO_MIN_CLAVE = 8
MAX_INTENTOS = 5               # intentos fallidos seguidos con un mismo usuario
BLOQUEO_SEG = 5 * 60           # el usuario queda bloqueado 5 minutos
INACTIVIDAD_SEG = 30 * 60      # sin actividad por 30 minutos se vuelve a pedir el ingreso
PATRON_USUARIO = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")

# Qué puede hacer cada rol (se verifica en el servidor, no solo ocultando botones)
PERMISOS = {
    "cargar_datos": {"Operador", "Administrador"},          # archivos, campañas y corrección de valores
    "gestionar_alertas": {"Encargado ambiental", "Administrador"},
    "configurar": {"Encargado ambiental", "Administrador"},  # margen, corte, límite, umbrales, equipos, puntajes
    "configurar_capacidad": {"Administrador"},               # capacidad contratada y rangos de uso de la base
}


def puede(rol, accion: str) -> bool:
    return rol in PERMISOS[accion]


def exigir(rol, accion: str):
    """Lanza PermissionError (en español) si el rol no puede hacer la acción."""
    if not puede(rol, accion):
        raise PermissionError(f"El rol «{rol}» no tiene permiso para esta acción.")


# ---------------------------------------------------------------------------
# Contraseñas
# ---------------------------------------------------------------------------
def cifrar(clave: str, iteraciones: int = ITERACIONES, sal: bytes | None = None) -> str:
    """'pbkdf2_sha256$<iteraciones>$<sal hex>$<hash hex>' (sal aleatoria de 16 bytes)."""
    if iteraciones < MIN_ITERACIONES:
        raise ValueError(f"Se necesitan al menos {MIN_ITERACIONES:,} iteraciones.".replace(",", "."))
    sal = sal if sal is not None else secrets.token_bytes(LARGO_SAL)
    h = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), sal, iteraciones)
    return f"{ALGORITMO}${iteraciones}${sal.hex()}${h.hex()}"


def _partes(cifrada: str):
    """(iteraciones, sal, hash) o None si el formato no es válido."""
    try:
        alg, it, sal, h = str(cifrada).split("$")
        it = int(it)
        sal, h = bytes.fromhex(sal), bytes.fromhex(h)
    except (ValueError, TypeError):
        return None
    if alg != ALGORITMO or it < MIN_ITERACIONES or len(sal) < LARGO_SAL or len(h) != 32:
        return None
    return it, sal, h


def formato_valido(cifrada: str) -> bool:
    return _partes(cifrada) is not None


def verificar(clave: str, cifrada: str) -> bool:
    """True si la contraseña corresponde al hash. Formato inválido -> False (nunca lanza excepción)."""
    p = _partes(cifrada)
    if p is None or not isinstance(clave, str):
        return False
    it, sal, h = p
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), sal, it), h)


# Hash de relleno: si el usuario no existe se verifica igual contra él, para que la respuesta tarde lo mismo
_RELLENO = cifrar(secrets.token_hex(16))


# ---------------------------------------------------------------------------
# Cuentas
# ---------------------------------------------------------------------------
def normalizar_usuario(usuario) -> str:
    """El usuario no distingue mayúsculas ni espacios al inicio o al final."""
    return str(usuario or "").strip().lower()


def validar_clave_nueva(clave: str, repetida: str | None = None) -> list:
    e = []
    if len(clave or "") < LARGO_MIN_CLAVE:
        e.append(f"La contraseña debe tener al menos {LARGO_MIN_CLAVE} caracteres.")
    if repetida is not None and clave != repetida:
        e.append("Las contraseñas no coinciden.")
    return e


def validar_cuenta(usuario: str, datos) -> list:
    """Errores (en español) de una cuenta de los Secrets; lista vacía si es válida."""
    e = []
    if not PATRON_USUARIO.match(normalizar_usuario(usuario)):
        e.append(f"Usuario «{usuario}»: use de 2 a 32 letras minúsculas, números, punto, guion o guion bajo.")
    if not hasattr(datos, "get"):
        return e + [f"Usuario «{usuario}»: la cuenta debe tener nombre, rol y clave."]
    if "clave" not in datos and any(hasattr(v, "get") for v in datos.values()):
        return [f"Usuario «{usuario}»: parece un usuario con punto escrito sin comillas; en TOML escríbalo "
                f'así: [usuarios."{usuario}.{next(iter(datos))}"].']
    if not str(datos.get("nombre", "")).strip():
        e.append(f"Usuario «{usuario}»: falta el nombre.")
    if datos.get("rol") not in ROLES:
        e.append(f"Usuario «{usuario}»: rol «{datos.get('rol')}» no válido (use {', '.join(ROLES)}).")
    if not formato_valido(datos.get("clave", "")):
        e.append(f"Usuario «{usuario}»: la clave no tiene el formato pbkdf2_sha256$iteraciones$sal$hash "
                 f"(al menos {MIN_ITERACIONES:,} iteraciones); créela con crear_usuario.py.".replace(",", "."))
    return e


def leer_cuentas(secretos) -> tuple:
    """(cuentas, errores) a partir de los Secrets (st.secrets o un dict).

    cuentas: {usuario en minúsculas: {"usuario", "nombre", "rol", "clave"}} solo con las cuentas válidas.
    errores: problemas de formato (sin mostrar las claves). Una cuenta inválida no impide usar las demás."""
    try:
        bloque = secretos.get("usuarios") if hasattr(secretos, "get") else None
    except Exception:  # noqa: BLE001 — sin archivo de secrets
        bloque = None
    if not bloque:
        return {}, []
    if not hasattr(bloque, "items"):
        return {}, ["La sección [usuarios] de los Secrets no tiene el formato esperado."]
    cuentas, errores = {}, []
    for usuario, datos in bloque.items():
        err = validar_cuenta(usuario, datos)
        u = normalizar_usuario(usuario)
        if not err and u in cuentas:
            err = [f"Usuario «{usuario}» repetido (los usuarios no distinguen mayúsculas)."]
        if err:
            errores += err
            continue
        cuentas[u] = {"usuario": u, "nombre": str(datos["nombre"]).strip(), "rol": datos["rol"],
                      "clave": str(datos["clave"])}
    return cuentas, errores


def bloque_toml(usuario: str, nombre: str, rol: str, cifrada: str) -> str:
    """Bloque listo para pegar en .streamlit/secrets.toml o en los Secrets de Streamlit Cloud."""
    nombre = nombre.replace("\\", "\\\\").replace('"', '\\"')
    u = normalizar_usuario(usuario)
    # en TOML un punto en la clave crea tablas anidadas: los usuarios con punto van entre comillas
    clave_toml = u if re.fullmatch(r"[a-z0-9_-]+", u) else f'"{u}"'
    return (f"[usuarios.{clave_toml}]\n"
            f'nombre = "{nombre}"\n'
            f'rol = "{rol}"\n'
            f'clave = "{cifrada}"\n')


# ---------------------------------------------------------------------------
# Intentos fallidos y bloqueo (memoria compartida del servidor)
# ---------------------------------------------------------------------------
class ControlIntentos:
    """Cuenta los intentos fallidos por usuario (exista o no) y bloquea tras MAX_INTENTOS seguidos.

    Se guarda una sola instancia por servidor (st.cache_resource), así el contador es el mismo en todas las
    sesiones y pestañas. Es seguro para varios hilos."""

    def __init__(self, max_intentos: int = MAX_INTENTOS, bloqueo_seg: float = BLOQUEO_SEG):
        self.max_intentos = max_intentos
        self.bloqueo_seg = bloqueo_seg
        self._fallos = {}          # usuario -> n.º de fallos seguidos
        self._hasta = {}           # usuario -> instante (time.time) hasta el que está bloqueado
        self._candado = threading.Lock()

    def segundos_bloqueo(self, usuario: str, ahora: float | None = None) -> float:
        """Segundos que faltan para desbloquear (0 si no está bloqueado). Al vencer, el contador vuelve a 0."""
        u, ahora = normalizar_usuario(usuario), (time.time() if ahora is None else ahora)
        with self._candado:
            hasta = self._hasta.get(u, 0)
            if hasta and ahora >= hasta:
                self._hasta.pop(u, None)
                self._fallos.pop(u, None)
                return 0.0
            return max(0.0, hasta - ahora)

    def registrar_fallo(self, usuario: str, ahora: float | None = None) -> bool:
        """Suma un fallo. Devuelve True si con este fallo el usuario queda bloqueado."""
        u, ahora = normalizar_usuario(usuario), (time.time() if ahora is None else ahora)
        with self._candado:
            self._fallos[u] = self._fallos.get(u, 0) + 1
            if self._fallos[u] >= self.max_intentos:
                self._hasta[u] = ahora + self.bloqueo_seg
                return True
            return False

    def fallos(self, usuario: str) -> int:
        with self._candado:
            return self._fallos.get(normalizar_usuario(usuario), 0)

    def reiniciar(self, usuario: str):
        u = normalizar_usuario(usuario)
        with self._candado:
            self._fallos.pop(u, None)
            self._hasta.pop(u, None)


def autenticar(cuentas: dict, usuario: str, clave: str, control: ControlIntentos, ahora: float | None = None):
    """Intenta ingresar. Devuelve (resultado, cuenta):

    - ("ok", cuenta): usuario y contraseña correctos (se reinicia el contador);
    - ("incorrecto", None): usuario inexistente o contraseña incorrecta (mismo resultado para ambos);
    - ("bloqueado_ahora", None): falló y con este intento quedó bloqueado;
    - ("bloqueado", None): ya estaba bloqueado (no se verifica la contraseña)."""
    u = normalizar_usuario(usuario)
    if control.segundos_bloqueo(u, ahora) > 0:
        return "bloqueado", None
    cuenta = cuentas.get(u)
    ok = verificar(clave or "", cuenta["clave"] if cuenta else _RELLENO) and cuenta is not None
    if ok:
        control.reiniciar(u)
        return "ok", cuenta
    return ("bloqueado_ahora" if control.registrar_fallo(u, ahora) else "incorrecto"), None


def sesion_expirada(ultima_actividad: float | None, ahora: float | None = None,
                    limite_seg: float = INACTIVIDAD_SEG) -> bool:
    if ultima_actividad is None:
        return False
    return (time.time() if ahora is None else ahora) - ultima_actividad > limite_seg
