# Un 500 no previsto debe llegar con CORS y sin `detail`. Corre con: python -m tests.test_error_500
from fastapi.testclient import TestClient

from tests.test_items_lote import c  # prepara entorno y BD en memoria
from main import app
from utils.config import FRONTEND_URL


@app.get("/_falla")
def _falla():
    raise RuntimeError("fallo a proposito")


r = TestClient(app, raise_server_exceptions=False).get("/_falla", headers={"Origin": FRONTEND_URL})
assert r.status_code == 500
assert r.headers["access-control-allow-origin"] == FRONTEND_URL
assert "detail" not in r.json() and "proposito" not in r.text

# Los errores previstos siguen igual
r = c.get("/pedidos/99999", headers={"Origin": FRONTEND_URL})
assert r.status_code == 404 and isinstance(r.json()["detail"], str)
assert r.headers["access-control-allow-origin"] == FRONTEND_URL
print("OK")
