import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from jztech_core import sessions
from jztech_core.logging_setup import configure_logging, install_generic_error_handler
from jztech_core.security_headers import SecurityHeadersMiddleware
from jztech_core.ui import montar_ui

# Antes de importar database: ese modulo ya puede loguear al cargarse (p. ej. TRUSTED_PROXIES).
configure_logging()

from database import (
    DB, ORIGINES_PERMITIDOS, VERSION, csrf_signer, limiter,
    init_db_schema, reconectar_db, close_db_pool, ErrorAuth,
)
from routers import auth, empleado, admin, archivos, anuncios, integraciones


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db_schema()
    # Sin base al arrancar: se sigue probando en segundo plano en vez de quedar en 503 para siempre.
    reintento = asyncio.create_task(reconectar_db()) if DB.pool is None else None
    yield
    if reintento: reintento.cancel()
    await close_db_pool()


app = FastAPI(lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
# Cualquier excepcion no manejada: traceback completo al log (JSON a stdout) y al cliente solo
# {"msg": "Error interno del servidor."} con 500. Nunca str(e).
install_generic_error_handler(app, "jzpass")


@app.exception_handler(ErrorAuth)
async def error_auth_handler(request: Request, exc: ErrorAuth):
    # Rechazos de las dependencias de auth (database.py) con el formato {"msg": ...} del frontend.
    return JSONResponse(status_code=exc.status_code, content={"msg": exc.msg})

app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINES_PERMITIDOS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    if request.method in ("POST", "PUT", "DELETE", "PATCH") and request.url.path not in ["/api/login", "/api/login/mfa", "/api/setup/admin"]:
        token = request.headers.get("X-CSRF-Token")
        try: csrf_dni = csrf_signer.loads(token, max_age=604800)
        except Exception: return JSONResponse(status_code=403, content={"msg": "CSRF Token inválido o expirado."})
        # El token CSRF esta firmado con el DNI del usuario: se valida que corresponda a la
        # sesion actual, para que un token de otro usuario no pueda reutilizarse.
        if request.cookies.get(sessions.SESSION_COOKIE_NAME) and DB.pool is not None:
            ses_dni = await sessions.verify_session(DB.pool, request.cookies[sessions.SESSION_COOKIE_NAME])
            if ses_dni is not None and str(csrf_dni) != str(ses_dni):
                return JSONResponse(status_code=403, content={"msg": "CSRF no corresponde a la sesión."})
    response = await call_next(request)
    # HSTS se sigue mandando siempre desde aca (no desde jztech_core, que solo la manda si la app
    # ve https): detras del proxy del servidor uvicorn corre sin --proxy-headers y ve
    # http. Por http plano los navegadores la ignoran, asi que mandarla siempre no tiene efecto
    # negativo.
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# Cabeceras de seguridad (jztech_core). Se agrega despues del middleware de CSRF para quedar
# por fuera y cubrir tambien sus 403. 'unsafe-inline' es temporal: index.html y dashboard.html
# tienen <script>, <style> y handlers on*= inline; se quita al separar JS/CSS (seccion 3.7).
# geolocation=(self): el fichaje en index.html usa navigator.geolocation.
app.add_middleware(
    SecurityHeadersMiddleware,
    csp=(
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    ),
    hsts=False,
    permissions_policy="geolocation=(self), microphone=(), camera=()",
)


# === REGISTRO DE ROUTERS MODULARES ===
app.include_router(auth.router)
app.include_router(empleado.router)
app.include_router(admin.router)
app.include_router(archivos.router)
# Sistema visual comun de la suite (jztech-core 0.2.0): /jz/suite.css, enlazado por dashboard.html.
montar_ui(app)
app.include_router(anuncios.router)
app.include_router(integraciones.claves)   # /api/claves (administrador, con sesion)
app.include_router(integraciones.v1)       # /api/v1 (solo lectura, con clave de API)


@app.get("/", response_class=HTMLResponse)
async def home():
    with open("index.html", "r", encoding="utf-8") as f: return f.read()


@app.get("/panel", response_class=HTMLResponse)
async def panel():
    with open("dashboard.html", "r", encoding="utf-8") as f: return f.read()


# Paginas legales (2.15.0): texto estatico, sin datos. Las enlazan el pie de la app y el del panel.
@app.get("/privacy.html")
async def privacidad():
    return FileResponse("privacy.html", media_type="text/html")


@app.get("/terms.html")
async def terminos():
    return FileResponse("terms.html", media_type="text/html")


# PWA (2.10.0): la app del personal se instala en el celular. El manifest y el icono son estaticos; el service
# worker lleva la version para renovar su cache en cada release (no-cache: el navegador lo relee en cada visita).
@app.get("/manifest.webmanifest")
async def manifest():
    return FileResponse("manifest.webmanifest", media_type="application/manifest+json")


@app.get("/icono.svg")
async def icono():
    return FileResponse("icono.svg", media_type="image/svg+xml")


# PNG del icono (Android toma 192/512 del manifest; iPhone solo acepta PNG como apple-touch-icon, 180).
@app.get("/icono-{tam}.png")
async def icono_png(tam: int):
    if tam not in (180, 192, 512):
        return JSONResponse(status_code=404, content={"detail": "No existe."})
    return FileResponse(f"icono-{tam}.png", media_type="image/png")


@app.get("/sw.js")
async def service_worker():
    with open("sw.js", "r", encoding="utf-8") as f: js = f.read().replace("__VERSION__", VERSION)
    return Response(js, media_type="application/javascript", headers={"Cache-Control": "no-cache"})
