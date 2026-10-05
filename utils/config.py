import os

from dotenv import load_dotenv

load_dotenv()


def requerida(nombre: str) -> str:
    """Lee una variable de entorno obligatoria; sin ella la app no arranca."""
    valor = os.getenv(nombre)
    if not valor:
        raise RuntimeError(f"Falta la variable de entorno {nombre} (ver .env.example)")
    return valor


FRONTEND_URL = requerida("FRONTEND_URL").rstrip("/")
