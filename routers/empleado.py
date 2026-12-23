import math
import os
import uuid
from datetime import datetime, timedelta

import html

from fastapi import APIRouter, Depends, Form, Request, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse
from jztech_core import sessions

from routers.admin import recalcular_extra, recalcular_extra_dia
from database import (get_db, requiere_sesion, check_magic_bytes, limiter, sucursal_abre, solicitud_terminada,
                      get_real_ip, minutos_tarde, texto_conformidad)

router = APIRouter()


def calc_dist(lat1, lon1, lat2, lon2):
    R = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin(math.radians(lat2-lat1)/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(math.radians(lon2-lon1)/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


@router.get("/api/empleado/datos")
async def emp_datos(request: Request, user: dict = Depends(requiere_sesion)):
    async with get_db() as db:
        u = await db.fetchrow("SELECT nombre, rol, sucursal, dias_vacaciones, dias_remoto FROM usuarios WHERE dni=$1", user['dni'])
        sol = [dict(r) for r in await db.fetch("SELECT * FROM solicitudes WHERE dni=$1 ORDER BY id DESC", user['dni'])]
        fer = [dict(r) for r in await db.fetch("SELECT fecha, nombre FROM feriados")]
        fran = [dict(r) for r in await db.fetch("SELECT fecha, turno FROM mediofrancos WHERE dni=$1", user['dni'])]
        cfg_row = await db.fetchrow("SELECT * FROM configuracion WHERE id=1")
        cfg = dict(cfg_row) if cfg_row else {}
        tipos = [dict(r) for r in await db.fetch("SELECT * FROM tipos_solicitud")]
        if cfg.get('conformidad_vac') == 1:
            # Vacaciones aprobadas sin firmar que todavia no terminaron: la app muestra el texto y pide la firma.
            # (Al activar la opcion no se reclaman las vacaciones que ya pasaron.)
            descuentan = {t['nombre'] for t in tipos if t['descuenta_dias'] == 1}
            hoy = datetime.now().strftime("%Y-%m-%d")
            for s in sol:
                if s['estado'] == 'APROBADA' and s['concepto'] in descuentan and not s.get('conformidad_en') and (s['fecha_fin'] or s['fecha_ausencia']) >= hoy:
                    s['conformidad_pendiente'] = texto_conformidad(cfg.get('conformidad_vac_texto'), u['nombre'], user['dni'], s['fecha_ausencia'], s['fecha_fin'])
        # Pedidos de horas extra (2.21.0): los de los ultimos 30 dias en adelante; la app pide respuesta a los PENDIENTE.
        pedidos = [dict(r) for r in await db.fetch("SELECT id, fecha, minutos, motivo, estado, pedido_por FROM pedidos_extra WHERE dni=$1 AND fecha >= $2 ORDER BY fecha",
                                                   user['dni'], (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d"))] if cfg.get('horas_extra') else []
        fh = await db.fetchrow("SELECT fecha_hora, salida_manual FROM fichajes WHERE dni=$1 AND fecha_hora LIKE $2 ORDER BY id DESC LIMIT 1", user['dni'], f"{datetime.now().strftime('%Y-%m-%d')}%")
        fichaje_hoy = {"entrada": fh['fecha_hora'][11:16], "salida": fh['salida_manual']} if fh else None

        mis_emp = []
        mis_conv = []
        mis_francos = []
        mis_solic = []

        if u['rol'] == 1:
            mis_emp = [dict(r) for r in await db.fetch("SELECT dni, nombre FROM usuarios WHERE sucursal=$1 AND activo=1", u['sucursal'])]
            mis_conv = [dict(r) for r in await db.fetch("SELECT fc.* FROM feriados_convocados fc JOIN usuarios u ON fc.dni=u.dni WHERE u.sucursal=$1", u['sucursal'])]
            mis_francos = [dict(r) for r in await db.fetch("SELECT m.fecha, m.turno, u.nombre FROM mediofrancos m JOIN usuarios u ON m.dni=u.dni WHERE u.sucursal=$1", u['sucursal'])]
            mis_solic = [dict(r) for r in await db.fetch("SELECT s.fecha_ausencia, s.fecha_fin, s.concepto, u.nombre FROM solicitudes s JOIN usuarios u ON s.dni=u.dni WHERE u.sucursal=$1 AND s.estado='APROBADA'", u['sucursal'])]

        return {"nombre": u['nombre'], "rol": u['rol'], "sucursal": u['sucursal'], "dias_vacaciones": u['dias_vacaciones'], "solicitudes": sol, "feriados": fer, "francos": fran, "config": cfg, "tipos_solicitud": tipos, "mis_empleados": mis_emp, "mis_convocatorias": mis_conv, "loc_francos": mis_francos, "loc_solic": mis_solic, "fichaje_hoy": fichaje_hoy, "pedidos_extra": pedidos,
                "remoto_hoy": await dia_remoto(db, user['dni'], u['dias_remoto'], datetime.now().strftime("%Y-%m-%d"))}


async def dia_remoto(db, dni: str, dias_remoto: str, hoy: str) -> bool:
    """Home office (2.22.0): dia fijo del legajo o solicitud aprobada de un concepto marcado como home office."""
    if str(datetime.strptime(hoy, "%Y-%m-%d").weekday()) in (dias_remoto or '').split(','): return True
    return bool(await db.fetchval("SELECT 1 FROM solicitudes s JOIN tipos_solicitud ts ON s.concepto=ts.nombre WHERE s.dni=$1 AND ts.remoto=1 AND s.estado='APROBADA' AND $2 BETWEEN s.fecha_ausencia AND s.fecha_fin LIMIT 1", dni, hoy))


@router.post("/api/fichar")
@limiter.limit("10/minute")
async def fichar(request: Request, lat: float = Form(...), lon: float = Form(...), user: dict = Depends(requiere_sesion)):
    async with get_db() as db:
        cfg_row = await db.fetchrow("SELECT * FROM configuracion WHERE id=1")
        cfg = dict(cfg_row) if cfg_row else {'distancia_gps': 50, 'anti_rebote_min': 5, 'tolerancia_tarde': 10, 'jornada_minima_hs': 3.0, 'franco_manana_ingreso': '15:00', 'franco_tarde_salida': '12:00', 'gps_estricto': 1}
        hoy = datetime.now().strftime("%Y-%m-%d")

        ult_registro = await db.fetchrow("SELECT fecha_hora FROM fichajes WHERE dni=$1 ORDER BY id DESC LIMIT 1", user['dni'])
        if ult_registro:
            tdelta_global = (datetime.now() - datetime.strptime(ult_registro['fecha_hora'], "%Y-%m-%d %H:%M:%S")).total_seconds()
            if tdelta_global < (cfg.get('anti_rebote_min', 5) * 60):
                return JSONResponse(status_code=403, content={"msg": f"Sistema anti-rebote en curso. Aguarde {cfg.get('anti_rebote_min', 5)} minutos."})

        lic = await db.fetchrow("SELECT s.concepto FROM solicitudes s JOIN tipos_solicitud ts ON s.concepto=ts.nombre WHERE s.dni=$1 AND ts.tipo='DIAS' AND COALESCE(ts.remoto,0)=0 AND s.estado='APROBADA' AND $2 BETWEEN s.fecha_ausencia AND s.fecha_fin", user['dni'], hoy)
        if lic: return JSONResponse(status_code=403, content={"msg": f"Usuario bajo concepto: {lic['concepto']}."})

        u = await db.fetchrow("SELECT sucursal, activo, hora_entrada, dias_remoto FROM usuarios WHERE dni=$1", user['dni'])
        if u['activo'] == 0: return JSONResponse(status_code=403, content={"msg": "Usuario inactivo."})

        ult_hoy = await db.fetchrow("SELECT id, fecha_hora, salida_manual FROM fichajes WHERE dni=$1 AND fecha_hora LIKE $2 ORDER BY id DESC LIMIT 1", user['dni'], f"{hoy}%")
        suc = await db.fetchrow("SELECT lat, lon, hora_apertura_feriado, activa FROM sucursales WHERE nombre=$1", u['sucursal'])
        # Sucursal borrada o desactivada (2.13.1): no se ficha contra un local que no opera; el admin reasigna al empleado.
        if not suc or suc['activa'] == 0: return JSONResponse(status_code=403, content={"msg": "Tu sucursal no está activa: avisá al administrador para que te reasigne."})

        dist = calc_dist(lat, lon, suc['lat'], suc['lon'])
        is_fuera_rango = dist > cfg.get('distancia_gps', 50)

        # Home office: ese dia no se controla la distancia; la ubicacion se guarda igual y el fichaje queda marcado.
        remoto = is_fuera_rango and await dia_remoto(db, user['dni'], u['dias_remoto'], hoy)

        if is_fuera_rango and not remoto and cfg.get('gps_estricto', 1) == 1:
            return JSONResponse(status_code=403, content={"msg": f"Fuera de rango establecido ({int(dist)}m. Límite: {int(cfg.get('distancia_gps', 50))}m)"})

        fer = await db.fetchrow("SELECT sucs_abren FROM feriados WHERE fecha=$1", hoy)
        es_feriado_abierto = fer and sucursal_abre(fer['sucs_abren'], u['sucursal'])
        franco = await db.fetchrow("SELECT turno FROM mediofrancos WHERE dni=$1 AND fecha=$2", user['dni'], hoy)

        if ult_hoy:
            if ult_hoy['salida_manual']: return JSONResponse(status_code=403, content={"msg": "Salida previamente registrada."})
            tdelta = (datetime.now() - datetime.strptime(ult_hoy['fecha_hora'], "%Y-%m-%d %H:%M:%S")).total_seconds()
            es_franco_tarde = franco and franco['turno'] == 'TARDE'

            if es_franco_tarde:
                if datetime.now().time() < datetime.strptime(cfg.get('franco_tarde_salida', '12:00'), "%H:%M").time():
                    return JSONResponse(status_code=403, content={"msg": f"Salida de Franco Tarde se habilita a las {cfg.get('franco_tarde_salida', '12:00')}hs."})
            else:
                limite_minimo_segundos = cfg.get('jornada_minima_hs', 3.0) * 3600
                if tdelta < limite_minimo_segundos:
                    return JSONResponse(status_code=403, content={"msg": f"Jornada mínima no cumplida ({cfg.get('jornada_minima_hs', 3.0)}hs)."})

            motivo_sal = f"App JZ PASS [GPS {int(dist)}m]" if is_fuera_rango and not remoto else "App JZ PASS"
            await db.execute("UPDATE fichajes SET salida_manual=$1, motivo_salida=$2 WHERE id=$3", datetime.now().strftime("%H:%M"), motivo_sal, ult_hoy['id'])
            extra = await recalcular_extra(db, ult_hoy['id'])
            aviso = f" Quedaron {extra // 60}:{extra % 60:02d} h extra para aprobar." if extra else ""
            return {"msg": f"Salida registrada con éxito ({'home office' if remoto else f'{int(dist)}m'}).{aviso}"}
        else:
            if es_feriado_abierto: h_ent = datetime.strptime(suc['hora_apertura_feriado'], "%H:%M")
            else:
                h_ent = datetime.strptime(u['hora_entrada'], "%H:%M")
                if franco and franco['turno'] == 'MAÑANA': h_ent = datetime.strptime(cfg.get('franco_manana_ingreso', '15:00'), "%H:%M")

            h_esperada = h_ent.strftime("%H:%M")
            h_ent = h_ent + timedelta(minutes=cfg.get('tolerancia_tarde', 10))

            if franco:
                tarde = 0
            else:
                tarde = 1 if datetime.strptime(datetime.now().strftime("%H:%M"), "%H:%M") > h_ent else 0
            mins_tarde = minutos_tarde(datetime.now().strftime("%H:%M"), h_esperada) if tarde else 0

            motivo_ent = f"[GPS {int(dist)}m - Auditoría]" if is_fuera_rango and not remoto else ""
            await db.execute("INSERT INTO fichajes (dni, sucursal, fecha_hora, lat, lon, distancia, tarde, motivo_entrada, minutos_tarde, remoto) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)", user['dni'], u['sucursal'], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), float(lat), float(lon), float(dist), tarde, motivo_ent, mins_tarde, int(remoto))
            return {"msg": f"Ingreso registrado con éxito ({'home office' if remoto else f'{int(dist)}m'})"}


@router.post("/api/solicitud/crear")
@limiter.limit("10/minute")
async def crear_solicitud(request: Request, concepto: str = Form(...), fecha_ausencia: str = Form(...), fecha_fin: str = Form(""), hora_inicio: str = Form(""), hora_fin: str = Form(""), motivo: str = Form(...), comprobante: UploadFile = File(None), user: dict = Depends(requiere_sesion)):
    filename = ""

    async with get_db() as db:
        duplicado = await db.fetchrow("SELECT id FROM solicitudes WHERE dni=$1 AND concepto=$2 AND fecha_ausencia=$3 AND estado='PENDIENTE'", user['dni'], concepto, fecha_ausencia)
        if duplicado:
            return JSONResponse(status_code=400, content={"msg": "Solicitud duplicada en curso."})

        tipo_sol = await db.fetchrow("SELECT * FROM tipos_solicitud WHERE nombre=$1", concepto)
        cfg_row = await db.fetchrow("SELECT * FROM configuracion WHERE id=1")
        cfg = dict(cfg_row) if cfg_row else {'vac_anticipo_dias': 14}

        if not tipo_sol: return JSONResponse(status_code=400, content={"msg": "Concepto inválido."})
        if tipo_sol['requiere_foto'] == 1 and (not comprobante or not comprobante.filename):
            return JSONResponse(status_code=400, content={"msg": "El documento adjunto es obligatorio."})

        if comprobante and hasattr(comprobante, 'filename') and comprobante.filename:
            raw = await comprobante.read(5 * 1024 * 1024 + 1)
            if len(raw) > 5 * 1024 * 1024: return JSONResponse(status_code=413, content={"msg": "El archivo excede los 5MB."})
            ext = check_magic_bytes(raw)
            if not ext: return JSONResponse(status_code=400, content={"msg": "Formato de archivo no admitido."})
            filename = f"{uuid.uuid4().hex}.{ext}"
            with open(os.path.join("uploads", filename), "wb") as f: f.write(raw)

        if tipo_sol['tipo'] == 'DIAS':
            try:
                d_inicio = datetime.strptime(fecha_ausencia, "%Y-%m-%d")
                d_fin = datetime.strptime(fecha_fin, "%Y-%m-%d")
            except ValueError: return JSONResponse(status_code=400, content={"msg": "Estructura de fecha inválida."})
            if d_fin < d_inicio: return JSONResponse(status_code=400, content={"msg": "La fecha de fin es menor a la de inicio."})
            dias_solicitados = (d_fin - d_inicio).days + 1

            async with db.transaction():
                if tipo_sol['descuenta_dias'] == 1:
                    if (d_inicio - datetime.now()).days < cfg.get('vac_anticipo_dias', 14):
                        return JSONResponse(status_code=400, content={"msg": f"El aviso previo debe ser de {cfg.get('vac_anticipo_dias', 14)} días mínimo."})
                    u = await db.fetchrow("SELECT dias_vacaciones FROM usuarios WHERE dni=$1", user['dni'])
                    p_row = await db.fetchrow("SELECT SUM(horas) as pendientes FROM solicitudes s JOIN tipos_solicitud ts ON s.concepto=ts.nombre WHERE s.dni=$1 AND ts.descuenta_dias=1 AND s.estado='PENDIENTE'", user['dni'])
                    h_pend = p_row['pendientes'] if p_row and p_row['pendientes'] else 0
                    if (dias_solicitados + h_pend) > u['dias_vacaciones']:
                        return JSONResponse(status_code=400, content={"msg": "Saldo de vacaciones insuficiente."})

                horas_guardadas = dias_solicitados * float(tipo_sol['horas_por_dia'] if tipo_sol['horas_por_dia'] > 0 else 1)
                f_carga = datetime.now().strftime("%Y-%m-%d %H:%M")

                nuevo_id = await db.fetchval("INSERT INTO solicitudes (dni, concepto, fecha_ausencia, fecha_fin, hora_inicio, hora_fin, horas, motivo, archivo, fecha_carga) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id", user['dni'], concepto, fecha_ausencia, fecha_fin, "", "", horas_guardadas, motivo, filename, f_carga)
            return {"msg": f"Solicitud registrada bajo el ID #{nuevo_id}."}
        else:
            try:
                h_in = datetime.strptime(hora_inicio, "%H:%M")
                h_out = datetime.strptime(hora_fin, "%H:%M")
            except ValueError: return JSONResponse(status_code=400, content={"msg": "Datos de horario incompletos."})
            horas_totales = (h_out - h_in).total_seconds() / 3600
            if horas_totales < 0: horas_totales += 24

            f_carga = datetime.now().strftime("%Y-%m-%d %H:%M")
            nuevo_id = await db.fetchval("INSERT INTO solicitudes (dni, concepto, fecha_ausencia, fecha_fin, hora_inicio, hora_fin, horas, motivo, archivo, fecha_carga) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id", user['dni'], concepto, fecha_ausencia, "", h_in.strftime("%H:%M"), h_out.strftime("%H:%M"), round(horas_totales,2), motivo, filename, f_carga)
            return {"msg": f"Solicitud registrada bajo el ID #{nuevo_id}."}


@router.post("/api/solicitud/adjuntar")
@limiter.limit("10/minute")
async def adjuntar_comprobante(request: Request, solicitud_id: int = Form(...), comprobante: UploadFile = File(...), cual: str = Form("inicio"), user: dict = Depends(requiere_sesion)):
    """Adjunta el documento de la solicitud (cual=inicio, solo mientras esta pendiente) o la constancia de cierre
    (cual=cierre: el concepto la pide, la solicitud esta aprobada y el permiso ya termino)."""
    raw = await comprobante.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024: return JSONResponse(status_code=413, content={"msg": "El archivo excede los 5MB."})
    ext = check_magic_bytes(raw)
    if not ext: return JSONResponse(status_code=400, content={"msg": "Formato no autorizado."})
    async with get_db() as db:
        sol = await db.fetchrow("SELECT s.*, ts.requiere_cierre FROM solicitudes s JOIN tipos_solicitud ts ON s.concepto=ts.nombre WHERE s.id=$1", int(solicitud_id))
        if not sol or sol['dni'] != user['dni']: return JSONResponse(status_code=403, content={"msg": "Acceso denegado."})
        if cual == 'cierre':
            if sol['requiere_cierre'] != 1: return JSONResponse(status_code=400, content={"msg": "Este concepto no pide constancia de cierre."})
            if sol['estado'] != 'APROBADA': return JSONResponse(status_code=400, content={"msg": "La solicitud tiene que estar aprobada."})
            if not solicitud_terminada(dict(sol)): return JSONResponse(status_code=400, content={"msg": "La constancia de cierre se sube cuando termina el permiso."})
            col = 'archivo_cierre'
        else:
            if sol['estado'] != 'PENDIENTE': return JSONResponse(status_code=400, content={"msg": "El documento se adjunta mientras la solicitud está pendiente."})
            col = 'archivo'
        filename = f"{uuid.uuid4().hex}.{ext}"
        with open(os.path.join("uploads", filename), "wb") as f: f.write(raw)
        await db.execute(f"UPDATE solicitudes SET {col}=$1 WHERE id=$2", filename, int(solicitud_id))
    viejo = sol[col]
    if viejo and viejo != "null" and os.path.isfile(os.path.join("uploads", viejo)): os.remove(os.path.join("uploads", viejo))
    return {"msg": "ok"}


@router.post("/api/solicitud/cancelar")
@limiter.limit("10/minute")
async def cancelar_solicitud(request: Request, solicitud_id: int = Form(...), user: dict = Depends(requiere_sesion)):
    async with get_db() as db:
        sol = await db.fetchrow("SELECT id, archivo, archivo_cierre FROM solicitudes WHERE id=$1 AND dni=$2 AND estado='PENDIENTE'", solicitud_id, user['dni'])
        if not sol:
            return JSONResponse(status_code=400, content={"msg": "La solicitud no se encuentra o ya fue procesada."})

        for a in (sol['archivo'], sol['archivo_cierre']):
            if a and a != "null" and os.path.isfile(os.path.join("uploads", a)):
                os.remove(os.path.join("uploads", a))

        await db.execute("DELETE FROM solicitudes WHERE id=$1", solicitud_id)
    return {"msg": "Solicitud cancelada de manera exitosa."}


# === CONFORMIDAD DE VACACIONES (2.19.0, opcional: Ajustes del Sistema > Politicas de Licencias) ===

@router.post("/api/pedido_extra/responder")
@limiter.limit("10/minute", key_func=lambda request: request.cookies.get(sessions.SESSION_COOKIE_NAME) or get_real_ip(request))
async def responder_pedido_extra(request: Request, id: int = Form(...), acepta: int = Form(...), user: dict = Depends(requiere_sesion)):
    # El empleado acepta o no un pedido de horas extra (2.21.0). Solo los propios y una sola vez: para cambiar la
    # respuesta el administrador borra el pedido y lo hace de nuevo.
    async with get_db() as db:
        ped = await db.fetchrow("UPDATE pedidos_extra SET estado=$1, respondido_en=$2 WHERE id=$3 AND dni=$4 AND estado='PENDIENTE' RETURNING dni, fecha",
                                'ACEPTADO' if acepta == 1 else 'RECHAZADO', datetime.now().strftime("%Y-%m-%d %H:%M"), id, user['dni'])
        if not ped: return JSONResponse(status_code=404, content={"msg": "Ese pedido no existe o ya fue respondido."})
        if acepta == 1: await recalcular_extra_dia(db, ped['dni'], ped['fecha'])   # pedido de un dia ya fichado
    return {"msg": "Pedido aceptado." if acepta == 1 else "Avisamos que no podés."}


async def _sol_vacaciones(db, solicitud_id: int):
    return await db.fetchrow("SELECT s.*, u.nombre, u.sucursal, ts.descuenta_dias FROM solicitudes s JOIN usuarios u ON u.dni=s.dni JOIN tipos_solicitud ts ON ts.nombre=s.concepto WHERE s.id=$1", solicitud_id)


@router.post("/api/solicitud/conformidad")
# Limite por sesion y no por IP, como la firma de anuncios: una sucursal suele salir por la misma IP publica.
@limiter.limit("5/minute", key_func=lambda request: request.cookies.get(sessions.SESSION_COOKIE_NAME) or get_real_ip(request))
async def firmar_conformidad(request: Request, solicitud_id: int = Form(...), dni: str = Form(""), user: dict = Depends(requiere_sesion)):
    # Igual que la firma de anuncios: pide escribir el DNI de la sesion y guarda fecha, hora e IP. Ademas guarda el
    # texto tal como se firmo, porque la plantilla es editable.
    solo_digitos = lambda s: "".join(c for c in str(s) if c.isdigit())
    if not solo_digitos(dni) or solo_digitos(dni) != solo_digitos(user['dni']):
        return JSONResponse(status_code=400, content={"msg": "DNI incorrecto. La conformidad no se firmó."})
    async with get_db() as db:
        cfg = await db.fetchrow("SELECT conformidad_vac, conformidad_vac_texto FROM configuracion WHERE id=1")
        sol = await _sol_vacaciones(db, solicitud_id)
        if not sol or sol['dni'] != user['dni']: return JSONResponse(status_code=403, content={"msg": "Acceso denegado."})
        if not cfg or cfg['conformidad_vac'] != 1 or sol['descuenta_dias'] != 1 or sol['estado'] != 'APROBADA':
            return JSONResponse(status_code=400, content={"msg": "Esta solicitud no pide conformidad."})
        texto = texto_conformidad(cfg['conformidad_vac_texto'], sol['nombre'], sol['dni'], sol['fecha_ausencia'], sol['fecha_fin'])
        res = await db.execute("UPDATE solicitudes SET conformidad_en=$2, conformidad_ip=$3, conformidad_texto=$4 WHERE id=$1 AND estado='APROBADA' AND COALESCE(conformidad_en,'')=''", solicitud_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), get_real_ip(request), texto)
    if res == "UPDATE 0": return JSONResponse(status_code=400, content={"msg": "La conformidad ya estaba firmada."})
    return {"msg": "Conformidad registrada."}


@router.get("/api/solicitud/{solicitud_id}/conformidad")
async def ver_conformidad(solicitud_id: int, user: dict = Depends(requiere_sesion)):
    """Hoja para ver o imprimir: el texto firmado con su fecha e IP, o el texto con renglon para firmar a mano."""
    async with get_db() as db:
        yo = await db.fetchrow("SELECT rol, sucursal FROM usuarios WHERE dni=$1", user['dni'])
        sol = await _sol_vacaciones(db, solicitud_id)
        cfg = await db.fetchrow("SELECT empresa_nombre, conformidad_vac_texto FROM configuracion WHERE id=1")
    permitido = sol and (sol['dni'] == user['dni'] or yo['rol'] == 0 or (yo['rol'] == 1 and yo['sucursal'] == sol['sucursal']))
    if not permitido or sol['descuenta_dias'] != 1 or sol['estado'] != 'APROBADA':
        return JSONResponse(status_code=404, content={"msg": "No hay conformidad para esta solicitud."})
    e = html.escape
    # El renglon para firmar a mano va siempre: quien quiera el papel firmado lo imprime igual.
    pie = "<div class=\"m\"><span>Firma</span><span>Aclaración</span><span>Fecha</span></div>"
    if sol['conformidad_en']:
        texto = sol['conformidad_texto']
        pie = f"<p class=\"f\">Firmado en la app por {e(sol['nombre'])} (DNI {e(sol['dni'])}) el {e(sol['conformidad_en'])} desde la IP {e(sol['conformidad_ip'] or '-')}.</p>" + pie
    else:
        texto = texto_conformidad(cfg['conformidad_vac_texto'] if cfg else None, sol['nombre'], sol['dni'], sol['fecha_ausencia'], sol['fecha_fin'])
    return HTMLResponse(f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Conformidad de vacaciones #{solicitud_id}</title><style>
body{{font:16px/1.7 Georgia,serif;color:#111;max-width:720px;margin:40px auto;padding:0 24px}}h1{{font-size:20px;margin:0 0 4px}}
small{{color:#555}}.t{{margin:32px 0;white-space:pre-line}}.f{{font-size:13px;color:#333;border-top:1px solid #999;padding-top:12px}}
.m{{display:flex;gap:24px;margin-top:90px}}.m span{{flex:1;border-top:1px solid #111;padding-top:6px;font-size:13px;text-align:center}}
button{{font:14px system-ui,sans-serif;padding:8px 16px;margin-top:32px;cursor:pointer}}@media print{{button{{display:none}}}}</style></head><body>
<h1>Conformidad de vacaciones</h1><small>{e((cfg['empresa_nombre'] if cfg else '') or '')} · Solicitud #{solicitud_id}</small>
<div class="t">{e(texto)}</div>{pie}<button onclick="window.print()">Imprimir</button></body></html>""")
