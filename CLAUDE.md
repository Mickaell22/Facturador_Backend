# Backend — FastAPI

## Stack
- Python 3.11+
- FastAPI + Uvicorn
- SQLAlchemy 2.0 (ORM)
- PostgreSQL (Railway)
- Cloudinary (imagenes)
- Alembic (migraciones de BD)
- python-jose (JWT)
- httpx (Google OAuth)

## Estructura
```
backend/
├── main.py              # app FastAPI, CORS, registro de routers
├── database.py          # engine, SessionLocal, Base, get_db
├── models.py            # modelos ORM (tablas)
├── schemas.py           # esquemas Pydantic (request/response)
├── Procfile             # comando de inicio para Railway
├── requirements.txt
├── alembic.ini          # configuracion de migraciones
├── alembic/
│   ├── env.py           # usa DATABASE_URL del .env, importa Base y models
│   └── versions/        # archivos de migracion generados
├── .env                 # credenciales locales (no se sube)
├── .env.example         # plantilla sin valores reales
├── routers/
│   ├── auth.py          # Google OAuth + JWT + get_current_user dependency
│   ├── clientes.py      # CRUD clientes + aliases (delete protegido si tiene pedidos)
│   ├── pedidos.py       # CRUD pedidos + agregar/quitar clientes
│   ├── items.py         # CRUD items + subida de imagen
│   ├── pagos.py         # CRUD pagos + subida de comprobante
│   ├── stats.py         # estadisticas dashboard + historial por cliente
│   └── publico.py       # factura publica por token (sin auth)
└── utils/
    └── cloudinary_helper.py  # upload_image(), delete_image()
```

## Endpoints disponibles

### Auth (sin JWT requerido)
- GET `/auth/google/login` — redirige a Google OAuth
- GET `/auth/google/callback` — recibe code, valida email, emite JWT, redirige al frontend

### Clientes (requieren JWT)
- GET/POST `/clientes`
- GET/PUT/DELETE `/clientes/{id}` — DELETE bloqueado si tiene pedidos
- POST `/clientes/{id}/aliases`
- DELETE `/clientes/{id}/aliases/{alias_id}`

### Pedidos (requieren JWT)
- GET/POST `/pedidos`
- GET/PUT/DELETE `/pedidos/{id}`
- POST/DELETE `/pedidos/{id}/clientes/{cliente_id}`

### Items (requieren JWT)
- GET/POST `/pedido-clientes/{pc_id}/items`
- POST `/pedido-clientes/{pc_id}/items/mover` — mueve artículos sueltos al `destino_pc_id` (mismo pedido u otro)
- POST `/pedido-clientes/{pc_id}/items/lote` — "Cargar carrito": crea varios items en un solo insert (body `{items: [ItemCreate]}`, 1-200); devuelve los items en el mismo orden
- PUT/DELETE `/pedido-clientes/{pc_id}/items/{item_id}`
- POST `/pedido-clientes/{pc_id}/items/{item_id}/imagen`

### Pagos (requieren JWT)
- GET/POST `/pedido-clientes/{pc_id}/pagos`
- DELETE `/pedido-clientes/{pc_id}/pagos/{pago_id}`
- POST `/pedido-clientes/{pc_id}/pagos/{pago_id}/comprobante`

### Stats (requieren JWT)
- GET `/stats/dashboard` — metricas generales
- GET `/stats/clientes/{id}` — historial completo de un cliente: `historial` (un resumen por pedido) + `transacciones` (todos los pagos de todos los pedidos en orden cronologico, cada uno con `acumulado_pagado` corrido)

### Export (requieren JWT)
- GET `/pedidos/{id}/export` — descarga Excel del pedido (hoja Total + una hoja por cliente)

### Publico (sin JWT)
- GET `/public/factura/{token}` — datos de factura por token_publico

## Variables de entorno requeridas
```
DATABASE_URL
CLOUDINARY_CLOUD_NAME
CLOUDINARY_API_KEY
CLOUDINARY_API_SECRET
GOOGLE_CLIENT_ID
GOOGLE_CLIENT_SECRET
GOOGLE_REDIRECT_URI        # http://localhost:8000/auth/google/callback (dev)
JWT_SECRET                 # string largo y aleatorio
ALLOWED_EMAIL              # unico correo autorizado
FRONTEND_URL               # http://localhost:5173 (dev)
```
- Todas son OBLIGATORIAS: `utils/config.requerida()` hace fallar el arranque si falta alguna. No hay defaults a localhost en el codigo (CORS ya no cae en `"*"`)

## Optimizaciones de rendimiento aplicadas
- Connection pool configurado en `database.py`: `pool_size=5`, `max_overflow=10`, `pool_pre_ping=True`, `pool_recycle=1800`
- CORS restringido a `FRONTEND_URL` en lugar de `"*"`
- Uvicorn corre con `--workers 2` para manejar requests concurrentes
- `alembic upgrade head` removido del Procfile — debe configurarse como **Deploy Command** en Railway dashboard (solo corre en nuevos deploys, no en cold starts)

## Deploy en Railway (serverless)
- **Deploy Command** (Railway dashboard): `alembic upgrade head`
- **Start Command** (Procfile): `uvicorn main:app --host 0.0.0.0 --port $PORT --workers 2`
- Recursos: ~512MB RAM, 0.5 vCPU compartida (plan Hobby)
- Para Always On: cambiar a plan Pro (~$5/mes por servicio)

## Correr localmente
```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --port 8000
```
Documentacion en: http://localhost:8000/docs

## Migraciones con Alembic
```bash
# Ver estado actual
alembic current

# Generar migracion automatica al cambiar models.py
alembic revision --autogenerate -m "descripcion"

# Aplicar migraciones pendientes
alembic upgrade head
```

En Railway las migraciones las corre el Deploy Command (`alembic upgrade head`), no el Procfile. `alembic/env.py` reintenta la conexion unos 30 s: la base serverless puede estar dormida y rechazar la primera. El `create_all` fue eliminado de main.py — Alembic es la unica fuente de verdad del schema.

## Soft delete
- Las tablas clientes, pedidos, pedido_clientes, items y pagos tienen columna `deleted_at TIMESTAMP`
- Los endpoints DELETE hacen `deleted_at = now()` en lugar de borrar fisicamente
- Eliminar pedido o quitar cliente del pedido hace cascade suave sobre sus items y pagos
- Todos los listados filtran `WHERE deleted_at IS NULL`
- Los calculos de totales filtran en Python: `[i for i in pc.items if i.deleted_at is None]`
- El unique constraint de `pedido_clientes(pedido_id, cliente_id)` es un indice parcial `WHERE deleted_at IS NULL` (no un UNIQUE constraint simple) — permite quitar y volver a agregar un cliente al mismo pedido

## Export Excel
- Router: `routers/export.py`, prefijo `/pedidos`
- Usa `openpyxl` (ya en requirements.txt)
- Genera un `.xlsx` con hoja "Total" (resumen de todos los clientes) + una hoja por cliente (items, resumen, pagos, saldo)
- Usa `pc.comision_por_item` historica, igual que el resto de calculos
- Se sirve como `StreamingResponse` con `Content-Disposition: attachment`

## Items activos / inactivos
- Cada item tiene `items.activo` (bool, default TRUE). Un item se factura solo si esta activo
- Los items inactivos quedan guardados en el pedido pero NO cuentan para subtotal/comision/total ni aparecen en la factura del cliente. Sirve para quitar de un pedido lo que el cliente ya no quiere sin borrarlo (es reversible, distinto del soft-delete `deleted_at`)
- `utils/facturacion.py` expone `items_a_facturar(items)` que filtra `[i for i in items if i.activo]`. TODOS los calculos lo usan: `calcular_totales()` (pedidos.py), `_calcular()` (export.py), `factura_publica()`/`historial_*` (publico.py), `dashboard_stats()`/`historial_cliente()` (stats.py)
- Nota de naming: `items_activos` en esas funciones = items NO soft-deleted (deleted_at IS NULL); `items_facturables` = los que ademas estan `activo=True`. No confundir
- Antes existio un flag `FACTURAR_SOLO_LLEGADOS` / campo `llegado`: se reemplazo por `activo` (migracion `6d4f1a2b8e9c`)

## Mover artículos entre clientes/pedidos
- Endpoint `POST /pedido-clientes/{pc_id}/items/mover` en `routers/items.py` (`mover_items`)
- Body `MoverItemsRequest`: `item_ids: List[int]` + `destino_pc_id: int`
- `mover_cliente_a_pedido` (pedidos.py) mueve al cliente ENTERO: crea un PedidoCliente nuevo en el destino y le **reasigna** items y pagos (via relacion, no FK suelta). Antes los copiaba: los pagos perdian su fecha original (server_default now) y las copias borradas inflaban "Cobrado". Este endpoint tambien **reasigna** los items: cambia `Item.pedido_cliente_id` al destino. No crea filas nuevas, no toca pagos y conserva precio/imagen/activo. Por eso el `destino_pc_id` debe existir y estar activo (no se autocrea)
- Los items movidos se renumeran al final del cliente destino (`max(numero)+1`) para no colisionar con su `Item.numero` existente
- Valida que TODOS los `item_ids` pertenezcan al `pc_id` origen y no esten soft-deleted; si falta alguno, 400

## Numeracion de items (sin huecos)
- `Item.numero` se mantiene seguido 1..n por pedido-cliente: `_renumerar()` en `routers/items.py` corre al borrar un item y en el origen al moverlos (incluye inactivos, orden `numero, id`). Antes quedaban huecos (#01, #03...) en factura/Excel
- La migracion `7e5a2c3d4f6b` corrigio los datos viejos (no tiene downgrade: los numeros con huecos no se guardan)
- `get_db` usa `autoflush=False`: por eso `_renumerar` hace `db.flush()` antes de consultar
- Crear (uno o en lote) ignora el `numero` del body y numera al final del cliente: con dos pestañas abiertas el numero del front se repetia
- `Pedido.pedido_clientes` / `Cliente.pedido_clientes` ordenan por id y `PedidoCliente.pagos` por (fecha, id), por la misma razon.
- `PedidoCliente.items` tiene `order_by` (numero, id) en models.py. Sin el, Postgres devuelve el orden fisico de las filas, que cambia tras un UPDATE (renumerar) y desordenaba factura/Excel. No hace falta ordenar a mano en los routers
- Self-check: `python -m tests.test_items_lote` (SQLite en memoria, salta auth; necesita las dependencias instaladas)

## Historial de cambios (bitacora)
- Tabla `cambios` (usuario, descripcion, pedido_id, cliente_id, fecha). Solo se agregan filas. Se lee con GET `/historial?pedido_id=&antes_de=&limite=` (JWT, pagina por id)
- TODO endpoint nuevo que modifique datos debe recibir `registrar=Depends(bitacora)` (`utils/bitacora.py`) y llamarlo ANTES de `db.commit()`: va en la misma transaccion, si el cambio falla no queda registrado. No es automatico
- La descripcion guarda los nombres como texto a proposito (como se llamaban en ese momento)
- Editar sin cambiar nada no registra (`diferencias()` compara; llamarlo antes de aplicar los cambios). La primera foto/comprobante tampoco: es parte de crear el articulo/pago
- Mover entre pedidos deja una fila en cada pedido
- Empieza vacio desde la migracion `8f6b3d4e5a7c`: lo anterior no se puede reconstruir
- Self-check: `python -m tests.test_historial`

## Registrar pagos
- `clave` (UNIQUE, la genera el front por intento): si el pago se guardo pero se perdio la respuesta, el reintento devuelve el mismo pago en vez de duplicarlo. Con otro monto responde 400
- Con `permitir_exceso: false` responde 409 si el pago supera el saldo; el front pregunta y reenvia con `true`. Pagar de mas esta permitido (anticipos), pero nunca sin avisar
- `_get_pc(..., bloquear=True)` toma la fila (`FOR UPDATE`) para que dos envios simultaneos no lean el mismo saldo ni el mismo numero de articulo
- Self-check: `python -m tests.test_simulacion` (pagos, numeros de pedido, clientes repetidos)

## Numero de pedido
- En blanco se asigna el mayor + 1; repetido da 400 (crear y editar). Se compara `coalesce(numero, id)` porque los pedidos sin numero muestran su id. El de un pedido eliminado queda libre

## Cobros y morosidad
- Regla del negocio: 50% antes de mandar el pedido y 100% cuando llega (se paga completo antes de entregar). El atraso cuenta desde el dia siguiente a `pedidos.fecha_llegada`
- Toda la logica y los umbrales viven en `utils/morosidad.py`. GET `/stats/cobros` = a quien cobrar; `/stats/clientes/{id}` trae `riesgo` (`nivel` + `motivo`)
- Son reglas, no un modelo entrenado: hay muy pocos pedidos por cliente. Con menos de 3 pedidos llegados responde `sin_historial` en vez de opinar
- Pedidos sin `fecha_llegada` no cuentan (ni a favor ni en contra): los anteriores a dic-2026 no la tienen salvo que se marque a mano
- El dia de pago es `pagos.fecha` convertido a hora de Ecuador. Al registrar se puede mandar `fecha` (dia real, no futuro): se guarda a mediodia de Ecuador, asi que la hora no significa nada y en pantalla solo se muestra el dia. Los pagos anteriores a dic-2026 tienen la fecha en que se anotaron
- `riesgo` es interno: NUNCA exponerlo en `publico.py`
- Self-check: `python -m tests.test_morosidad`

## Validacion y errores
- Limites en `schemas.py` alineados con las columnas: `Nombre` (1-100, strip), `Articulo` (<=200), `Monto` (>0), `Importe` (>=0, precio/comision). Un texto mas largo que la columna antes daba 500
- `main.py` convierte los 422 de Pydantic en `{"detail": "campo: mensaje"}` (texto en español): el frontend muestra `detail` tal cual si es string
- Los 500 no previstos salen de `error_interno` (`main.py`) con las cabeceras CORS puestas a mano: ese handler corre por fuera de `CORSMiddleware`, y sin ellas el frontend mostraba "Sin conexión" ante cualquier fallo del servidor. No lleva `detail` a proposito, para que el front use el mensaje de cada accion. Self-check: `python -m tests.test_error_500`
- Subidas (`utils/cloudinary_helper.leer_imagen`): solo `image/*` (415) y maximo 10 MB (413)
- `clientes.nombre` es UNIQUE global aunque haya soft delete: crear un cliente con el nombre de uno eliminado lo **reactiva**; renombrar a un nombre ocupado da 400. `_buscar_por_nombre` ignora mayusculas y espacios de mas ("nicol" = "Nicol"); los acentos si distinguen
- `ClienteOut.total_pedidos` se rellena solo en el listado (atributo transitorio); en los demas endpoints vale 0

## Estadisticas
- `dashboard_stats` cuenta solo registros vigentes (pedidos, clientes y pagos de pedido_clientes vigentes). Antes sumaba todos los pagos, incluidos los eliminados

## Enlaces publicos
- `/public/factura/{token}`, `/p/{token}` y `/public/cliente/{token}` responden 404 si el pedido-cliente, el pedido o el cliente estan eliminados

## Auth
- OAuth con `state` (cookie httponly `oauth_state`, path `/auth`, 10 min) contra login-CSRF; solo correos con `email_verified`
- El JWT vuelve al frontend en el fragmento: `/login#token=...` (no queda en logs ni en Referer). El frontend acepta tambien `?token=` por compatibilidad

## Comision historica
- `pedido_clientes.comision_por_item` guarda la comision vigente al momento de agregar el cliente al pedido
- Todos los calculos DEBEN usar `pc.comision_por_item` (con fallback a `pc.cliente.comision_por_item` si es NULL)
- NUNCA usar `pc.cliente.comision_por_item` directamente en calculos — eso da valores incorrectos si cambia la comision
- Afecta: `calcular_totales()` en pedidos.py, `_calcular_saldo()` en stats.py, `historial_cliente()` en stats.py, `factura_publica()` en publico.py

## Convenciones
- Calculos financieros siempre con Decimal, nunca float
- Queries con colecciones usan selectinload (evita producto cartesiano de joinedload)
- Imagenes de productos → Cloudinary folder: facturador/productos
- Comprobantes de pago → Cloudinary folder: facturador/comprobantes
- Los errores usan HTTPException con codigos estandar
- calcular_totales() en pedidos.py, _calcular_saldo() en stats.py, historial_cliente() en stats.py y factura_publica() en publico.py deben mantenerse consistentes entre si
- El router publico.py NO usa la dependency get_current_user
