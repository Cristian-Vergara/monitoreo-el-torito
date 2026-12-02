"""Casos de prueba del prototipo. Ejecutar:  pytest -q

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026
"""
import os

import pandas as pd
import pytest

import reglas as R

CSV = os.path.join(os.path.dirname(__file__), "datos", "torito_4_puntos.csv")


@pytest.fixture(scope="module")
def base():
    return R.validar(R.normalizar(pd.read_csv(CSV)))


def _con(base, filas):
    nuevo = R.normalizar(pd.DataFrame(filas))
    return R.validar(pd.concat([base[R.COLUMNAS], nuevo], ignore_index=True))


def test_k1_base_real(base):
    # Línea base del informe: 16 inválidos de 1.869 -> 99,1 %
    assert len(base) == 1869
    assert (~base["valido"]).sum() == 16
    assert round(R.k1(base), 1) == 99.1


def test_ph_fuera_de_rango_es_invalido(base):
    d = _con(base, [{"fecha": "2022-10-01", "punto": "Laguna AO-3", "parametro": "pH", "valor": 15, "unidad": "unidad pH"}])
    assert not d.iloc[-1]["valido"]
    assert "pH fuera" in d.iloc[-1]["motivo"]


def test_copia_repetida_se_detecta(base):
    fila = {"fecha": "2022-10-01", "punto": "ET-0F", "parametro": "Sulfato", "valor": 80, "unidad": "mg/L"}
    d = _con(base, [fila, fila])
    assert d.iloc[-2]["valido"] and not d.iloc[-1]["valido"]


def test_unidad_atipica(base):
    d = _con(base, [{"fecha": "2022-10-01", "punto": "ET-0F", "parametro": "Sulfato", "valor": 80, "unidad": "uS/cm"}])
    assert "Unidad atípica" in d.iloc[-1]["motivo"]


def test_anomalia_conductividad_no_se_descarta(base):
    an = base[base["anomalo"] != ""]
    assert len(an) == 1 and an.iloc[0]["valor"] == 18.67 and an.iloc[0]["valido"]


def test_linea_base_coincide_con_informe(base):
    b = R.linea_base(base).set_index(["punto", "clave"])
    assert b.loc[("Pozo 8/A", "Sulfato"), "minimo"] == pytest.approx(704.4)
    assert b.loc[("Pozo 8/A", "Sulfato"), "maximo"] == pytest.approx(1852.1)
    assert b.loc[("ET-0F", "Sulfato"), "maximo"] == pytest.approx(210.3)
    assert b.loc[("Laguna AO-3", "pH"), "n"] == 14


def test_sin_alertas_con_toda_la_base(base):
    assert R.generar_alertas(base, "2022-09-30").empty


def test_escenario_normal_sin_alerta(base):
    d = _con(base, [{"fecha": "2022-10-15", "punto": "Laguna AO-3", "parametro": "Sulfato", "valor": 1300,
                     "unidad": "mg/L", "simulado": 1}])
    assert R.generar_alertas(d, "2022-09-30").empty


def test_escenario_anomalo_pozo_genera_revision(base):
    a = R.generar_alertas(base, "2022-02-28", 10)
    pozo = a[(a["punto"] == "Pozo 8/A") & (a["parametro"] == "Sulfato")]
    assert (pozo["tipo"] == "Revisión").all()
    assert pd.Timestamp("2022-04-08 10:10") in set(pozo["fecha"])


def test_superacion_et0f_es_roja(base):
    d = _con(base, [{"fecha": "2022-10-15", "punto": "ET-0F", "parametro": "Sulfato", "valor": 300,
                     "unidad": "mg/L", "simulado": 1}])
    a = R.generar_alertas(d, "2022-09-30")
    assert list(a["tipo"]) == ["Posible superación normativa"]


def test_k2_k3():
    al = pd.DataFrame({"emitida": ["2022-10-01 08:00", "2022-10-01 08:00"],
                       "fecha_accion": ["2022-10-01 10:00", None],
                       "estado": ["Cerrada", "Abierta"], "verificacion": ["Remuestreo OK", None]})
    k2, k3 = R.k2_k3(al)
    assert k2 == pytest.approx(2.0) and k3 == pytest.approx(50.0)


def _variables(base, **extra):
    v = R.variables_desde_datos(base)
    v.update(kwh_anual=R.energia_kwh_anual(3, 30, 10, 8, 22), n_equipos=4, vcpu=2)
    v.update(extra)
    return v


def test_matriz_coincide_con_informe(base):
    mt, mp = R.calcular_matriz(_variables(base))
    assert dict(zip(mt["ID"], mt["P = M+E+D"])) == {"T1": 6, "T2": 8, "T3": 7, "T4": 7, "T5": 7, "T6": 6, "T7": 6,
                                                   "T8": 5, "T9": 5, "T10": 6, "T11": 6, "T12": 7}
    assert (mt["Prioridad"] == "Alta").sum() == 5 and (mp["Prioridad"] == "Alta").sum() == 7


def test_energia_ecuacion_1():
    assert R.energia_kwh_anual(3, 30, 10, 8, 22) == pytest.approx(211.2)


def test_matriz_se_recalcula_con_datos(base):
    _, mp = R.calcular_matriz(_variables(base))
    mt2, _ = R.calcular_matriz(_variables(base, sulfato_et0f_max=300))
    assert mt2.set_index("ID").loc["T3", "M"] == 3          # sobre el límite -> M3
    assert mt2.set_index("ID").loc["T3", "P = M+E+D"] == 8
    # sensibilidad: con P' las filas de la plataforma dejan de ser alta
    assert (mp["Prioridad P'"] == "Alta").sum() == 0


def test_valor_texto_genera_alerta_calidad_del_dato(base, tmp_path):
    # Un valor no numérico ("alto") posterior al corte: inválido y alerta "Calidad del dato" con valor vacío
    d = _con(base, [{"fecha": "2022-10-21 09:00", "punto": "ET-0F", "parametro": "Sulfato",
                     "valor": "alto", "unidad": "mg/L"}])
    assert not d.iloc[-1]["valido"]
    a = R.generar_alertas(d, "2022-09-30")
    assert list(a["tipo"]) == ["Calidad del dato"]
    assert pd.isna(a["valor"].iat[0])
    # se guarda y se vuelve a leer sin errores
    import almacen as A
    con = A.conectar(str(tmp_path / "prueba.db"))
    assert A.sincronizar_alertas(con, a) == 1
    leidas = A.leer_alertas(con)
    assert pd.isna(pd.to_numeric(leidas["valor"], errors="coerce").iat[0])
    con.close()


# ---------------------------------------------------------------------------
# Mejoras v2: reinicio concurrente, campaña, carga múltiple y corrección de datos
# ---------------------------------------------------------------------------
def test_escrituras_concurrentes_no_fallan(tmp_path):
    # Varias sesiones escriben a la vez por la misma conexión: el candado evita "bad parameter or other API misuse"
    import threading
    import almacen as A
    con = A.conectar(str(tmp_path / "concurrente.db"))
    fila = R.normalizar(pd.DataFrame([{"fecha": "2023-01-01", "punto": "ET-0F", "parametro": "Sulfato",
                                       "valor": 100, "unidad": "mg/L"}]))
    barrera = threading.Barrier(5)
    errores = []

    def escribir(i):
        try:
            barrera.wait()
            A.insertar_con_carga(con, fila, f"U{i}", "prueba")
            A.registrar(con, f"U{i}", "Operador", "prueba", "concurrente")
        except Exception as e:  # noqa: BLE001
            errores.append(repr(e))

    hilos = [threading.Thread(target=escribir, args=(i,)) for i in range(5)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert errores == []
    assert con.execute("SELECT COUNT(*) FROM registros").fetchone()[0] == 1869 + 5
    assert con.execute("SELECT COUNT(*) FROM bitacora").fetchone()[0] == 5
    con.close()


def test_version_oficial_sin_funciones_de_borrado():
    import almacen as A
    assert not hasattr(A, "reiniciar") and not hasattr(A, "borrar_simulados")


def _filas_campana(pares):
    return pd.DataFrame(pares, columns=["Parámetro", "Valor"])


def test_catalogo_de_campana(base):
    cat = R.catalogo_parametros(base)
    assert len(cat) == 49
    assert list(cat["etiqueta"][:4]) == ["pH", "Conductividad", "Sulfato", "Temperatura"]
    fila = cat.set_index("etiqueta")
    assert fila.loc["pH", "grupo"] == "Parámetros de terreno" and fila.loc["pH", "unidad"] == "unidad pH"
    assert fila.loc["Temperatura", "grupo"] == "Parámetros de terreno"
    assert fila.loc["Sulfato", "unidad"] == "mg/L"


def test_campana_tres_parametros_mismo_punto_y_fecha(base):
    cat = R.catalogo_parametros(base)
    filas = _filas_campana([("pH", "7,5"), ("Conductividad", "2500"), ("Temperatura", "18,2")])
    nuevos = R.registros_campana("Pozo 8/A", "2022-10-20 10:30", filas, True, cat)
    assert len(nuevos) == 3
    assert nuevos["punto"].nunique() == 1 and nuevos["fecha"].nunique() == 1
    assert list(nuevos["valor"]) == [7.5, 2500.0, 18.2]                       # coma decimal aceptada
    assert set(nuevos["simulado"]) == {1}
    d = _con(base, nuevos.to_dict("records"))
    ult = d.tail(3)
    assert ult["valido"].all()
    assert list(ult["clave"][:2]) == ["pH", "Conductividad"]                 # alimentan K9 y K10


def test_campana_ignora_filas_vacias(base):
    cat = R.catalogo_parametros(base)
    filas = _filas_campana([("pH", "7.1"), ("Conductividad", ""), ("Temperatura", None), (None, "5")])
    nuevos = R.registros_campana("ET-0F", "2022-10-20 10:00", filas, False, cat)
    assert len(nuevos) == 1 and nuevos["parametro"].iat[0] == "Potencial de Hidrógeno"


def test_carga_combinada_de_dos_archivos(base):
    a1 = b"fecha,punto,parametro,valor,unidad\n2022-10-20 09:00,ET-0F,Sulfato,120,mg/L\n"
    a2 = (b"fecha;punto;parametro;valor;unidad\n2022-10-21 09:00;Pozo 8/A;pH;7,4;unidad pH\n"
          b"2022-10-21 09:00;Pozo 8/A;Sulfato;1500;mg/L\n")
    roto = b"fecha,punto,parametro,unidad\n2022-10-20,ET-0F,Sulfato,mg/L\n"
    resumen, nuevos, chequeo = R.preparar_carga([("a1.csv", a1), ("a2.csv", a2), ("roto.csv", roto)],
                                                base[R.COLUMNAS])
    assert list(resumen["registros leídos"]) == [1, 2, 0]
    assert resumen.set_index("archivo").loc["roto.csv", "error"].startswith("Faltan columnas")
    assert set(nuevos) == {"a1.csv", "a2.csv"}                               # el archivo con error no bloquea
    assert len(chequeo) == 3 and chequeo["valido"].all()


def test_corregir_id_existente_deja_trazabilidad(tmp_path):
    import almacen as A
    con = A.conectar(str(tmp_path / "corr.db"))
    anterior = con.execute("SELECT valor FROM registros WHERE id=1").fetchone()[0]
    A.actualizar_valor(con, 1, 9.9, "Ana", "Operador", "error de digitación")
    assert con.execute("SELECT valor FROM registros WHERE id=1").fetchone()[0] == 9.9
    usuario, rol, evento, detalle = con.execute(
        "SELECT usuario, rol, evento, detalle FROM bitacora ORDER BY id DESC LIMIT 1").fetchone()
    assert (usuario, rol, evento) == ("Ana", "Operador", "Corrección de dato")
    assert f"{anterior} -> 9.9" in detalle and "Motivo: error de digitación" in detalle
    con.close()


def test_corregir_id_inexistente_no_corrige(tmp_path):
    import almacen as A
    con = A.conectar(str(tmp_path / "corr2.db"))
    with pytest.raises(ValueError, match="no existe"):
        A.actualizar_valor(con, 999999, 1.0, "Ana", "Operador", "prueba")
    assert con.execute("SELECT COUNT(*) FROM bitacora").fetchone()[0] == 0
    con.close()


# ---------------------------------------------------------------------------
# Correcciones con datos de prueba: punto vacío, punto desconocido, miles y carga robusta
# ---------------------------------------------------------------------------
def test_punto_vacio_queda_invalido_sin_excepcion(base):
    crudo = pd.DataFrame({"fecha": ["2023-04-05 10:00"], "punto": [float("nan")], "parametro": ["Sulfato"],
                          "valor": [90], "unidad": ["mg/L"]})
    d = _con(base, R.normalizar(crudo).to_dict("records"))
    assert not d.iloc[-1]["valido"] and "Punto vacío" in d.iloc[-1]["motivo"]


def test_punto_desconocido_queda_invalido(base):
    d = _con(base, [{"fecha": "2023-04-05 10:00", "punto": "Pozo 9", "parametro": "Sulfato", "valor": 90,
                     "unidad": "mg/L"}])
    assert not d.iloc[-1]["valido"] and "Punto desconocido (Pozo 9)" in d.iloc[-1]["motivo"]


@pytest.mark.parametrize("texto, esperado", [
    ("2.950", 2950.0), ("1.400,5", 1400.5), ("12.345.678", 12345678.0), ("7.4", 7.4), ("0.02", 0.02),
    ("0,02", 0.02), ("7,4", 7.4), ("2900.0", 2900.0), ("0.020", 0.02), ("-1.234", -1234.0)])
def test_conversion_de_numeros_con_miles_y_coma(texto, esperado):
    assert R.a_numero(texto) == pytest.approx(esperado)
    crudo = pd.DataFrame({"fecha": ["2023-05-10"], "punto": ["Laguna AO-3"], "parametro": ["pH"],
                          "valor": [texto], "unidad": ["unidad pH"]})
    assert R.normalizar(crudo)["valor"].iat[0] == pytest.approx(esperado)


def test_carga_de_tres_archivos_con_punto_vacio(base):
    bueno1 = b"fecha,punto,parametro,valor,unidad\n2023-01-11 10:00,Laguna AO-3,pH,7.7,unidad pH\n"
    bueno2 = (b"fecha;punto;parametro;valor;unidad\n10/05/2023;Laguna AO-3;Conductividad;2.950;uS/cm\n"
              b"10/05/2023;Laguna AO-3;Sulfato;1400,5;mg/L\n")
    vacio = b"fecha,punto,parametro,valor,unidad,calificador,fuente,simulado\n2023-04-05 10:00,,Sulfato,90,mg/L,Igual,x,1\n"
    resumen, nuevos, chequeo = R.preparar_carga(
        [("bueno1.csv", bueno1), ("bueno2.csv", bueno2), ("vacio.csv", vacio)], base[R.COLUMNAS])
    r = resumen.set_index("archivo")
    assert (r["error"] == "").all()                                        # ninguna excepción
    assert r.loc["bueno1.csv", "inválidos"] == 0 and r.loc["bueno2.csv", "inválidos"] == 0
    assert r.loc["vacio.csv", "inválidos"] == 1 and r.loc["vacio.csv", "observaciones"] == "Punto vacío"
    assert list(nuevos["bueno2.csv"]["valor"]) == [2950.0, 1400.5]          # miles y coma decimal


def test_carga_con_archivo_que_lanza_excepcion_no_bloquea(base, monkeypatch):
    original = R.normalizar

    def falla(df, *a, **k):
        if "raro" in str(k.get("fuente_por_defecto", "")):
            raise KeyError("columna rara")
        return original(df, *a, **k)

    monkeypatch.setattr(R, "normalizar", falla)
    ok = b"fecha,punto,parametro,valor,unidad\n2023-01-11 10:00,ET-0F,Sulfato,120,mg/L\n"
    resumen, nuevos, _ = R.preparar_carga([("ok.csv", ok), ("raro.csv", ok)], base[R.COLUMNAS])
    r = resumen.set_index("archivo")
    assert set(nuevos) == {"ok.csv"}
    assert r.loc["raro.csv", "error"].startswith("No se pudo procesar el archivo (KeyError)")


DATOS_PRUEBA = os.path.join(os.path.dirname(__file__), "datos", "prueba")   # archivos de prueba del repo


def test_carga_real_de_los_tres_archivos_de_prueba(base):
    nombres = ["2_anomalo_ene-mar_2023.csv", "5_excel_junio_2023.xlsx", "6_punto_vacio.csv"]
    archivos = [(n, open(os.path.join(DATOS_PRUEBA, n), "rb").read()) for n in nombres]
    resumen, nuevos, _ = R.preparar_carga(archivos, base[R.COLUMNAS])
    r = resumen.set_index("archivo")
    assert (r["error"] == "").all()
    assert (r.loc[nombres[0], "registros leídos"], r.loc[nombres[0], "inválidos"]) == (36, 0)
    assert (r.loc[nombres[1], "registros leídos"], r.loc[nombres[1], "inválidos"]) == (12, 0)
    assert r.loc[nombres[2], "observaciones"] == "Punto vacío"


# ===========================================================================
# Mejoras solicitadas por la profesora (cambios 1 a 5)
# ===========================================================================
import sqlite3  # noqa: E402

import almacen as A  # noqa: E402


# ---------------- Cambio 1: equipos uno por uno (Ecuación 1 por equipo) ----------------
def _equipos(filas):
    return pd.DataFrame(filas, columns=R.COLUMNAS_EQUIPO)


def test_equipos_iniciales_dan_el_mismo_kwh_que_antes():
    e = pd.DataFrame(R.EQUIPOS_INICIALES)
    assert R.kwh_anual_equipos(e) == R.energia_kwh_anual(3, 30, 10, 8, 22) == 211.2   # exactamente igual
    assert R.n_equipos_activos(e) == 3 + 1                                             # n_notebooks + router
    assert R.resumen_equipos(e) == "3 Notebook + 1 Router"


def test_ecuacion_1_por_equipo_con_especificaciones_distintas():
    e = _equipos([("Notebook A", "Notebook", 2, 45.0, 6.0, 20, True),
                  ("Monitor", "Monitor", 1, 25.0, 8.0, 22, True),
                  ("Impresora vieja", "Impresora", 1, 300.0, 1.0, 4, False)])     # inactiva: no suma
    por = R.energia_por_equipo(e)
    assert list(por["kwh_anual"]) == pytest.approx([2 * 45 * 6 * 20 * 12 / 1000, 25 * 8 * 22 * 12 / 1000, 0.0])
    assert R.kwh_anual_equipos(e) == pytest.approx(129.6 + 52.8)
    assert por["aporte_pct"].sum() == pytest.approx(100.0)
    assert R.n_equipos_activos(e) == 3


def test_validacion_de_equipos_en_espanol():
    e = _equipos([("N1", "Notebook", 1.5, 30.0, 8.0, 22, True),
                  ("N2", "Notebook", 1, 0.0, 25.0, 32, True),
                  ("", "Tostadora", -1, 30.0, 8.0, 22, True)])
    errores = " ".join(R.validar_equipos(e))
    assert "cantidad debe ser un número entero" in errores
    assert "potencia debe ser mayor que 0" in errores
    assert "como máximo 24" in errores and "como máximo 31" in errores
    assert "falta el nombre" in errores and "el tipo debe ser uno de" in errores
    assert R.validar_equipos(pd.DataFrame(R.EQUIPOS_INICIALES)) == []


def test_matriz_usa_total_de_equipos_y_kwh():
    v = {"ph_min": 7.0, "sulfato_pozo_mediana": 300.0, "sulfato_et0f_max": 100.0, "vcpu": 2,
         "kwh_anual": 1500.0, "n_equipos": 12}
    _, mp = R.calcular_matriz(v)
    m = mp.set_index("ID")["M"]
    assert (m["R3"], m["R4"]) == (2, 2)                  # 1.500 kWh/año > 1.000
    assert (m["R1"], m["R2"], m["R10"]) == (2, 2, 2)     # 12 equipos > 10


def test_guardar_equipos_agrega_modifica_quita_y_deja_bitacora(tmp_path):
    con = A.conectar(str(tmp_path / "eq.db"))
    e = A.leer_equipos(con)
    assert len(e) == 2 and R.kwh_anual_equipos(e) == 211.2
    e.loc[e["tipo"] == "Router", "potencia_w"] = 12.0                               # modificar
    e = e[e["tipo"] != "Notebook"]                                                  # quitar
    e = pd.concat([e, pd.DataFrame([{"id": None, "nombre": "Monitor 24\"", "tipo": "Monitor", "cantidad": 2,
                                     "potencia_w": 20.0, "horas_dia": 8.0, "dias_mes": 22, "activo": True}])])
    assert A.guardar_equipos(con, e, "Ana", "Encargado ambiental") == 3
    nuevo = A.leer_equipos(con)
    assert sorted(nuevo["tipo"]) == ["Monitor", "Router"]
    eventos = [r[0] for r in con.execute("SELECT evento FROM bitacora")]
    assert sorted(eventos) == ["Equipo agregado", "Equipo eliminado", "Equipo modificado"]
    detalle = con.execute("SELECT detalle FROM bitacora WHERE evento='Equipo modificado'").fetchone()[0]
    assert "potencia_w: 10 → 12" in detalle
    with pytest.raises(ValueError, match="como máximo 24"):
        A.guardar_equipos(con, nuevo.assign(horas_dia=30.0), "Ana", "Encargado ambiental")
    con.close()
    # al reabrir no se vuelven a sembrar los equipos iniciales
    con = A.conectar(str(tmp_path / "eq.db"))
    assert sorted(A.leer_equipos(con)["tipo"]) == ["Monitor", "Router"]
    con.close()


# ---------------- Cambio 2: capacidad de la base ----------------
@pytest.mark.parametrize("pct, nivel", [(0, "Estable"), (69.9, "Estable"), (70, "Alerta"), (90, "Alerta"),
                                        (90.1, "Crítico"), (120, "Crítico")])
def test_rango_de_uso_de_la_base(pct, nivel):
    assert R.rango_uso(pct, 70, 90)[0] == nivel


def test_porcentaje_de_uso():
    assert R.uso_pct(350, 500) == pytest.approx(70.0)
    assert R.rango_uso(R.uso_pct(350, 500))[1:] == (70.0, 90.0)


def test_crecimiento_y_proyeccion_de_llenado():
    cargas = pd.DataFrame({"momento": ["2026-01-01 10:00", "2026-01-16 10:00", "2026-03-02 10:00"],
                           "mb_antes": [10.0, 12.0, 13.0], "mb_despues": [12.0, 13.0, 16.0]})
    c = R.crecimiento_cargas(cargas)
    assert (c["n"], c["promedio"], c["minimo"], c["maximo"]) == (3, pytest.approx(2.0), 1.0, 3.0)
    ritmo = R.ritmo_mb_mes(cargas)                       # 6 MB en 60 días
    assert ritmo == pytest.approx(6 / (60 / R.DIAS_POR_MES))
    # con 16 MB usados de 100 MB: faltan 54 MB para el 70 % y 84 MB para el 100 %
    assert R.meses_hasta(16, 100, 70, ritmo) == pytest.approx(54 / ritmo)
    assert R.meses_hasta(16, 100, 100, ritmo) == pytest.approx(84 / ritmo)
    assert R.meses_hasta(80, 100, 70, ritmo) == 0.0     # ya alcanzado
    assert pd.isna(R.ritmo_mb_mes(cargas.head(1)))        # una sola carga: sin datos suficientes
    assert R.meses_hasta(16, 100, 70, 0.0) == float("inf")


def test_cada_carga_queda_registrada(tmp_path):
    con = A.conectar(str(tmp_path / "cargas.db"))
    inicial = A.leer_cargas(con)
    assert len(inicial) == 1 and inicial["n_registros"].iat[0] == 1869          # base inicial
    df = R.normalizar(pd.DataFrame([{"fecha": "2023-01-01", "punto": "ET-0F", "parametro": "Sulfato",
                                     "valor": 100 + i, "unidad": "mg/L"} for i in range(500)]))
    A.insertar_con_carga(con, df, "Ana", "Archivo: prueba.csv")
    c = A.leer_cargas(con).iloc[-1]
    assert (c["usuario"], c["origen"], c["n_registros"]) == ("Ana", "Archivo: prueba.csv", 500)
    assert c["mb_despues"] > c["mb_antes"] > 0
    assert A.tamano_mb(con) == pytest.approx(c["mb_despues"])
    con.close()


def test_alerta_de_capacidad_con_su_rango():
    assert R.alerta_capacidad(1.0, 500, 70, 90).empty                          # 0,2 %: Estable
    a = R.alerta_capacidad(0.8, 1.0, 70, 90).iloc[0]                           # 80 %: Alerta
    assert (a["tipo"], a["rango_min"], a["rango_max"], a["unidad"]) == (R.TIPO_CAPACIDAD, 70.0, 90.0, "%")
    assert a["valor"] == pytest.approx(80.0)
    c = R.alerta_capacidad(0.95, 1.0, 70, 90).iloc[0]                          # 95 %: Crítico, otra alerta
    assert (c["rango_min"], c["rango_max"]) == (90.0, 100.0) and c["id"] != a["id"]
    assert R.desvio(95, 90, 100, R.TIPO_CAPACIDAD) == (pytest.approx(5.0), pytest.approx(100 * 5 / 90))


# ---------------- Cambio 3: formato chileno ----------------
@pytest.mark.parametrize("x, kw, esperado", [
    (1234.5, {}, "1.234,5"), (1234567.891, {"dec": 2}, "1.234.567,89"), (211.2, {"dec": 0}, "211"),
    (7.0, {}, "7"), (0.02, {}, "0,02"), (-1234.5, {"dec": 1}, "-1.234,5"), (2022, {"miles": False}, "2022"),
    (float("nan"), {}, "—"), (None, {}, "—"), (99.1, {"dec": 1, "suf": " %"}, "99,1 %")])
def test_formato_chileno(x, kw, esperado):
    assert R.fmt_num(x, **kw) == esperado


def test_formato_de_fechas_y_tablas():
    assert R.fmt_fecha("2022-10-15 10:00:00") == "15/10/2022 10:00"
    assert R.fmt_fecha(pd.Timestamp("2022-10-15"), hora=False) == "15/10/2022"
    df = pd.DataFrame({"id": [12345], "año": [2022], "valor": [1234.5], "n": [1869],
                       "fecha": [pd.Timestamp("2022-04-08 10:10")]})
    html = R.formato_cl(df).to_html()
    for texto in (">12345<", ">2022<", ">1.234,5<", ">1.869<", ">08/04/2022 10:10<"):
        assert texto in html
    assert df["valor"].iat[0] == 1234.5                                         # los datos no cambian


# ---------------- Cambio 4: cada alerta guarda su rango ----------------
def test_rango_guardado_en_alerta_de_revision(base):
    a = R.generar_alertas(base, "2022-02-28", 10)
    rev = a[(a["tipo"] == "Revisión") & (a["punto"] == "Pozo 8/A") & (a["parametro"] == "Sulfato")].iloc[0]
    b = R.linea_base(base, "2022-02-28").set_index(["punto", "clave"]).loc[("Pozo 8/A", "Sulfato")]
    lo, hi = R.rango_ampliado(b["minimo"], b["maximo"], 10)
    assert (rev["rango_min"], rev["rango_max"], rev["unidad"]) == (pytest.approx(lo), pytest.approx(hi), "mg/L")
    assert not lo <= rev["valor"] <= hi                                         # el mismo rango que decidió


def test_rango_guardado_en_superacion_normativa(base):
    d = _con(base, [{"fecha": "2022-10-15", "punto": "ET-0F", "parametro": "Sulfato", "valor": 300,
                     "unidad": "mg/L", "simulado": 1}])
    a = R.generar_alertas(d, "2022-09-30").iloc[0]
    assert pd.isna(a["rango_min"]) and a["rango_max"] == 250.0 and a["unidad"] == "mg/L"
    t = R.columnas_rango_alertas(pd.DataFrame([a])).iloc[0]
    assert t["Rango aceptado"] == "≤ 250 mg/L"
    assert t["desvio"] == pytest.approx(50.0) and t["desvio_pct"] == pytest.approx(20.0)
    assert t["Desvío"] == "+50 mg/L (+20,0 %)"


def test_limite_et0f_configurable(base):
    d = _con(base, [{"fecha": "2022-10-15", "punto": "ET-0F", "parametro": "Sulfato", "valor": 220,
                     "unidad": "mg/L", "simulado": 1}])
    assert not (R.generar_alertas(d, "2022-09-30")["tipo"] == "Posible superación normativa").any()
    a = R.generar_alertas(d, "2022-09-30", limite_et0f=200)
    assert list(a["tipo"]) == ["Posible superación normativa"] and a["rango_max"].iat[0] == 200


def test_rango_guardado_en_calidad_del_dato(base):
    d = _con(base, [{"fecha": "2022-10-15", "punto": "Laguna AO-3", "parametro": "pH", "valor": 15,
                     "unidad": "unidad pH"},
                    {"fecha": "2022-10-16", "punto": "ET-0F", "parametro": "Sulfato", "valor": -5, "unidad": "mg/L"},
                    {"fecha": "2022-10-17", "punto": "ET-0F", "parametro": "Sulfato", "valor": 80, "unidad": "uS/cm"}])
    a = R.generar_alertas(d, "2022-09-30").set_index("fecha")
    assert tuple(a.loc[pd.Timestamp("2022-10-15"), ["rango_min", "rango_max", "unidad"]]) == (0.0, 14.0, "unidad pH")
    neg = a.loc[pd.Timestamp("2022-10-16")]
    assert neg["rango_min"] == 0.0 and pd.isna(neg["rango_max"])
    unidad = a.loc[pd.Timestamp("2022-10-17")]                                  # unidad atípica: no aplica rango
    assert pd.isna(unidad["rango_min"]) and pd.isna(unidad["rango_max"]) and pd.isna(unidad["unidad"])
    t = R.columnas_rango_alertas(a.reset_index())
    assert list(t["Rango aceptado"]) == ["0 – 14 unidad pH", "≥ 0 mg/L", "—"]


def test_rango_se_guarda_en_la_base_y_alertas_antiguas_muestran_guion(base, tmp_path):
    con = A.conectar(str(tmp_path / "al.db"))
    d = _con(base, [{"fecha": "2022-10-15", "punto": "ET-0F", "parametro": "Sulfato", "valor": 300,
                     "unidad": "mg/L"}])
    A.sincronizar_alertas(con, R.generar_alertas(d, "2022-09-30"))
    A.sincronizar_alertas(con, R.alerta_capacidad(0.9, 1.0, 70, 90))
    con.execute("INSERT INTO alertas (id, tipo, punto, parametro, valor) VALUES ('viejo', 'Revisión', 'ET-0F', "
                "'Sulfato', 99)")
    con.commit()
    t = R.columnas_rango_alertas(A.leer_alertas(con)).set_index("id")
    assert t.loc["viejo", "Rango aceptado"] == "—" and t.loc["viejo", "Desvío"] == "—"
    sup = t[t["tipo"] == "Posible superación normativa"].iloc[0]
    assert sup["rango_max"] == 250.0 and sup["unidad"] == "mg/L"
    cap = t[t["tipo"] == R.TIPO_CAPACIDAD].iloc[0]
    assert (cap["rango_min"], cap["rango_max"], cap["Rango aceptado"]) == (70.0, 90.0, "70 – 90 %")
    con.close()


def test_tabla_de_rangos_vigentes(base):
    t = R.rangos_vigentes(R.linea_base(base), 10).set_index(["Punto", "Parámetro"])
    assert len(t) == 12
    f = t.loc[("Pozo 8/A", "Sulfato")]
    assert (f["Mínimo histórico"], f["Máximo histórico"]) == (pytest.approx(704.4), pytest.approx(1852.1))
    assert f["Rango ampliado (máx.)"] == pytest.approx(1852.1 + 0.1 * (1852.1 - 704.4))
    assert t.loc[("ET-0F", "Sulfato"), "Límite normativo"] == 250.0
    assert pd.isna(t.loc[("Pozo 8/A", "Sulfato"), "Límite normativo"])


# ---------------- Cambio 5: configuración persistente ----------------
def test_configuracion_persiste_y_deja_bitacora(tmp_path):
    ruta = str(tmp_path / "cfg.db")
    con = A.conectar(ruta)
    cfg = A.leer_config(con)
    assert (cfg["margen_pct"], cfg["limite_sulfato_et0f"], cfg["capacidad_mb"]) == (10.0, 250.0, 500.0)
    assert (cfg["cap_alerta_pct"], cfg["cap_critico_pct"]) == (70.0, 90.0)
    assert cfg["corte_linea_base"] == pd.Timestamp("2022-09-27").date()          # fecha oficial
    assert A.guardar_config(con, {"margen_pct": 15, "u_ph_u1": 6.5}, "Ana", "Encargado ambiental") == 2
    con.close()
    con2 = A.conectar(ruta)                                                        # otra sesión / reinicio
    cfg2 = A.leer_config(con2)
    assert cfg2["margen_pct"] == 15.0 and cfg2["u_ph_u1"] == 6.5
    filas = con2.execute("SELECT usuario, evento, detalle FROM bitacora ORDER BY id").fetchall()
    assert len(filas) == 1                                                         # UNA entrada con los 2 cambios
    assert filas[0][:2] == ("Ana", "Cambio de configuración")
    assert "[margen_pct]: 10 → 15" in filas[0][2] and "[u_ph_u1]: 6 → 6,5" in filas[0][2]
    quien = con2.execute("SELECT modificado_por FROM configuracion WHERE clave='margen_pct'").fetchone()[0]
    assert quien == "Ana"
    with pytest.raises(ValueError, match="0 < Alerta < Crítico"):
        A.guardar_config(con2, {"cap_alerta_pct": 95}, "Ana", "Administrador")
    assert A.leer_config(con2)["cap_alerta_pct"] == 70.0                           # no se guardó nada
    A.restablecer_config(con2, ["margen_pct"], "Ana", "Encargado ambiental")
    assert A.leer_config(con2)["margen_pct"] == 10.0
    con2.close()


def test_guardar_sin_cambios_no_escribe_bitacora(tmp_path):
    con = A.conectar(str(tmp_path / "cfg2.db"))
    assert A.guardar_config(con, {"margen_pct": 10}, "Ana", "Administrador") == 0
    assert con.execute("SELECT COUNT(*) FROM bitacora").fetchone()[0] == 0
    con.close()


# ---------------- Migración de una base antigua ----------------
ESQUEMA_ANTIGUO = """
CREATE TABLE registros (id INTEGER PRIMARY KEY AUTOINCREMENT, fuente TEXT, fecha TEXT, punto TEXT, parametro TEXT,
    valor REAL, unidad TEXT, calificador TEXT, grupo TEXT, simulado INTEGER DEFAULT 0);
CREATE TABLE alertas (id TEXT PRIMARY KEY, tipo TEXT, punto TEXT, parametro TEXT, fecha_dato TEXT, valor REAL,
    criterio TEXT, simulado INTEGER, emitida TEXT, estado TEXT, responsable TEXT, decision TEXT, revisada TEXT,
    accion TEXT, fecha_accion TEXT, verificacion TEXT, cerrada TEXT);
CREATE TABLE bitacora (id INTEGER PRIMARY KEY AUTOINCREMENT, momento TEXT, usuario TEXT, rol TEXT, evento TEXT,
    detalle TEXT);
"""


def test_migracion_de_base_antigua_sin_perder_datos(tmp_path):
    ruta = str(tmp_path / "antigua.db")
    c = sqlite3.connect(ruta)
    c.executescript(ESQUEMA_ANTIGUO)
    c.executemany("INSERT INTO registros (fuente, fecha, punto, parametro, valor, unidad, calificador, grupo, simulado)"
                  " VALUES ('x', ?, 'ET-0F', 'Sulfato', ?, 'mg/L', 'Igual', 'Aniones mayoritarios', 0)",
                  [(f"2022-0{m}-01 10:00:00", 100 + m) for m in range(1, 8)])
    c.execute("INSERT INTO alertas (id, tipo, punto, parametro, fecha_dato, valor, criterio, simulado, emitida, estado)"
              " VALUES ('a1', 'Revisión', 'ET-0F', 'Sulfato', '2022-07-01 10:00:00', 107, 'viejo', 0,"
              " '2022-08-01 00:00:00', 'Cerrada')")
    c.execute("INSERT INTO bitacora (momento, usuario, rol, evento, detalle) VALUES ('2022-08-01', 'QA', 'Operador',"
              " 'prueba', 'antes')")
    c.commit()
    c.close()

    con = A.conectar(ruta)
    assert {"rango_min", "rango_max", "unidad"} <= set(A.columnas(con, "alertas"))
    conteo = A.conteo_tablas(con)
    assert (conteo["registros"], conteo["alertas"], conteo["bitacora"]) == (7, 1, 1)   # no se perdió nada
    assert conteo["equipos"] == 2 and conteo["configuracion"] > 0 and conteo["cargas"] == 0
    al = A.leer_alertas(con).iloc[0]
    assert (al["estado"], al["criterio"]) == ("Cerrada", "viejo") and pd.isna(al["rango_min"])
    assert R.columnas_rango_alertas(A.leer_alertas(con))["Rango aceptado"].iat[0] == "—"
    assert A.leer_config(con)["corte_linea_base"] == R.CORTE_OFICIAL          # fecha oficial fija
    assert R.kwh_anual_equipos(A.leer_equipos(con)) == 211.2
    con.close()
    # una segunda apertura no duplica nada (migración idempotente)
    con = A.conectar(ruta)
    assert A.conteo_tablas(con)["equipos"] == 2 and A.migrar(con) == []
    con.close()


def test_vacios_se_muestran_como_guion():
    df = pd.DataFrame({"Potencia (W)": [30.0, None], "Equipo": ["Notebook", None], "Cantidad": [3, 4]})
    d = R.vacios_como_texto(df)
    assert list(d["Potencia (W)"]) == ["30", "—"] and list(d["Equipo"]) == ["Notebook", "—"]
    assert d["Cantidad"].dtype.kind == "i"                    # sin vacíos: conserva el tipo numérico


# ---------------------------------------------------------------------------
# Ajustes: fecha de corte oficial, configuración guardada en bloque, restablecer equipos, datos de prueba
# ---------------------------------------------------------------------------
def test_corte_oficial_es_el_ultimo_dato_real_de_la_carga_inicial():
    crudo = pd.read_csv(CSV)
    assert pd.to_datetime(crudo["fecha"]).max().date() == R.CORTE_OFICIAL == pd.Timestamp("2022-09-27").date()


def test_restablecer_corte_vuelve_a_la_fecha_oficial_aunque_haya_datos_nuevos(tmp_path):
    con = A.conectar(str(tmp_path / "corte.db"))
    nuevos = R.normalizar(pd.DataFrame([{"fecha": "2023-03-01", "punto": "ET-0F", "parametro": "Sulfato",
                                         "valor": 320, "unidad": "mg/L"}]))
    A.insertar_con_carga(con, nuevos, "Ana", "Archivo: nuevo.csv")                 # dato REAL posterior
    A.guardar_config(con, {"corte_linea_base": "2023-06-30"}, "Ana", "Encargado ambiental")
    A.restablecer_config(con, ["corte_linea_base"], "Ana", "Encargado ambiental")
    corte = A.leer_config(con)["corte_linea_base"]
    assert corte == pd.Timestamp("2022-09-27").date()                               # no el último dato cargado
    dv = R.validar(A.leer_registros(con))
    assert "Posible superación normativa" in set(R.generar_alertas(dv, corte)["tipo"])   # el dato nuevo alerta
    con.close()


def test_cambios_de_configuracion_se_comparan_normalizados():
    actual = {"margen_pct": 10.0, "u_ph_u1": 6.0, "corte_linea_base": R.CORTE_OFICIAL}
    assert R.cambios_config(actual, {"margen_pct": 10, "u_ph_u1": 6.0, "corte_linea_base": "2022-09-27"}) == {}
    dif = R.cambios_config(actual, {"margen_pct": 15, "u_ph_u1": 6.0})
    assert dif == {"margen_pct": (10.0, 15)}
    assert R.detalle_cambios_config(dif) == ("Margen de tolerancia sobre el rango histórico (% del ancho) "
                                             "[margen_pct]: 10 → 15")


def test_configuracion_invalida_no_guarda_nada(tmp_path):
    con = A.conectar(str(tmp_path / "inv.db"))
    with pytest.raises(ValueError):
        A.guardar_config(con, {"margen_pct": 20, "cap_alerta_pct": 95}, "Ana", "Administrador")   # 95 > 90
    cfg = A.leer_config(con)
    assert cfg["margen_pct"] == 10.0 and cfg["cap_alerta_pct"] == 70.0
    assert con.execute("SELECT COUNT(*) FROM bitacora").fetchone()[0] == 0
    con.close()


def test_restablecer_equipos_iniciales(tmp_path):
    con = A.conectar(str(tmp_path / "rest.db"))
    assert A.restablecer_equipos(con, "Ana", "Encargado ambiental") is False         # ya eran los iniciales
    e = A.leer_equipos(con).assign(potencia_w=50.0)
    A.guardar_equipos(con, e, "Ana", "Encargado ambiental")
    assert R.kwh_anual_equipos(A.leer_equipos(con)) != 211.2
    assert A.restablecer_equipos(con, "Luis", "Administrador") is True
    assert R.kwh_anual_equipos(A.leer_equipos(con)) == 211.2
    ult = con.execute("SELECT usuario, evento, detalle FROM bitacora ORDER BY id DESC LIMIT 1").fetchone()
    assert ult[:2] == ("Luis", "Equipos restablecidos") and "50 W" in ult[2] and "→" in ult[2]
    con.close()


def test_datos_de_prueba_estan_en_el_repo():
    esperados = ["1_normal_oct-dic_2022.csv", "2_anomalo_ene-mar_2023.csv", "3_errores_abril_2023.csv",
                 "4_formato_chileno_mayo_2023.csv", "5_excel_junio_2023.xlsx", "6_punto_vacio.csv",
                 "LEEME_resultados_esperados.txt"]
    assert all(os.path.isfile(os.path.join(DATOS_PRUEBA, n)) for n in esperados)


def test_archivo_anomalo_genera_las_13_alertas_del_leeme(base):
    # LEEME: con la línea base oficial (27/09/2022), 2_anomalo da 2 superaciones y 11 revisiones
    datos = open(os.path.join(DATOS_PRUEBA, "2_anomalo_ene-mar_2023.csv"), "rb").read()
    _, nuevos, _ = R.preparar_carga([("2_anomalo.csv", datos)], base[R.COLUMNAS])
    d = R.validar(pd.concat([base[R.COLUMNAS], nuevos["2_anomalo.csv"]], ignore_index=True))
    a = R.generar_alertas(d, R.CORTE_OFICIAL)
    assert (a["tipo"] == "Posible superación normativa").sum() == 2 and (a["tipo"] == "Revisión").sum() == 11


# ---------------------------------------------------------------------------
# Autores (una sola constante, usada en la app, los informes, el README y los encabezados)
# ---------------------------------------------------------------------------
LINEAS_AUTORES = [
    "Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1",
    "Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara",
    "Profesora: Carolina Parodi",
    "Año: 2026",
]
RAIZ_REPO = os.path.dirname(os.path.abspath(__file__))


def test_constante_de_autores_exacta():
    assert R.lineas_autores() == LINEAS_AUTORES
    assert len(R.AUTORES["autores"]) == 5 and R.AUTORES["anio"] == 2026
    assert all(linea.replace("  ", "") in R.autores_markdown() for linea in LINEAS_AUTORES)


def test_encabezado_de_autores_en_cada_archivo_py():
    import glob
    for ruta in glob.glob(os.path.join(RAIZ_REPO, "*.py")):
        doc = open(ruta, encoding="utf-8").read().split('"""')[1]
        assert LINEAS_AUTORES[0] in doc and LINEAS_AUTORES[1] in doc, os.path.basename(ruta)
        assert "Profesora: Carolina Parodi" in doc and "2026" in doc, os.path.basename(ruta)


def test_autores_en_readme_y_autores_md():
    for nombre in ("README.md", "AUTORES.md"):
        texto = open(os.path.join(RAIZ_REPO, nombre), encoding="utf-8").read()
        assert all(linea in texto for linea in LINEAS_AUTORES), nombre
    assert open(os.path.join(RAIZ_REPO, "README.md"), encoding="utf-8").read().index("## Autores") < 200


def test_autores_en_los_html_de_salida():
    import informe as INF
    assert all(linea in INF.html_dashboard([], [], []) for linea in LINEAS_AUTORES)
    assert all(linea in INF._pie_autores() for linea in LINEAS_AUTORES)


def test_pie_del_sitio_sin_seccion_ni_grupo():
    pie = R.pie_sitio()
    assert "Universidad Tecnológica Metropolitana (UTEM)" in pie and "Facultad de Ingeniería" in pie
    assert "Sección" not in pie and "Grupo" not in pie
    assert "Carolina Parodi" in pie and "2026" in pie


# ---------------------------------------------------------------------------
# Gráficos del Dashboard: preparación de datos (reglas.py, sin Streamlit)
# ---------------------------------------------------------------------------
def _dv(filas):
    return R.validar(R.normalizar(pd.DataFrame(filas)))


def _med(fecha, punto, param, valor, simulado=0):
    unidad = R.UNIDAD_CLAVE[param]
    return {"fecha": fecha, "punto": punto, "parametro": param, "valor": valor, "unidad": unidad,
            "calificador": "Igual", "grupo": "Parámetros de terreno" if param != "Sulfato" else "Aniones",
            "fuente": "Prueba", "simulado": simulado}


def test_fmt_capacidad_muestra_los_decimales_necesarios():
    assert R.fmt_capacidad(0.26) == "0,26"
    assert R.fmt_capacidad(0.25) == "0,25"
    assert R.fmt_capacidad(500) == "500"
    assert R.fmt_capacidad(1500) == "1.500"
    assert R.fmt_capacidad(2.5) == "2,5"


def test_pares_mismo_punto_y_dia_con_promedio_diario():
    dv = _dv([_med("2022-01-10 09:00", "Pozo 8/A", "Sulfato", 100), _med("2022-01-10 15:00", "Pozo 8/A", "Sulfato", 200),
              _med("2022-01-10 10:00", "Pozo 8/A", "Conductividad", 1000),
              _med("2022-02-10", "Pozo 8/A", "Sulfato", 300),                        # sin conductividad: no se empareja
              _med("2022-01-10", "ET-0F", "Conductividad", 500, simulado=1), _med("2022-01-10", "ET-0F", "Sulfato", 50)])
    p = R.pares_sulfato_conductividad(dv)
    assert len(p) == 2
    pozo = p[p["punto"] == "Pozo 8/A"].iloc[0]
    assert pozo["sulfato"] == 150 and pozo["conductividad"] == 1000 and pozo["simulado"] == 0
    assert p[p["punto"] == "ET-0F"].iloc[0]["simulado"] == 1          # basta una medición simulada en el par
    assert list(R.pares_sulfato_conductividad(dv, ["ET-0F"])["punto"]) == ["ET-0F"]   # respeta el filtro


def test_correlacion_caso_conocido():
    # conductividad = 10·sulfato + 5 -> r = 1 exacto; en el otro punto, relación inversa perfecta -> r = -1
    filas = []
    for i, s in enumerate([100, 200, 300, 400]):
        f = f"2022-0{i + 1}-15"
        filas += [_med(f, "Pozo 8/A", "Sulfato", s), _med(f, "Pozo 8/A", "Conductividad", 10 * s + 5)]
        filas += [_med(f, "Dren AO-1", "Sulfato", s), _med(f, "Dren AO-1", "Conductividad", 5000 - s)]
    c = R.correlacion_por_punto(R.pares_sulfato_conductividad(_dv(filas))).set_index("punto")
    assert c.loc["Pozo 8/A", "r"] == pytest.approx(1.0)
    assert c.loc["Pozo 8/A", "pendiente"] == pytest.approx(10.0)
    assert c.loc["Pozo 8/A", "intercepto"] == pytest.approx(5.0)
    assert c.loc["Dren AO-1", "r"] == pytest.approx(-1.0)
    # caso conocido no trivial: x = 1..5, y = 2, 4, 5, 4, 5 -> r = 0,7746
    pares = pd.DataFrame({"punto": "ET-0F", "dia": pd.date_range("2022-01-01", periods=5),
                          "sulfato": [1, 2, 3, 4, 5], "conductividad": [2, 4, 5, 4, 5], "simulado": 0})
    assert R.correlacion_por_punto(pares).iloc[0]["r"] == pytest.approx(0.774597, abs=1e-6)
    assert R.texto_correlacion(0.7746) == "fuerte, positiva"


def test_correlacion_con_pocos_pares_queda_vacia_y_separa_reales():
    pares = pd.DataFrame({"punto": "ET-0F", "dia": pd.date_range("2022-01-01", periods=4),
                          "sulfato": [1, 2, 3, 4], "conductividad": [1, 2, 3, 40], "simulado": [0, 0, 1, 1]})
    c = R.correlacion_por_punto(pares).iloc[0]
    assert c["n"] == 4 and c["n_reales"] == 2
    assert not pd.isna(c["r"]) and pd.isna(c["r_reales"])        # 2 pares reales < 3
    assert R.texto_correlacion(float("nan")) == "sin datos suficientes"


def test_correlacion_base_real_pozo(base):
    c = R.correlacion_por_punto(R.pares_sulfato_conductividad(base)).set_index("punto")
    assert set(c.index) <= set(R.PUNTOS) and c.loc["Pozo 8/A", "n"] >= 3
    assert -1 <= c.loc["Pozo 8/A", "r"] <= 1


def test_datos_cajas_separa_hasta_el_corte_y_posteriores():
    dv = _dv([_med("2022-09-01", "ET-0F", "Sulfato", 100), _med("2022-09-27 18:00", "ET-0F", "Sulfato", 110),
              _med("2022-09-20", "ET-0F", "Sulfato", 999, simulado=1),           # simulado antes del corte: fuera
              _med("2022-10-05", "ET-0F", "Sulfato", 300, simulado=1), _med("2022-10-06", "ET-0F", "Sulfato", 120),
              _med("2022-10-05", "ET-0F", "pH", 7)])
    c = R.datos_cajas(dv, "Sulfato", "2022-09-27")
    assert list(c["valor"]) == [100, 110, 300, 120]
    assert list(c["periodo"]) == [R.PERIODO_BASE] * 2 + [R.PERIODO_POSTERIOR] * 2
    r = R.resumen_cajas(c)
    assert r.iloc[0]["periodo"] == R.PERIODO_BASE and r.iloc[0]["mediana"] == 105
    assert R.datos_cajas(dv, "Sulfato", "2022-09-27", ["Pozo 8/A"]).empty


def test_conteo_mensual_incluye_meses_vacios():
    dv = _dv([_med("2022-01-10", "ET-0F", "pH", 7), _med("2022-01-10", "ET-0F", "Sulfato", 100),
              _med("2022-01-20", "Pozo 8/A", "Conductividad", 900),
              _med("2022-04-03", "ET-0F", "pH", 7.1),
              _med("2022-04-03", "ET-0F", "pH", -3)])                          # inválido: no se cuenta
    c = R.conteo_mensual(dv, ["ET-0F", "Pozo 8/A"])
    assert len(c) == 4 * 2                                                     # ene–abr × 2 puntos
    et = c[c["punto"] == "ET-0F"].set_index("mes")
    assert list(et["total"]) == [2, 0, 0, 1]                                   # feb y mar vacíos
    assert et.loc[pd.Timestamp("2022-01-01"), "Sulfato"] == 1
    m = R.matriz_conteo(c)
    assert list(m.index) == ["Pozo 8/A", "ET-0F"] and m.shape == (2, 4)
    assert (m.loc["Pozo 8/A"] == [1, 0, 0, 0]).all()
    d = R.detalle_conteo(c)                                                    # [punto][mes] -> [pH, Cond., Sulfato]
    assert d[0][0] == [0, 1, 0] and d[1][0] == [1, 0, 1] and d[1][3] == [1, 0, 0]
    assert R.conteo_mensual(dv, []).empty


def test_conteo_mensual_base_real_tiene_meses_sin_datos(base):
    c = R.conteo_mensual(base)
    assert set(c["punto"]) == set(R.PUNTOS)
    assert c["total"].sum() == int((base["valido"] & base["clave"].notna()).sum())
    assert (c["total"] == 0).any()


def test_indicador_limite_et0f_con_distintos_cortes():
    dv = _dv([_med("2022-01-10", "ET-0F", "Sulfato", 240), _med("2022-03-10", "ET-0F", "Sulfato", 210),
              _med("2022-05-10", "Pozo 8/A", "Sulfato", 1500)])
    g = R.indicador_limite_et0f(dv, 250)                                       # usa el ÚLTIMO dato de ET-0F
    assert g["valor"] == 210 and g["pct"] == pytest.approx(84.0) and g["banda"] == "Amarillo"
    assert g["fecha"] == pd.Timestamp("2022-03-10")
    assert R.indicador_limite_et0f(dv, 250, 0.9, 1.0)["banda"] == "Verde"      # cortes cambiados en la config.
    assert R.indicador_limite_et0f(dv, 250, 0.5, 0.8)["banda"] == "Rojo"
    assert R.indicador_limite_et0f(dv, 200)["pct"] == pytest.approx(105.0)     # límite oficial distinto
    assert R.indicador_limite_et0f(dv, 262.5)["banda"] == "Verde"             # 80 % exacto = M1 de la matriz
    assert R.indicador_limite_et0f(_dv([_med("2022-01-10", "Pozo 8/A", "Sulfato", 1)]), 250) is None


def test_alertas_por_mes_del_dato_y_estado():
    vacia = R.alertas_por_mes(pd.DataFrame(columns=["fecha_dato", "emitida", "tipo", "estado"]))
    assert vacia.empty and list(vacia.columns) == ["mes", "emitidas", "cerradas"]      # base sin alertas
    assert R.alertas_por_mes(None).empty
    assert list(R.estado_alertas(pd.DataFrame())["alertas"]) == [0, 0, 0, 0]
    # todas emitidas el mismo día (como al cargar un archivo): se agrupan por el mes del DATO
    a = pd.DataFrame({"fecha_dato": ["2023-01-05 10:00", "2023-01-20 10:00", "2023-03-02 10:00", "2023-03-02 11:00"],
                      "emitida": ["2026-12-02 00:20"] * 4,
                      "tipo": ["Revisión", "Posible superación normativa", "Revisión", "Calidad del dato"],
                      "estado": ["Cerrada", "Abierta", "Revisada", "Cerrada"]})
    m = R.alertas_por_mes(a).set_index("mes")
    assert list(m.index) == list(pd.date_range("2023-01-01", "2023-03-01", freq="MS"))
    assert m.loc[pd.Timestamp("2023-02-01"), "emitidas"] == 0                          # febrero sin alertas
    assert list(m.columns[:3]) == ["Posible superación normativa", "Revisión", "Calidad del dato"]
    assert m.loc[pd.Timestamp("2023-01-01"), "emitidas"] == 2 and m.loc[pd.Timestamp("2023-01-01"), "cerradas"] == 1
    assert m.loc[pd.Timestamp("2023-03-01"), "Revisión"] == 1 and m.loc[pd.Timestamp("2023-03-01"), "cerradas"] == 1
    e = R.estado_alertas(a).set_index("estado")["alertas"]
    assert list(e.index) == R.ESTADOS and e["Cerrada"] == 2 and e["Acción registrada"] == 0


def test_alertas_de_capacidad_se_agrupan_por_emision():
    a = pd.DataFrame({"fecha_dato": ["2023-01-05 10:00", "2023-03-02 10:00", None],
                      "emitida": ["2026-12-02 00:20", "2026-12-02 00:20", "2026-12-02 00:20"],
                      "tipo": ["Revisión", "Revisión", R.TIPO_CAPACIDAD],
                      "estado": ["Abierta", "Abierta", "Cerrada"]})
    m = R.alertas_por_mes(a).set_index("mes")
    # meses de los datos completos (ene–mar 2023) + el mes de emisión de la de capacidad, sin rellenar el intervalo
    assert list(m.index) == [pd.Timestamp("2023-01-01"), pd.Timestamp("2023-02-01"), pd.Timestamp("2023-03-01"),
                             pd.Timestamp("2026-12-01")]
    assert m.loc[pd.Timestamp("2026-12-01"), R.TIPO_CAPACIDAD] == 1
    assert m.loc[pd.Timestamp("2026-12-01"), "cerradas"] == 1 and m["emitidas"].sum() == 3
    # solo alertas de capacidad
    c = R.alertas_por_mes(a[a["tipo"] == R.TIPO_CAPACIDAD])
    assert list(c["mes"]) == [pd.Timestamp("2026-12-01")]


def test_puntos_recta_de_tendencia():
    xs, ys = R.puntos_recta(2.0, 1.0, 1.0, 10.0, n=10)
    assert xs[0] == 1 and xs[-1] == 10 and ys[0] == 3 and ys[-1] == 21
    xs, ys = R.puntos_recta(1.0, -5.0, 1.0, 100.0, log=True)       # y <= 0 no existe en escala log
    assert (ys > 0).all() and xs[-1] == pytest.approx(100)
    assert len(R.puntos_recta(float("nan"), 1.0, 1.0, 2.0)[0]) == 0
