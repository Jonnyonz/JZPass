import os
import asyncio
import logging
import secrets
import hashlib
import ipaddress
import asyncpg
from contextlib import asynccontextmanager
from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from itsdangerous import URLSafeTimedSerializer
from jztech_core import sessions
from jztech_core.passwords import hash_password, needs_rehash, verify_legacy_password, verify_password

logger = logging.getLogger("jzpass")

# Version instalada (una sola fuente). Se sube al publicar cada version en GitHub Releases (tag v<VERSION>).
VERSION = "2.22.0"
from slowapi import Limiter


def _requerir_env(nombre: str) -> str:
    valor = os.environ.get(nombre)
    if not valor:
        raise RuntimeError(
            f"Falta la variable de entorno obligatoria '{nombre}'. "
            f"Configurala en tu archivo .env antes de levantar el servicio (ver .env.example)."
        )
    return valor


SECRET_KEY = _requerir_env("JWT_SECRET")
if len(SECRET_KEY) < 32:
    raise RuntimeError("JWT_SECRET debe tener al menos 32 caracteres. Generá uno con: openssl rand -hex 32")

ORIGINES_PERMITIDOS = os.environ.get("ALLOWED_ORIGINS", "http://localhost:8000").split(",")
SETUP_TOKEN = os.environ.get("SETUP_TOKEN", "")
# Hash de relleno para usuarios inexistentes en el login: se verifica igual para que el tiempo
# de respuesta no revele si el DNI existe. Argon2id, como las claves reales.
DUMMY_HASH = hash_password(secrets.token_hex(16))
DATABASE_URL = _requerir_env("DATABASE_URL")

# X-Forwarded-For solo se cree si la conexion viene de un proxy de confianza. Antes se tomaba
# el primer valor de XFF sin validar (falsificable), lo que permitia evadir el rate limit.
def _parse_networks(raw):
    nets = []
    for part in raw.split(","):
        part = part.strip()
        if not part: continue
        try: nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError: logger.warning("TRUSTED_PROXIES: valor invalido ignorado: %s", part)
    return nets

TRUSTED_PROXIES = _parse_networks(os.environ.get("TRUSTED_PROXIES", "127.0.0.1/32,::1/128,172.16.0.0/12"))

def _is_trusted_proxy(ip):
    try: addr = ipaddress.ip_address(ip)
    except ValueError: return False
    return any(addr in net for net in TRUSTED_PROXIES)

def get_real_ip(request: Request):
    peer = request.client.host if request.client else "127.0.0.1"
    if not _is_trusted_proxy(peer):
        return peer
    forwarded = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
    for hop in reversed(forwarded):
        if not _is_trusted_proxy(hop):
            return hop
    return forwarded[0] if forwarded else peer

limiter = Limiter(key_func=get_real_ip)

# Se asigna en el lifespan de main.py (necesita SECRET_KEY, que ya esta disponible aca).
csrf_signer = URLSafeTimedSerializer(SECRET_KEY)


def check_magic_bytes(raw_bytes: bytes):
    if raw_bytes.startswith(b'%PDF'): return 'pdf'
    if raw_bytes.startswith(b'\xff\xd8'): return 'jpg'
    if raw_bytes.startswith(b'\x89PNG\r\n\x1a\n'): return 'png'
    return None


def sucursal_abre(sucs_abren, sucursal) -> bool:
    """Si una sucursal abre en un feriado. sucs_abren: 'TODAS', 'NINGUNA' (o vacio) o nombres separados por coma."""
    if not sucs_abren or sucs_abren == 'NINGUNA': return False
    if sucs_abren == 'TODAS': return True
    return sucursal in [s.strip() for s in str(sucs_abren).split(',')]


def solicitud_terminada(sol, ahora=None) -> bool:
    """True cuando ya paso el periodo pedido: la fecha hasta (por dias) o la fecha mas la hora de regreso (por horas)."""
    from datetime import datetime
    ahora = ahora or datetime.now()
    if sol.get('hora_fin'):
        return f"{sol['fecha_ausencia']} {sol['hora_fin']}" < ahora.strftime("%Y-%m-%d %H:%M")
    return (sol.get('fecha_fin') or sol['fecha_ausencia']) < ahora.strftime("%Y-%m-%d")


def minutos_tarde(hora_real: str, hora_esperada: str) -> int:
    """Minutos de demora entre la hora de entrada esperada y la real ('HH:MM'). Se cuentan desde la hora esperada,
    no desde el fin de la tolerancia: la tolerancia decide SI es tardanza, no cuanto. 0 si llego antes."""
    h, m = (int(p) for p in hora_real[:5].split(':'))
    he, me = (int(p) for p in hora_esperada[:5].split(':'))
    return max(0, h * 60 + m - he * 60 - me)


def minutos_extra(entrada: str, salida: str, h_ent: str, h_sal: str, minimo: int, todo: bool = False) -> int:
    """Minutos extra de una jornada ('HH:MM'): lo trabajado antes de la hora de entrada y despues de la de salida.
    Cada tramo vale solo si llega al minimo, y entonces vale entero (desde la hora, no desde el minimo).
    todo=True (dia no laborable o feriado): la jornada entera es extra."""
    m = lambda s: int(s[:2]) * 60 + int(s[3:5])
    tramos = [m(salida) - m(entrada)] if todo else [m(h_ent) - m(entrada), m(salida) - m(h_sal)]
    return sum(t for t in tramos if t >= max(1, minimo))


# Conformidad de vacaciones (2.19.0, opcional): texto inicial, editable en Ajustes del Sistema.
CONFORMIDAD_TEXTO = ("Mediante el presente documento se estipula la conformidad del empleado [datos] que las fechas "
                     "correspondidas entre los días [día inicio] y [día fin] se hará el goce de "
                     "[total de días de vacaciones] días de vacaciones.\nAl firmar este documento dejo en claro que no "
                     "se podrá modificar en ningún sentido ni las fechas, ni los días de vacaciones")


def texto_conformidad(plantilla, nombre, dni, inicio, fin) -> str:
    """El parrafo de conformidad con los datos de una solicitud de vacaciones. inicio y fin: 'AAAA-MM-DD'."""
    from datetime import datetime
    d1, d2 = datetime.strptime(inicio, "%Y-%m-%d"), datetime.strptime(fin or inicio, "%Y-%m-%d")
    texto = plantilla or CONFORMIDAD_TEXTO
    for marca, valor in (("[datos]", f"{nombre}, DNI {dni}"), ("[día inicio]", d1.strftime("%d/%m/%Y")),
                         ("[día fin]", d2.strftime("%d/%m/%Y")), ("[total de días de vacaciones]", str((d2 - d1).days + 1))):
        texto = texto.replace(marca, valor)
    return texto


# === CONEXION A LA BASE ===
class DB:
    pool = None


async def reconectar_db(espera: float = 10):
    """Sigue intentando hasta que haya pool. main.py la lanza en segundo plano cuando el arranque
    termino sin base: tras un apagado brusco Postgres puede tardar minutos en recuperarse (2026-11-25:
    mas de 100 s) y antes la app quedaba en 503 hasta que alguien la reiniciaba a mano."""
    while DB.pool is None:
        await asyncio.sleep(espera)
        try:
            await init_db_schema(intentos=1)
        except Exception as e:
            logger.warning("Reintento de inicializacion de la base fallido: %r", e)
    logger.info("Conexion a PostgreSQL recuperada.")


async def init_db_schema(intentos: int = 15):
    """Crea las tablas (idempotente) y el pool de conexiones. Reintenta la conexion
    inicial; si Postgres sigue sin responder despues de los reintentos, sigue con
    DB.pool=None en vez de crashear el arranque completo (get_db() devuelve 503
    mientras tanto y reconectar_db() sigue probando). Esto tambien permite correr el
    smoke test de arquitectura (test_architecture.py) sin una Postgres real."""
    os.makedirs("uploads", exist_ok=True)

    conn = None
    for _ in range(intentos):
        try:
            conn = await asyncpg.connect(DATABASE_URL)
            break
        except Exception as e:
            logger.warning("Intento de conexion a PostgreSQL fallido: %r", e)
            await asyncio.sleep(2)

    if conn is None:
        if intentos > 1:
            logger.error("No se pudo conectar a PostgreSQL: la API respondera 503 y se sigue reintentando.")
        return

    async with conn.transaction():
        await conn.execute('''CREATE TABLE IF NOT EXISTS configuracion (id INTEGER PRIMARY KEY, empresa_nombre TEXT, color_primario TEXT, distancia_gps REAL, tolerancia_tarde INTEGER, anti_rebote_min INTEGER, vac_anticipo_dias INTEGER, intentos_login INTEGER)''')
        await conn.execute("INSERT INTO configuracion (id, empresa_nombre, color_primario, distancia_gps, tolerancia_tarde, anti_rebote_min, vac_anticipo_dias, intentos_login) VALUES (1, 'JZ PASS', '#007bff', 50.0, 10, 5, 14, 5) ON CONFLICT (id) DO NOTHING")

        nuevas_columnas = {
            "jornada_minima_hs": "REAL DEFAULT 3.0",
            "franco_manana_ingreso": "TEXT DEFAULT '15:00'",
            "franco_tarde_salida": "TEXT DEFAULT '12:00'",
            "vacaciones_base": "INTEGER DEFAULT 14",
            "gps_estricto": "INTEGER DEFAULT 1",
            "encargados_aprueban": "INTEGER DEFAULT 0",
            "pw_prefijo": "TEXT DEFAULT 'Jz'",
            "pw_sufijo": "TEXT DEFAULT '*'",
            # 2.19.0: conformidad de vacaciones firmada por el empleado. Apagada por defecto.
            "conformidad_vac": "INTEGER DEFAULT 0",
            "conformidad_vac_texto": "TEXT",
            # 2.20.0: horas extra con aprobacion. Apagadas por defecto; minimo en minutos para que un tramo cuente.
            "horas_extra": "INTEGER DEFAULT 0",
            "extra_minimo_min": "INTEGER DEFAULT 30"
        }
        for col, tipo in nuevas_columnas.items():
            await conn.execute(f"ALTER TABLE configuracion ADD COLUMN IF NOT EXISTS {col} {tipo}")
        await conn.execute("UPDATE configuracion SET conformidad_vac_texto=$1 WHERE id=1 AND conformidad_vac_texto IS NULL", CONFORMIDAD_TEXTO)

        await conn.execute('''CREATE TABLE IF NOT EXISTS tipos_solicitud (nombre TEXT PRIMARY KEY, tipo TEXT, requiere_foto INTEGER, descuenta_dias INTEGER, horas_por_dia REAL)''')
        await conn.execute("INSERT INTO tipos_solicitud VALUES ('TRAMITE', 'HORAS', 0, 0, 0) ON CONFLICT (nombre) DO NOTHING")
        await conn.execute("INSERT INTO tipos_solicitud VALUES ('MEDICO', 'HORAS', 1, 0, 0) ON CONFLICT (nombre) DO NOTHING")
        await conn.execute("INSERT INTO tipos_solicitud VALUES ('VACACIONES', 'DIAS', 0, 1, 0) ON CONFLICT (nombre) DO NOTHING")
        await conn.execute("INSERT INTO tipos_solicitud VALUES ('LICENCIA MEDICA', 'DIAS', 1, 0, 10) ON CONFLICT (nombre) DO NOTHING")

        await conn.execute('''CREATE TABLE IF NOT EXISTS sucursales (nombre TEXT PRIMARY KEY, lat REAL, lon REAL, hora_cierre TEXT DEFAULT '20:00', hora_apertura_feriado TEXT DEFAULT '10:00', hora_cierre_feriado TEXT DEFAULT '14:00')''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS usuarios (dni TEXT PRIMARY KEY, nombre TEXT, rol INTEGER, sucursal TEXT, password TEXT, req_cambio INTEGER DEFAULT 1, intentos INTEGER DEFAULT 0, bloqueado_hasta TEXT, activo INTEGER DEFAULT 1, hora_entrada TEXT DEFAULT '09:00', hora_salida TEXT DEFAULT '18:00', dias_vacaciones INTEGER DEFAULT 14, calle TEXT DEFAULT '', altura TEXT DEFAULT '', depto TEXT DEFAULT '', cp TEXT DEFAULT '', mail TEXT DEFAULT '', telefono TEXT DEFAULT '', mapa TEXT DEFAULT '')''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS fichajes (id SERIAL PRIMARY KEY, dni TEXT, sucursal TEXT, fecha_hora TEXT, lat REAL, lon REAL, distancia REAL, tarde INTEGER DEFAULT 0, salida_manual TEXT, motivo_salida TEXT)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS mediofrancos (id SERIAL PRIMARY KEY, dni TEXT, fecha TEXT, asignado_por TEXT, turno TEXT DEFAULT 'MAÑANA')''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS feriados (fecha TEXT PRIMARY KEY, nombre TEXT, sucs_abren TEXT DEFAULT 'TODAS')''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS feriados_convocados (dni TEXT, fecha TEXT, PRIMARY KEY(dni, fecha))''')
        # Sesiones opacas (reemplazan al JWT + token_blacklist + sess_epoch de versiones anteriores).
        await conn.execute(sessions.CREATE_TABLE_SQL)
        await conn.execute("DELETE FROM jztech_sessions WHERE expires_at < now()")
        await conn.execute('''CREATE TABLE IF NOT EXISTS solicitudes (id SERIAL PRIMARY KEY, dni TEXT, fecha_ausencia TEXT, horas REAL, motivo TEXT, estado TEXT DEFAULT 'PENDIENTE', archivo TEXT, fecha_carga TEXT, hora_inicio TEXT DEFAULT '', hora_fin TEXT DEFAULT '', concepto TEXT DEFAULT 'TRAMITE', fecha_fin TEXT DEFAULT '')''')

        # Columnas agregadas en versiones posteriores. ADD COLUMN IF NOT EXISTS no falla si ya
        # existen; cualquier otro error se propaga y frena el arranque (no se silencia).
        await conn.execute("ALTER TABLE fichajes ADD COLUMN IF NOT EXISTS motivo_entrada TEXT DEFAULT ''")
        await conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS fecha_baja TEXT DEFAULT NULL")
        # 2.16.0: dias laborables por empleado (0=lunes ... 6=domingo). Por defecto lunes a sabado, como antes.
        await conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS dias_laborables TEXT DEFAULT '0,1,2,3,4,5'")
        # 2.18.0: MFA opcional por usuario (jztech_core.mfa). NULL = apagado, que es como arranca todo el mundo.
        await conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS mfa_secret TEXT DEFAULT NULL")
        await conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS mfa_last_step BIGINT DEFAULT NULL")
        await conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS mfa_recovery TEXT DEFAULT NULL")
        # 2.12.0: segundo documento (constancia al volver) por tipo de solicitud.
        await conn.execute("ALTER TABLE tipos_solicitud ADD COLUMN IF NOT EXISTS requiere_cierre INTEGER DEFAULT 0")
        await conn.execute("ALTER TABLE solicitudes ADD COLUMN IF NOT EXISTS archivo_cierre TEXT DEFAULT ''")
        # 2.13.0: sucursales que cierran se desactivan (se conservan fichajes, reportes e historial).
        await conn.execute("ALTER TABLE sucursales ADD COLUMN IF NOT EXISTS activa INTEGER DEFAULT 1")
        # 2.19.0: minutos de tardanza guardados al fichar (antes solo el si/no). Los fichajes tarde anteriores se
        # completan una sola vez con el horario actual del empleado (o la apertura de feriado de su sucursal).
        await conn.execute("ALTER TABLE fichajes ADD COLUMN IF NOT EXISTS minutos_tarde INTEGER")
        for r in await conn.fetch("SELECT f.id, f.fecha_hora, f.sucursal, u.hora_entrada, s.hora_apertura_feriado, fe.sucs_abren FROM fichajes f LEFT JOIN usuarios u ON u.dni=f.dni LEFT JOIN sucursales s ON s.nombre=f.sucursal LEFT JOIN feriados fe ON fe.fecha=substr(f.fecha_hora,1,10) WHERE f.tarde=1 AND f.minutos_tarde IS NULL"):
            esperada = r['hora_apertura_feriado'] if sucursal_abre(r['sucs_abren'], r['sucursal']) and r['hora_apertura_feriado'] else (r['hora_entrada'] or '09:00')
            try: mins = minutos_tarde((r['fecha_hora'] or '')[11:16], esperada)
            except ValueError: mins = 0   # hora mal cargada en un registro viejo: no frena el arranque
            await conn.execute("UPDATE fichajes SET minutos_tarde=$1 WHERE id=$2", mins, r['id'])
        # 2.20.0: horas extra. Se calculan al registrar la salida y quedan PENDIENTE hasta que el panel las aprueba o rechaza.
        await conn.execute("ALTER TABLE fichajes ADD COLUMN IF NOT EXISTS minutos_extra INTEGER DEFAULT 0")
        await conn.execute("ALTER TABLE fichajes ADD COLUMN IF NOT EXISTS extra_estado TEXT DEFAULT ''")
        await conn.execute("ALTER TABLE fichajes ADD COLUMN IF NOT EXISTS extra_por TEXT DEFAULT ''")
        # 2.21.0: quien hace horas extra por su cuenta (casilla del legajo). El resto solo suma con un pedido aceptado.
        await conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS extra_libre INTEGER DEFAULT 0")
        # Home office (2.22.0): dias fijos en el legajo ('1,3', weekday de Python), conceptos de solicitud marcados
        # como home office y la marca en el fichaje hecho fuera del radio en un dia de home office.
        await conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS dias_remoto TEXT DEFAULT ''")
        await conn.execute("ALTER TABLE tipos_solicitud ADD COLUMN IF NOT EXISTS remoto INTEGER DEFAULT 0")
        await conn.execute("ALTER TABLE fichajes ADD COLUMN IF NOT EXISTS remoto INTEGER DEFAULT 0")
        await conn.execute("""CREATE TABLE IF NOT EXISTS pedidos_extra (id SERIAL PRIMARY KEY, dni TEXT, fecha TEXT, minutos INTEGER,
            motivo TEXT DEFAULT '', estado TEXT DEFAULT 'PENDIENTE', pedido_por TEXT, pedido_en TEXT, respondido_en TEXT DEFAULT '',
            UNIQUE (dni, fecha))""")
        # 2.19.0: conformidad de vacaciones: el texto tal como se firmo, cuando y desde que IP. '' = sin firmar.
        for col in ("conformidad_en", "conformidad_ip", "conformidad_texto"):
            await conn.execute(f"ALTER TABLE solicitudes ADD COLUMN IF NOT EXISTS {col} TEXT DEFAULT ''")

        # Anuncios generales: los destinatarios se fijan al publicar (usuarios activos en ese momento),
        # asi el reporte de vistos/firmados no cambia con altas o bajas posteriores.
        await conn.execute('''CREATE TABLE IF NOT EXISTS anuncios (id SERIAL PRIMARY KEY, titulo TEXT NOT NULL, cuerpo TEXT NOT NULL, creado_por TEXT, creado_en TEXT, anulado_por TEXT, anulado_en TEXT)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS anuncio_lecturas (anuncio_id INTEGER REFERENCES anuncios(id) ON DELETE CASCADE, dni TEXT, visto_en TEXT, firmado_en TEXT, firma_ip TEXT, PRIMARY KEY(anuncio_id, dni))''')
        await conn.execute("CREATE INDEX IF NOT EXISTS anuncio_lecturas_dni ON anuncio_lecturas (dni)")

        # Claves de API (Ajustes del Sistema > Integraciones): solo lectura, "Authorization: Bearer jzp_...",
        # guardadas como SHA-256 (la clave entera se muestra una sola vez). Revocar = revocada_en.
        await conn.execute('''CREATE TABLE IF NOT EXISTS claves_api (id SERIAL PRIMARY KEY, nombre TEXT NOT NULL, clave_hash TEXT NOT NULL UNIQUE, pista TEXT NOT NULL, creada_en TIMESTAMPTZ NOT NULL DEFAULT now(), creada_por TEXT, ultimo_uso TIMESTAMPTZ, revocada_en TIMESTAMPTZ)''')

    await conn.close()

    DB.pool = await asyncpg.create_pool(DATABASE_URL, min_size=5, max_size=25)


async def close_db_pool():
    if DB.pool is not None:
        await DB.pool.close()


@asynccontextmanager
async def get_db():
    if DB.pool is None:
        raise HTTPException(status_code=503, detail="Servicio de base de datos no disponible.")
    async with DB.pool.acquire() as connection:
        yield connection


def verify_pw(plain: str, hashed: str) -> bool:
    # Argon2id (actual) o bcrypt (legado, se re-hashea a Argon2id en el login: ver
    # pw_necesita_rehash). Cualquier otro formato no valida: las cuentas heredadas en texto
    # plano o SHA-256 sin sal requieren que un admin resetee la clave.
    if not hashed: return False
    if hashed.startswith("$argon2"):
        return verify_password(plain, hashed)
    try:
        return verify_legacy_password(plain, hashed)
    except ValueError as e:
        # Hash bcrypt malformado en la base: no valida, y queda registrado para revisarlo.
        logger.warning("Hash de clave con formato invalido: %r", e)
        return False


def hash_pw(pw: str) -> str: return hash_password(pw)


def pw_necesita_rehash(hashed: str) -> bool:
    # True si el hash es de un esquema viejo (bcrypt) o de Argon2id con parametros desactualizados.
    return not hashed.startswith("$argon2") or needs_rehash(hashed)


# Clave provisoria aleatoria (se muestra una sola vez y siempre con req_cambio=1).
def gen_temp_pw() -> str: return secrets.token_urlsafe(9)


async def sesion_dni(request: Request):
    # DNI de la sesion opaca de la cookie (jztech_core.sessions), o None si no hay sesion valida.
    token = request.cookies.get(sessions.SESSION_COOKIE_NAME)
    if not token: return None
    if DB.pool is None:
        raise HTTPException(status_code=503, detail="Servicio de base de datos no disponible.")
    return await sessions.verify_session(DB.pool, token)


async def get_current_user(request: Request, allow_req_cambio: bool = False):
    dni = await sesion_dni(request)
    if not dni: return None
    async with get_db() as db:
        u = await db.fetchrow("SELECT activo, req_cambio FROM usuarios WHERE dni=$1", dni)
    if not u or u['activo'] == 0 or (u['req_cambio'] == 1 and not allow_req_cambio): return None
    return {"dni": dni}


async def abrir_sesion(response, dni: str) -> None:
    # Sesion opaca en base (7 dias): en la cookie viaja un token aleatorio y en la base solo su hash.
    token = await sessions.create_session(DB.pool, dni)
    sessions.set_session_cookie(response, token)


# === AUTENTICACION COMO DEPENDENCIAS DE FASTAPI (denegar por defecto) ===
# Toda ruta protegida depende, directa o indirectamente, de sesion_valida; el test
# test_deny_by_default.py falla si aparece una ruta que no lo haga y no este listada como publica.
# Los rechazos salen como {"msg": ...} (el formato que lee el frontend) via el handler de
# ErrorAuth registrado en main.py.

class ErrorAuth(Exception):
    def __init__(self, status_code: int, msg: str):
        self.status_code, self.msg = status_code, msg


async def sesion_valida(request: Request) -> str:
    dni = await sesion_dni(request)
    if not dni: raise ErrorAuth(401, "No autorizado")
    return dni


async def _usuario_activo(dni: str, allow_req_cambio: bool) -> dict:
    async with get_db() as db:
        u = await db.fetchrow("SELECT activo, req_cambio FROM usuarios WHERE dni=$1", dni)
    if not u or u['activo'] == 0 or (u['req_cambio'] == 1 and not allow_req_cambio):
        raise ErrorAuth(401, "No autorizado")
    return {"dni": dni}


async def requiere_sesion(dni: str = Depends(sesion_valida)) -> dict:
    # Usuario activo y sin clave provisoria pendiente de cambio.
    return await _usuario_activo(dni, allow_req_cambio=False)


async def requiere_sesion_cambio(dni: str = Depends(sesion_valida)) -> dict:
    # Como requiere_sesion, pero admite la clave provisoria (para poder cambiarla).
    return await _usuario_activo(dni, allow_req_cambio=True)


async def requiere_panel(user: dict = Depends(requiere_sesion)) -> dict:
    # Administrador (rol 0) o encargado (rol 1). Devuelve la fila completa del usuario.
    async with get_db() as db:
        adm = await db.fetchrow("SELECT * FROM usuarios WHERE dni=$1", user['dni'])
    if not adm or adm['rol'] not in (0, 1): raise ErrorAuth(403, "Privilegios insuficientes")
    return dict(adm)


def hash_clave_api(clave: str) -> str:
    return hashlib.sha256(clave.encode()).hexdigest()


async def requiere_clave_api(request: Request) -> dict:
    """Rutas /api/v1: "Authorization: Bearer jzp_..." generada en Ajustes del Sistema > Integraciones. Solo
    lectura, sin sesion ni CSRF. Rechaza con 401 + WWW-Authenticate y {"detail": ...}, como Flex y Tracker."""
    auth = request.headers.get("authorization", "")
    clave = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    bearer = {"WWW-Authenticate": "Bearer"}
    if not clave.startswith("jzp_"):
        raise HTTPException(status_code=401, detail="Falta la clave de API (Authorization: Bearer jzp_...).", headers=bearer)
    async with get_db() as db:
        fila = await db.fetchrow(
            "UPDATE claves_api SET ultimo_uso = now() WHERE clave_hash = $1 AND revocada_en IS NULL RETURNING id, nombre",
            hash_clave_api(clave))
    if fila is None:
        raise HTTPException(status_code=401, detail="Clave de API inválida o revocada.", headers=bearer)
    return {"id": fila["id"], "nombre": fila["nombre"]}
