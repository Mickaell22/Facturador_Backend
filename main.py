from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from database import get_db
from routers import clientes, export, historial, items, pagos, pedidos, publico, stats
from routers.auth import get_current_user, router as auth_router
from routers.publico import og_preview
from utils.config import FRONTEND_URL

app = FastAPI(title="Facturador", version="1.0.0", redirect_slashes=False)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_MENSAJES_422 = {
    "greater_than": "debe ser mayor que {gt}",
    "greater_than_equal": "no puede ser negativo",
    "less_than_equal": "no puede ser mayor que {le}",
    "string_too_short": "no puede estar vacío",
    "string_too_long": "es demasiado largo (máximo {max_length} caracteres)",
    "decimal_max_places": "admite como máximo 2 decimales",
    "decimal_max_digits": "es demasiado grande",
    "missing": "es obligatorio",
}


@app.exception_handler(RequestValidationError)
async def validacion_legible(_: Request, exc: RequestValidationError):
    # detail como texto: el frontend lo muestra tal cual en el toast
    partes = []
    for e in exc.errors():
        campo = str(e["loc"][-1]) if e.get("loc") else "dato"
        plantilla = _MENSAJES_422.get(e["type"])
        msg = plantilla.format(**(e.get("ctx") or {})) if plantilla else e["msg"]
        partes.append(f"{campo.replace('_', ' ')}: {msg}")
    return JSONResponse(status_code=422, content={"detail": "; ".join(partes)})


@app.exception_handler(Exception)
async def error_interno(_: Request, __: Exception):
    # Este handler corre por fuera de CORSMiddleware: sin la cabecera a mano, el
    # navegador bloquea el 500 y el frontend lo muestra como "Sin conexion".
    # Va sin `detail` para que el frontend use el mensaje propio de cada accion.
    # La excepcion se sigue propagando, asi que el traceback queda en los logs.
    return JSONResponse(
        status_code=500,
        content={"error": "interno"},
        headers={"Access-Control-Allow-Origin": FRONTEND_URL, "Access-Control-Allow-Credentials": "true", "Vary": "Origin"},
    )


# Sin proteccion: login/callback y facturas publicas
app.include_router(auth_router)
app.include_router(publico.router)

# Todos los demas requieren JWT valido
_auth = [Depends(get_current_user)]
app.include_router(clientes.router, dependencies=_auth)
app.include_router(pedidos.router, dependencies=_auth)
app.include_router(items.router, dependencies=_auth)
app.include_router(pagos.router, dependencies=_auth)
app.include_router(stats.router, dependencies=_auth)
app.include_router(export.router, dependencies=_auth)
app.include_router(historial.router, dependencies=_auth)


@app.get("/")
def root():
    return {"status": "ok", "message": "Facturador API"}


@app.get("/p/{token}", response_class=HTMLResponse)
def og_preview_root(token: str, db: Session = Depends(get_db)):
    return og_preview(token, db)
