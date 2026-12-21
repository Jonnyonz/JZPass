import asyncio
import hmac
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import JSONResponse
from jztech_core import altcha, mfa, sessions

from database import (
    logger,
    DB, SETUP_TOKEN, DUMMY_HASH, SECRET_KEY,
    csrf_signer, limiter, get_db, get_current_user, abrir_sesion, requiere_sesion, requiere_sesion_cambio,
    verify_pw, hash_pw, pw_necesita_rehash,
)

router = APIRouter()

EMISOR_MFA = "JZPass"


async def _sumar_fallo(db, u, max_intentos: int, msg: str) -> JSONResponse:
    """Un fallo mas de la cuenta (clave o codigo MFA): al llegar al maximo, bloqueo de 15 minutos."""
    i = (u['intentos'] or 0) + 1
    if i >= max_intentos:
        bloqueo_time = (datetime.now() + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        await db.execute("UPDATE usuarios SET intentos=$1, bloqueado_hasta=$2 WHERE dni=$3", i, bloqueo_time, u['dni'])
        return JSONResponse(status_code=403, content={"msg": "Bloqueo temporal por intentos fallidos."})
    await db.execute("UPDATE usuarios SET intentos=$1 WHERE dni=$2", i, u['dni'])
    return JSONResponse(status_code=400, content={"msg": f"{msg} Intentos restantes: {max_intentos-i}"})


def _bloqueada(u) -> bool:
    bloqueado = u['bloqueado_hasta']
    if bloqueado and str(bloqueado).strip() != "":
        try:
            return datetime.now() < datetime.strptime(str(bloqueado), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            logger.warning("bloqueado_hasta con formato invalido para el DNI %s: %r", u['dni'], bloqueado)
    return False


async def _max_intentos(db) -> int:
    cfg = await db.fetchrow("SELECT intentos_login FROM configuracion WHERE id=1")
    return cfg['intentos_login'] if cfg else 5


@router.get("/api/captcha")
@limiter.limit("30/minute")
async def captcha(request: Request):
    # Desafio de prueba de trabajo (jztech_core.altcha): el login lo pide desde el 2do fallo de la cuenta.
    return altcha.create_challenge(SECRET_KEY)


@router.get("/api/csrf-token")
async def get_csrf(request: Request):
    user = await get_current_user(request, allow_req_cambio=True)
    return {"token": csrf_signer.dumps(user['dni']) if user else ""}


@router.post("/api/login")
@limiter.limit("20/minute")
async def login(request: Request, response: Response, dni: str = Form(...), password: str = Form(...), captcha: str = Form("")):
    dni = dni.strip()
    password = password.strip()
    async with get_db() as db:
        max_intentos = await _max_intentos(db)

        u = await db.fetchrow("SELECT * FROM usuarios WHERE dni=$1", dni)
        if not u:
            await asyncio.to_thread(verify_pw, password, DUMMY_HASH)
            return JSONResponse(status_code=400, content={"msg": "Credenciales inválidas."})
        if u['activo'] == 0: return JSONResponse(status_code=403, content={"msg": "Usuario inactivo."})
        if _bloqueada(u): return JSONResponse(status_code=403, content={"msg": "Cuenta bloqueada temporalmente."})

        # 2.18.0: desde el 2do fallo de la cuenta, el captcha va ANTES de mirar la clave (cada intento le
        # cuesta CPU al bot). El frontend lo resuelve solo y reintenta: la persona no hace nada.
        if (u['intentos'] or 0) >= altcha.UMBRAL_FALLOS and not altcha.verify_solution(SECRET_KEY, captcha):
            return JSONResponse(status_code=400, content={"msg": "Verificación requerida.", "captcha": True})

        if not u['password'] or str(u['password']).strip() == "":
            return JSONResponse(status_code=400, content={"msg": "Cuenta sin clave configurada."})

        pw_correcto = await asyncio.to_thread(verify_pw, password, str(u['password']))
        if not pw_correcto:
            return await _sumar_fallo(db, u, max_intentos, "Clave incorrecta.")

        # Migracion transparente a Argon2id: si el hash guardado es bcrypt (o Argon2id con
        # parametros viejos), se re-hashea con la clave que se acaba de validar. Sin reset masivo.
        if await asyncio.to_thread(pw_necesita_rehash, str(u['password'])):
            nuevo_hash = await asyncio.to_thread(hash_pw, password)
            await db.execute("UPDATE usuarios SET password=$1 WHERE dni=$2", nuevo_hash, dni)

        # MFA activado por el usuario: la clave sola no abre sesion; falta el codigo (POST /api/login/mfa).
        # Los fallos no se ponen en cero hasta que el codigo sea correcto.
        if u['mfa_secret']:
            return {"msg": "ok", "mfa": True, "ticket": mfa.make_ticket(SECRET_KEY, dni)}

        await db.execute("UPDATE usuarios SET intentos=0, bloqueado_hasta=NULL WHERE dni=$1", dni)
        await abrir_sesion(response, dni)
        return {"msg": "ok", "req_cambio": u['req_cambio'] or 0, "rol": u['rol'] if u['rol'] is not None else 2}


@router.post("/api/login/mfa")
@limiter.limit("10/minute")
async def login_mfa(request: Request, response: Response, ticket: str = Form(...), codigo: str = Form(...)):
    """Segundo paso del login: codigo de la app de autenticacion o uno de recuperacion."""
    dni = mfa.read_ticket(SECRET_KEY, ticket)
    if not dni:
        return JSONResponse(status_code=400, content={"msg": "Venció el tiempo para el código. Volvé a ingresar.", "reiniciar": True})
    async with get_db() as db:
        u = await db.fetchrow("SELECT * FROM usuarios WHERE dni=$1", dni)
        if not u or u['activo'] == 0 or not u['mfa_secret']:
            return JSONResponse(status_code=400, content={"msg": "Volvé a ingresar.", "reiniciar": True})
        if _bloqueada(u): return JSONResponse(status_code=403, content={"msg": "Cuenta bloqueada temporalmente."})

        paso = mfa.verify_totp(u['mfa_secret'], codigo, last_step=u['mfa_last_step'])
        if paso is not None:
            await db.execute("UPDATE usuarios SET mfa_last_step=$1, intentos=0, bloqueado_hasta=NULL WHERE dni=$2", paso, dni)
        else:
            quedan = mfa.use_recovery_code(codigo, mfa.load_recovery(u['mfa_recovery']))
            if quedan is None:
                return await _sumar_fallo(db, u, await _max_intentos(db), "Código incorrecto.")
            await db.execute("UPDATE usuarios SET mfa_recovery=$1, intentos=0, bloqueado_hasta=NULL WHERE dni=$2", mfa.dump_recovery(quedan), dni)
            logger.info("Ingreso con codigo de recuperacion MFA (DNI %s, quedan %d)", dni, len(quedan))

    await abrir_sesion(response, dni)
    return {"msg": "ok", "req_cambio": u['req_cambio'] or 0, "rol": u['rol'] if u['rol'] is not None else 2}


# === MFA del propio usuario (Legajo): apagado hasta que cada uno lo activa ===

@router.get("/api/mfa")
async def mfa_estado(request: Request, user: dict = Depends(requiere_sesion)):
    async with get_db() as db:
        u = await db.fetchrow("SELECT mfa_secret, mfa_recovery FROM usuarios WHERE dni=$1", user['dni'])
    return {"activo": bool(u['mfa_secret']), "codigos_restantes": len(mfa.load_recovery(u['mfa_recovery']))}


@router.post("/api/mfa/iniciar")
@limiter.limit("10/minute")
async def mfa_iniciar(request: Request, user: dict = Depends(requiere_sesion)):
    # El secreto no se guarda hasta confirmar un codigo: vuelve con /api/mfa/activar.
    secreto = mfa.new_secret()
    uri = mfa.otpauth_uri(secreto, user['dni'], EMISOR_MFA)
    return {"secreto": secreto, "qr": mfa.qr_svg(uri), "uri": uri}


async def _clave_ok(db, dni: str, clave: str) -> bool:
    u = await db.fetchrow("SELECT password FROM usuarios WHERE dni=$1", dni)
    return bool(u and u['password']) and await asyncio.to_thread(verify_pw, clave.strip(), str(u['password']))


@router.post("/api/mfa/activar")
@limiter.limit("5/minute")
async def mfa_activar(request: Request, response: Response, secreto: str = Form(...), codigo: str = Form(...), clave: str = Form(...), user: dict = Depends(requiere_sesion)):
    secreto = secreto.strip().upper()
    if not re.fullmatch(r"[A-Z2-7]{32}", secreto):
        return JSONResponse(status_code=400, content={"msg": "Volvé a empezar la activación."})
    async with get_db() as db:
        if not await _clave_ok(db, user['dni'], clave):
            return JSONResponse(status_code=400, content={"msg": "Clave incorrecta."})
        paso = mfa.verify_totp(secreto, codigo)
        if paso is None:
            return JSONResponse(status_code=400, content={"msg": "El código no coincide. Revisá la hora del celular y probá con el próximo."})
        codigos, hashes = mfa.new_recovery_codes()
        await db.execute("UPDATE usuarios SET mfa_secret=$1, mfa_last_step=$2, mfa_recovery=$3 WHERE dni=$4",
                         secreto, paso, mfa.dump_recovery(hashes), user['dni'])
    # Cierra las demas sesiones (una sesion robada no sobrevive a la activacion) y deja esta abierta.
    await sessions.revoke_all_sessions_for_user(DB.pool, user['dni'])
    await abrir_sesion(response, user['dni'])
    logger.info("MFA activado (DNI %s)", user['dni'])
    return {"msg": "ok", "codigos": codigos}


@router.post("/api/mfa/desactivar")
@limiter.limit("5/minute")
async def mfa_desactivar(request: Request, codigo: str = Form(...), clave: str = Form(...), user: dict = Depends(requiere_sesion)):
    async with get_db() as db:
        u = await db.fetchrow("SELECT mfa_secret, mfa_last_step, mfa_recovery FROM usuarios WHERE dni=$1", user['dni'])
        if not u['mfa_secret']:
            return {"msg": "ok"}
        if not await _clave_ok(db, user['dni'], clave):
            return JSONResponse(status_code=400, content={"msg": "Clave incorrecta."})
        valido = (mfa.verify_totp(u['mfa_secret'], codigo, last_step=u['mfa_last_step']) is not None
                  or mfa.use_recovery_code(codigo, mfa.load_recovery(u['mfa_recovery'])) is not None)
        if not valido:
            return JSONResponse(status_code=400, content={"msg": "Código incorrecto."})
        await db.execute("UPDATE usuarios SET mfa_secret=NULL, mfa_last_step=NULL, mfa_recovery=NULL WHERE dni=$1", user['dni'])
    logger.info("MFA desactivado por el usuario (DNI %s)", user['dni'])
    return {"msg": "ok"}


@router.post("/api/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(sessions.SESSION_COOKIE_NAME)
    if token and DB.pool is not None:
        await sessions.revoke_session(DB.pool, token)
    sessions.clear_session_cookie(response)
    return {"msg": "ok"}


@router.post("/api/cambiar_clave")
@limiter.limit("5/minute")
async def cambiar_clave(request: Request, response: Response, nueva: str = Form(...), user: dict = Depends(requiere_sesion_cambio)):
    # requiere_sesion_cambio: admite la clave provisoria (es la pantalla a la que llega quien la tiene).

    nueva = nueva.strip()
    if len(nueva) < 8: return JSONResponse(status_code=400, content={"msg": "Mínimo 8 caracteres."})
    if not re.search(r'[A-Z]', nueva): return JSONResponse(status_code=400, content={"msg": "Mínimo 1 mayúscula."})
    if len(re.findall(r'\d', nueva)) < 2: return JSONResponse(status_code=400, content={"msg": "Mínimo 2 números."})
    if not re.search(r'[^a-zA-Z0-9]', nueva): return JSONResponse(status_code=400, content={"msg": "Mínimo 1 carácter especial."})

    async with get_db() as db:
        hashed_pw = await asyncio.to_thread(hash_pw, nueva)
        await db.execute("UPDATE usuarios SET password=$1, req_cambio=0 WHERE dni=$2", hashed_pw, user['dni'])

    # Cierra todas las sesiones del usuario (incluida esta) y abre una nueva para este dispositivo.
    await sessions.revoke_all_sessions_for_user(DB.pool, user['dni'])
    await abrir_sesion(response, user['dni'])
    return {"msg": "ok"}


@router.get("/api/setup/status")
async def setup_status():
    async with get_db() as db:
        count = await db.fetchval("SELECT COUNT(*) FROM usuarios")
    return {"needs_setup": (count or 0) == 0}


@router.post("/api/setup/admin")
@limiter.limit("5/minute")
async def setup_admin(request: Request, response: Response, token: str = Form(...), dni: str = Form(...), nombre: str = Form(...), password: str = Form(...)):
    if not SETUP_TOKEN or not hmac.compare_digest(token.strip(), SETUP_TOKEN):
        return JSONResponse(status_code=403, content={"msg": "Token de instalación inválido."})

    async with get_db() as db:
        count = await db.fetchval("SELECT COUNT(*) FROM usuarios")
        if (count or 0) > 0:
            return JSONResponse(status_code=403, content={"msg": "La configuración inicial ya fue completada."})

        dni, nombre, password = dni.strip(), nombre.strip(), password.strip()
        if not dni or not nombre:
            return JSONResponse(status_code=400, content={"msg": "Complete todos los campos."})
        if len(password) < 8: return JSONResponse(status_code=400, content={"msg": "Mínimo 8 caracteres."})
        if not re.search(r'[A-Z]', password): return JSONResponse(status_code=400, content={"msg": "Mínimo 1 mayúscula."})
        if len(re.findall(r'\d', password)) < 2: return JSONResponse(status_code=400, content={"msg": "Mínimo 2 números."})
        if not re.search(r'[^a-zA-Z0-9]', password): return JSONResponse(status_code=400, content={"msg": "Mínimo 1 carácter especial."})

        hashed_pw = await asyncio.to_thread(hash_pw, password)
        await db.execute(
            "INSERT INTO usuarios (dni, nombre, rol, sucursal, password, activo, req_cambio) VALUES ($1,$2,0,'',$3,1,0)",
            dni, nombre, hashed_pw
        )

    await abrir_sesion(response, dni)
    return {"msg": "ok"}
