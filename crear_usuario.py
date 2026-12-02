"""
Crea una cuenta para la plataforma e imprime el bloque TOML listo para pegar en
.streamlit/secrets.toml (local) o en "Secrets" de Streamlit Cloud.

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara
Profesora: Carolina Parodi · Año: 2026

Ejecutar desde la carpeta del proyecto:
    py crear_usuario.py          (o  .venv\\Scripts\\python.exe crear_usuario.py)

La contraseña no se muestra al escribirla, se pide dos veces y no se guarda en ningún archivo:
solo se imprime su versión cifrada (PBKDF2-HMAC-SHA256 con sal aleatoria).
"""
from __future__ import annotations

import getpass
import sys

import acceso as AC


def pedir(texto: str, validar) -> str:
    while True:
        valor = input(texto).strip()
        error = validar(valor)
        if not error:
            return valor
        print("  ✗ " + error)


def main() -> int:
    print("Crear una cuenta para la plataforma de monitoreo El Torito\n")
    usuario = AC.normalizar_usuario(pedir(
        "Usuario (minúsculas, números, punto, guion; p. ej. operador1): ",
        lambda v: "" if AC.PATRON_USUARIO.match(AC.normalizar_usuario(v))
        else "Use de 2 a 32 letras minúsculas, números, punto, guion o guion bajo."))
    nombre = pedir("Nombre y apellido: ", lambda v: "" if v else "El nombre es obligatorio.")
    print("Rol:")
    for i, r in enumerate(AC.ROLES, 1):
        print(f"  {i}. {r}")
    rol = AC.ROLES[int(pedir("Elija 1, 2 o 3: ", lambda v: "" if v in ("1", "2", "3") else "Escriba 1, 2 o 3.")) - 1]
    while True:
        clave = getpass.getpass(f"Contraseña (mínimo {AC.LARGO_MIN_CLAVE} caracteres): ")
        repetida = getpass.getpass("Repita la contraseña: ")
        errores = AC.validar_clave_nueva(clave, repetida)
        if not errores:
            break
        for e in errores:
            print("  ✗ " + e)
    print("\nCopie este bloque en .streamlit/secrets.toml (local) o en Settings → Secrets (Streamlit Cloud):\n")
    print(AC.bloque_toml(usuario, nombre, rol, AC.cifrar(clave)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado: no se creó ninguna cuenta.")
        sys.exit(1)
