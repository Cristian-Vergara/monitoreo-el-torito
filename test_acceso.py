"""Pruebas del acceso (login, contraseñas, bloqueo y permisos). Ejecutar:  pytest -q

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026
"""
import os
import tomllib

import pandas as pd
import pytest

import acceso as AC

EJEMPLO = os.path.join(os.path.dirname(__file__), ".streamlit", "secrets.toml.ejemplo")


@pytest.fixture(scope="module")
def cuentas():
    secretos = {"usuarios": {
        "ana": {"nombre": "Ana Pérez", "rol": "Operador", "clave": AC.cifrar("clave-ana-1")},
        "Luis.Rojas": {"nombre": "Luis Rojas", "rol": "Administrador", "clave": AC.cifrar("clave-luis-1")},
    }}
    c, errores = AC.leer_cuentas(secretos)
    assert errores == []
    return c


# ---------------- cifrado y verificación ----------------
def test_cifrado_formato_y_sal_aleatoria():
    h1, h2 = AC.cifrar("mi-clave-123"), AC.cifrar("mi-clave-123")
    alg, it, sal, h = h1.split("$")
    assert alg == "pbkdf2_sha256" and int(it) >= 200_000 and len(bytes.fromhex(sal)) == 16 and len(h) == 64
    assert h1 != h2                                   # sal distinta: mismo texto, hash distinto
    assert "mi-clave-123" not in h1                   # nunca la contraseña en texto


def test_verificar_correcta_e_incorrecta():
    h = AC.cifrar("Clave-Segura-9")
    assert AC.verificar("Clave-Segura-9", h)
    assert not AC.verificar("clave-segura-9", h)     # distingue mayúsculas
    assert not AC.verificar("", h)


@pytest.mark.parametrize("mala", ["", "texto-plano", "pbkdf2_sha256$1000$00$00", "md5$260000$ab$cd",
                                  "pbkdf2_sha256$260000$zz$zz", None])
def test_verificar_formato_invalido_no_lanza(mala):
    assert AC.verificar("x", mala) is False and not AC.formato_valido(mala)


def test_minimo_de_iteraciones():
    with pytest.raises(ValueError):
        AC.cifrar("x", iteraciones=1000)


# ---------------- autenticación ----------------
def test_ingreso_correcto_usuario_sin_mayusculas(cuentas):
    ctl = AC.ControlIntentos()
    res, c = AC.autenticar(cuentas, "  LUIS.ROJAS ", "clave-luis-1", ctl)
    assert res == "ok" and c["rol"] == "Administrador" and c["usuario"] == "luis.rojas"


def test_contrasena_incorrecta_y_usuario_inexistente_dan_lo_mismo(cuentas):
    ctl = AC.ControlIntentos()
    assert AC.autenticar(cuentas, "ana", "otra-clave", ctl) == ("incorrecto", None)
    assert AC.autenticar(cuentas, "nadie", "clave-ana-1", ctl) == ("incorrecto", None)
    assert AC.autenticar(cuentas, "ana", "CLAVE-ANA-1", ctl) == ("incorrecto", None)


def test_bloqueo_tras_5_intentos_y_desbloqueo(cuentas):
    ctl = AC.ControlIntentos()
    t0 = 1_000_000.0
    resultados = [AC.autenticar(cuentas, "ana", f"mala-{i}", ctl, ahora=t0 + i)[0] for i in range(5)]
    assert resultados == ["incorrecto"] * 4 + ["bloqueado_ahora"]
    # bloqueado: ni con la contraseña correcta, ni escribiendo el usuario con mayúsculas
    assert AC.autenticar(cuentas, "ANA", "clave-ana-1", ctl, ahora=t0 + 10)[0] == "bloqueado"
    assert ctl.segundos_bloqueo("ana", ahora=t0 + 10) == pytest.approx(AC.BLOQUEO_SEG - 6)
    # otro usuario no se ve afectado
    assert AC.autenticar(cuentas, "luis.rojas", "clave-luis-1", ctl, ahora=t0 + 10)[0] == "ok"
    # pasados 5 minutos se desbloquea y el contador vuelve a cero
    assert AC.autenticar(cuentas, "ana", "clave-ana-1", ctl, ahora=t0 + 4 + AC.BLOQUEO_SEG + 1)[0] == "ok"
    assert ctl.fallos("ana") == 0


def test_ingreso_correcto_reinicia_el_contador(cuentas):
    ctl = AC.ControlIntentos()
    for i in range(4):
        AC.autenticar(cuentas, "ana", "mala", ctl)
    assert AC.autenticar(cuentas, "ana", "clave-ana-1", ctl)[0] == "ok" and ctl.fallos("ana") == 0


def test_usuario_inexistente_tambien_se_bloquea(cuentas):
    # así el bloqueo no revela si un usuario existe
    ctl = AC.ControlIntentos()
    res = [AC.autenticar(cuentas, "fantasma", "x", ctl)[0] for _ in range(5)]
    assert res[-1] == "bloqueado_ahora"


def test_sesion_expirada_por_inactividad():
    assert not AC.sesion_expirada(1000.0, ahora=1000.0 + AC.INACTIVIDAD_SEG)
    assert AC.sesion_expirada(1000.0, ahora=1000.0 + AC.INACTIVIDAD_SEG + 1)
    assert not AC.sesion_expirada(None, ahora=5.0)


# ---------------- formato de los Secrets ----------------
def test_rol_invalido_y_formatos_invalidos():
    secretos = {"usuarios": {
        "bien": {"nombre": "Bien", "rol": "Operador", "clave": AC.cifrar("clave-bien-1")},
        "rol.malo": {"nombre": "X", "rol": "Superusuario", "clave": AC.cifrar("clave-mala-1")},
        "sin.hash": {"nombre": "X", "rol": "Operador", "clave": "clave-en-texto"},
        "sin.nombre": {"rol": "Operador", "clave": AC.cifrar("clave-mala-2")},
        "Con Espacio": {"nombre": "X", "rol": "Operador", "clave": AC.cifrar("clave-mala-3")},
        "texto": "no es una tabla",
    }}
    cuentas, errores = AC.leer_cuentas(secretos)
    assert list(cuentas) == ["bien"]                      # las inválidas no impiden usar las demás
    texto = " ".join(errores)
    assert "rol «Superusuario» no válido" in texto and "formato pbkdf2_sha256" in texto
    assert "falta el nombre" in texto and "Con Espacio" in texto and "«texto»" in texto
    assert "clave-en-texto" not in texto                  # los errores no muestran claves


def test_usuarios_repetidos_por_mayusculas():
    h = AC.cifrar("clave-12345")
    _, errores = AC.leer_cuentas({"usuarios": {"ana": {"nombre": "A", "rol": "Operador", "clave": h},
                                               "ANA": {"nombre": "B", "rol": "Operador", "clave": h}}})
    assert any("repetido" in e for e in errores)


def test_sin_cuentas():
    assert AC.leer_cuentas({}) == ({}, [])
    assert AC.leer_cuentas({"usuarios": {}}) == ({}, [])
    assert AC.leer_cuentas({"usuarios": "x"})[1]


def test_bloque_toml_se_puede_pegar_y_leer_con_punto_en_el_usuario():
    txt = AC.bloque_toml("Demo.Operador", 'Ana "La" Pérez', "Operador", AC.cifrar("clave-123456"))
    assert txt.startswith('[usuarios."demo.operador"]')
    cuentas, errores = AC.leer_cuentas(tomllib.loads(txt))
    assert errores == [] and cuentas["demo.operador"]["nombre"] == 'Ana "La" Pérez'
    assert AC.verificar("clave-123456", cuentas["demo.operador"]["clave"])


def test_punto_sin_comillas_da_un_error_claro():
    txt = '[usuarios.demo.operador]\nnombre = "X"\nrol = "Operador"\nclave = "' + AC.cifrar("clave-123456") + '"\n'
    _, errores = AC.leer_cuentas(tomllib.loads(txt))
    assert errores and 'usuarios."demo.operador"' in errores[0]


def test_validacion_de_clave_nueva():
    assert AC.validar_clave_nueva("corta", "corta")
    assert AC.validar_clave_nueva("suficiente1", "distinta11") == ["Las contraseñas no coinciden."]
    assert AC.validar_clave_nueva("suficiente1", "suficiente1") == []


def test_cuentas_de_demostracion_del_ejemplo():
    with open(EJEMPLO, "rb") as fh:
        cuentas, errores = AC.leer_cuentas(tomllib.load(fh))
    assert errores == []
    assert {u: c["rol"] for u, c in cuentas.items()} == {
        "demo.operador": "Operador", "demo.encargado": "Encargado ambiental", "demo.admin": "Administrador"}
    for u, clave in [("demo.operador", "demo-operador"), ("demo.encargado", "demo-encargado"),
                     ("demo.admin", "demo-admin1")]:
        assert AC.verificar(clave, cuentas[u]["clave"])


# ---------------- permisos verificados en el servidor (almacen) ----------------
@pytest.mark.parametrize("rol, accion, permitido", [
    ("Operador", "cargar_datos", True), ("Encargado ambiental", "cargar_datos", False),
    ("Operador", "gestionar_alertas", False), ("Encargado ambiental", "gestionar_alertas", True),
    ("Operador", "configurar", False), ("Encargado ambiental", "configurar", True),
    ("Encargado ambiental", "configurar_capacidad", False), ("Administrador", "configurar_capacidad", True),
    (None, "cargar_datos", False), ("Superusuario", "configurar", False)])
def test_matriz_de_permisos(rol, accion, permitido):
    assert AC.puede(rol, accion) is permitido


def test_almacen_rechaza_acciones_sin_permiso(tmp_path):
    import almacen as A
    import reglas as R
    con = A.conectar(str(tmp_path / "permisos.db"))
    fila = R.normalizar(pd.DataFrame([{"fecha": "2023-01-01", "punto": "ET-0F", "parametro": "Sulfato",
                                       "valor": 100, "unidad": "mg/L"}]))
    with pytest.raises(PermissionError):
        A.insertar_con_carga(con, fila, "enc", "Archivo: x.csv", rol="Encargado ambiental")
    with pytest.raises(PermissionError):
        A.actualizar_valor(con, 1, 9.9, "enc", "Encargado ambiental", "motivo")
    with pytest.raises(PermissionError):
        A.guardar_config(con, {"margen_pct": 20}, "op", "Operador")
    with pytest.raises(PermissionError):
        A.guardar_config(con, {"capacidad_mb": 1}, "enc", "Encargado ambiental")
    with pytest.raises(PermissionError):
        A.guardar_equipos(con, A.leer_equipos(con), "op", "Operador")
    with pytest.raises(PermissionError):
        A.restablecer_equipos(con, "op", "Operador")
    for f, args in [(A.revisar_alerta, ("id", "r", "d")), (A.accion_alerta, ("id", "a")),
                    (A.cerrar_alerta, ("id", "v"))]:
        with pytest.raises(PermissionError):
            f(con, *args, "op", "Operador")
    assert con.execute("SELECT COUNT(*) FROM bitacora").fetchone()[0] == 0     # nada se registró
    assert A.leer_config(con)["margen_pct"] == 10.0
    assert A.insertar_con_carga(con, fila, "op", "Archivo: x.csv", rol="Operador") == 1
    con.close()


def test_crear_usuario_imprime_un_bloque_valido(monkeypatch, capsys):
    import crear_usuario
    respuestas = iter(["Mal Usuario!", "Operador.Uno", "Ana Pérez", "4", "1"])
    claves = iter(["corta", "corta", "clave-larga-1", "otra-clave-1", "clave-larga-1", "clave-larga-1"])
    monkeypatch.setattr("builtins.input", lambda _="": next(respuestas))
    monkeypatch.setattr("getpass.getpass", lambda _="": next(claves))
    assert crear_usuario.main() == 0
    salida = capsys.readouterr().out
    assert "al menos 8 caracteres" in salida and "no coinciden" in salida
    assert "clave-larga-1" not in salida                                   # nunca se imprime la contraseña
    bloque = salida[salida.index("[usuarios."):]
    cuentas, errores = AC.leer_cuentas(tomllib.loads(bloque))
    assert errores == [] and cuentas["operador.uno"]["rol"] == "Operador"
    assert AC.verificar("clave-larga-1", cuentas["operador.uno"]["clave"])
