import asyncio
import csv
import io
import json
import os
import re
import time
import urllib.request
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from jztech_core import sessions

from database import (DB, VERSION, get_db, requiere_panel, hash_pw, gen_temp_pw, check_magic_bytes, sucursal_abre, logger,
                      minutos_tarde, minutos_extra, CONFORMIDAD_TEXTO)


class CSVInvalido(ValueError):
    pass

router = APIRouter()


@router.get("/api/datos_panel")
async def get_datos(request: Request, adm: dict = Depends(requiere_panel)):

    async with get_db() as db:
        cfg_row = await db.fetchrow("SELECT * FROM configuracion WHERE id=1")
        cfg = dict(cfg_row) if cfg_row else {}
        tipos = [dict(r) for r in await db.fetch("SELECT * FROM tipos_solicitud")]

        if adm['rol'] == 0:
            usuarios = [dict(r) for r in await db.fetch("SELECT dni, nombre, rol, sucursal, bloqueado_hasta, activo, hora_entrada, hora_salida, dias_vacaciones, calle, altura, depto, cp, mail, telefono, mapa, fecha_baja, dias_laborables, extra_libre, dias_remoto, (mfa_secret IS NOT NULL) AS mfa FROM usuarios")]
            sol = [dict(r) for r in await db.fetch("SELECT s.*, u.nombre, u.sucursal FROM solicitudes s JOIN usuarios u ON s.dni=u.dni ORDER BY s.id DESC")]
            fr = [dict(r) for r in await db.fetch("SELECT m.*, u.nombre, u.sucursal FROM mediofrancos m JOIN usuarios u ON m.dni=u.dni ORDER BY m.fecha DESC")]
            conv = [dict(r) for r in await db.fetch("SELECT fc.dni, fc.fecha, u.nombre, u.sucursal FROM feriados_convocados fc JOIN usuarios u ON fc.dni=u.dni")]
            fichajes = [dict(r) for r in await db.fetch("SELECT f.*, u.nombre, u.hora_entrada, u.hora_salida FROM fichajes f JOIN usuarios u ON f.dni=u.dni ORDER BY f.fecha_hora DESC LIMIT 1500")]
        else:
            suc = adm['sucursal']
            usuarios = [dict(r) for r in await db.fetch("SELECT dni, nombre, rol, sucursal, bloqueado_hasta, activo, hora_entrada, hora_salida, dias_vacaciones, calle, altura, depto, cp, mail, telefono, mapa, fecha_baja, dias_laborables, extra_libre, dias_remoto, (mfa_secret IS NOT NULL) AS mfa FROM usuarios WHERE sucursal=$1", suc)]
            sol = [dict(r) for r in await db.fetch("SELECT s.*, u.nombre, u.sucursal FROM solicitudes s JOIN usuarios u ON s.dni=u.dni WHERE u.sucursal=$1 ORDER BY s.id DESC", suc)]
            fr = [dict(r) for r in await db.fetch("SELECT m.*, u.nombre, u.sucursal FROM mediofrancos m JOIN usuarios u ON m.dni=u.dni WHERE u.sucursal=$1 ORDER BY m.fecha DESC", suc)]
            conv = [dict(r) for r in await db.fetch("SELECT fc.dni, fc.fecha, u.nombre, u.sucursal FROM feriados_convocados fc JOIN usuarios u ON fc.dni=u.dni WHERE u.sucursal=$1", suc)]
            fichajes = [dict(r) for r in await db.fetch("SELECT f.*, u.nombre, u.hora_entrada, u.hora_salida FROM fichajes f JOIN usuarios u ON f.dni=u.dni WHERE u.sucursal=$1 ORDER BY f.fecha_hora DESC LIMIT 1500", suc)]

        sucs = [dict(r) for r in await db.fetch("SELECT * FROM sucursales")]
        fer = [dict(r) for r in await db.fetch("SELECT * FROM feriados ORDER BY fecha DESC")]
        # Pedidos de horas extra (2.21.0). El encargado ve los de su sucursal; pedir y borrar es del administrador.
        # trabajado: aceptado y con horas extra ya contadas ese dia; esos no se borran (2.21.1).
        q_ped = "SELECT p.*, u.nombre, u.sucursal, (p.estado='ACEPTADO' AND EXISTS (SELECT 1 FROM fichajes f WHERE f.dni=p.dni AND f.fecha_hora LIKE p.fecha || '%' AND f.minutos_extra > 0)) AS trabajado FROM pedidos_extra p JOIN usuarios u ON u.dni=p.dni"
        pedidos = [dict(r) for r in (await db.fetch(q_ped + " ORDER BY p.fecha DESC LIMIT 500") if adm['rol'] == 0
                                     else await db.fetch(q_ped + " WHERE u.sucursal=$1 ORDER BY p.fecha DESC LIMIT 500", adm['sucursal']))]

        return {"version": VERSION, "rol": adm['rol'], "sucursal": adm['sucursal'], "usuarios": usuarios, "fichajes": fichajes, "sucursales": sucs, "francos": fr, "feriados": fer, "solicitudes": sol, "convocados": conv, "config": cfg, "tipos_solicitud": tipos, "pedidos_extra": pedidos}


# === AVISO DE VERSION NUEVA (GitHub Releases) ===
# Solo informa: la actualizacion se aplica en el servidor (install.sh con Docker, jzpass-actualizar sin Docker),
# nunca descargando codigo desde la app. Se guarda una hora: sin token GitHub permite 60 consultas por hora.
_ultima_consulta = {"t": 0.0, "datos": None}


def _version_tupla(v: str):
    partes = []
    for p in str(v).lower().lstrip("v").strip().split(".")[:3]:
        partes.append(int(p) if p.isdigit() else 0)
    return tuple(partes + [0] * (3 - len(partes)))


def _ultima_publicada() -> dict:
    req = urllib.request.Request("https://api.github.com/repos/Jonnyonz/JZPass/releases/latest",
                                 headers={"User-Agent": "JZPass-UpdateCheck", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.loads(r.read().decode("utf-8"))
    return {"tag": d.get("tag_name") or "v0.0.0", "nombre": d.get("name") or "", "notas": (d.get("body") or "")[:4000],
            "publicada": d.get("published_at") or "", "url": d.get("html_url") or ""}


@router.get("/api/admin/actualizacion")
async def consultar_actualizacion(adm: dict = Depends(requiere_panel)):
    if adm['rol'] != 0: return JSONResponse(status_code=403, content={"msg": "Acceso denegado."})
    if _ultima_consulta["datos"] is None or time.monotonic() - _ultima_consulta["t"] > 3600:
        try:
            _ultima_consulta["datos"] = await asyncio.to_thread(_ultima_publicada)
            _ultima_consulta["t"] = time.monotonic()
        except Exception as e:
            # Sin internet o GitHub caido: no es un error de la app. Se reintenta en la proxima consulta.
            logger.warning("No se pudo consultar la ultima version publicada: %r", e)
            return {"version_actual": VERSION, "hay_nueva": False, "error": "No se pudo consultar las versiones publicadas."}
    d = _ultima_consulta["datos"]
    return {"version_actual": VERSION, "version_nueva": d["tag"].lstrip("v"), "hay_nueva": _version_tupla(d["tag"]) > _version_tupla(VERSION),
            "nombre": d["nombre"], "notas": d["notas"], "publicada": d["publicada"], "url": d["url"]}


@router.post("/api/admin/{action}")
async def admin_actions(request: Request, action: str, adm: dict = Depends(requiere_panel)):
    form = await request.form()

    async with get_db() as db:
        if adm['rol'] == 0:
            if action == "guardar_suc":
                await db.execute("INSERT INTO sucursales (nombre,lat,lon,hora_cierre,hora_apertura_feriado,hora_cierre_feriado) VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT (nombre) DO UPDATE SET lat=EXCLUDED.lat, lon=EXCLUDED.lon, hora_cierre=EXCLUDED.hora_cierre, hora_apertura_feriado=EXCLUDED.hora_apertura_feriado, hora_cierre_feriado=EXCLUDED.hora_cierre_feriado", str(form.get('d1')), float(form.get('d2')), float(form.get('d3')), str(form.get('d4')), str(form.get('d6')), str(form.get('d7')))
            elif action == "editar_suc":
                await db.execute("UPDATE sucursales SET nombre=$1, lat=$2, lon=$3, hora_cierre=$4, hora_apertura_feriado=$5, hora_cierre_feriado=$6 WHERE nombre=$7", str(form.get('d2')), float(form.get('d3')), float(form.get('d4')), str(form.get('d5')), str(form.get('d6')), str(form.get('d7')), str(form.get('d1')))
            elif action == "borrar_suc":
                # Borrar solo si no quedo nada apuntando a la sucursal (los usuarios y fichajes la referencian por nombre).
                nombre = str(form.get('d1'))
                n_emp = await db.fetchval("SELECT COUNT(*) FROM usuarios WHERE sucursal=$1", nombre)
                n_fich = await db.fetchval("SELECT COUNT(*) FROM fichajes WHERE sucursal=$1", nombre)
                if n_emp or n_fich:
                    return JSONResponse(status_code=400, content={"msg": f"La sucursal tiene {n_emp} empleado(s) y {n_fich} fichaje(s): desactivala en vez de borrarla."})
                await db.execute("DELETE FROM sucursales WHERE nombre=$1", nombre)
            elif action == "activar_suc":
                nombre = str(form.get('d1')); activa = 1 if str(form.get('d2')) == '1' else 0
                if not activa:
                    n_act = await db.fetchval("SELECT COUNT(*) FROM usuarios WHERE sucursal=$1 AND activo=1", nombre)
                    if n_act:
                        return JSONResponse(status_code=400, content={"msg": f"La sucursal tiene {n_act} empleado(s) activo(s): reasignalos o dalos de baja antes de desactivarla."})
                await db.execute("UPDATE sucursales SET activa=$2 WHERE nombre=$1", nombre, activa)
            elif action == "guardar_feriado":
                await db.execute("INSERT INTO feriados (fecha, nombre, sucs_abren) VALUES ($1,$2,$3) ON CONFLICT (fecha) DO UPDATE SET nombre=EXCLUDED.nombre, sucs_abren=EXCLUDED.sucs_abren", str(form.get('d1')), str(form.get('d2')), str(form.get('d3')))
            elif action == "borrar_feriado":
                await db.execute("DELETE FROM feriados WHERE fecha=$1", str(form.get('d1')))
            elif action == "editar_franco":
                await db.execute("UPDATE mediofrancos SET fecha=$1, turno=$2 WHERE id=$3", str(form.get('d2')), str(form.get('d3')), int(form.get('d1')))
            elif action == "borrar_franco":
                await db.execute("DELETE FROM mediofrancos WHERE id=$1", int(form.get('d1')))
            elif action == "guardar_concepto":
                nombre = str(form.get('nombre') or '').strip()
                if not nombre: return JSONResponse(status_code=400, content={"msg": "El concepto necesita un nombre."})
                await db.execute("INSERT INTO tipos_solicitud (nombre, tipo, requiere_foto, descuenta_dias, horas_por_dia, requiere_cierre, remoto) VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (nombre) DO UPDATE SET remoto=EXCLUDED.remoto, tipo=EXCLUDED.tipo, requiere_foto=EXCLUDED.requiere_foto, descuenta_dias=EXCLUDED.descuenta_dias, horas_por_dia=EXCLUDED.horas_por_dia, requiere_cierre=EXCLUDED.requiere_cierre", nombre, str(form.get('tipo')), int(form.get('foto')), int(form.get('desc')), float(form.get('horas')), int(form.get('cierre') or 0), 1 if str(form.get('remoto')) == '1' and str(form.get('tipo')) == 'DIAS' else 0)
            elif action == "borrar_concepto":
                await db.execute("DELETE FROM tipos_solicitud WHERE nombre=$1", str(form.get('nombre')))
            elif action == "guardar_config":
                # Conformidad de vacaciones (2.19.0): si el formulario no la trae (panel viejo en cache) queda como estaba.
                # El texto vacio vuelve al inicial.
                conf_vac = int(form.get('conf_vac')) if form.get('conf_vac') is not None else None
                conf_txt = (str(form.get('conf_txt')).strip()[:3000] or CONFORMIDAD_TEXTO) if form.get('conf_txt') is not None else None
                # Horas extra (2.20.0): igual, si el formulario no las trae quedan como estaban.
                h_extra = int(form.get('h_extra')) if form.get('h_extra') is not None else None
                extra_min = max(0, int(form.get('extra_min'))) if form.get('extra_min') is not None else None
                await db.execute("UPDATE configuracion SET empresa_nombre=$1, color_primario=$2, distancia_gps=$3, tolerancia_tarde=$4, anti_rebote_min=$5, vac_anticipo_dias=$6, intentos_login=$7, jornada_minima_hs=$8, franco_manana_ingreso=$9, franco_tarde_salida=$10, gps_estricto=$11, encargados_aprueban=$12, pw_prefijo=$13, pw_sufijo=$14, vacaciones_base=$15, conformidad_vac=COALESCE($16::int, conformidad_vac), conformidad_vac_texto=COALESCE($17::text, conformidad_vac_texto), horas_extra=COALESCE($18::int, horas_extra), extra_minimo_min=COALESCE($19::int, extra_minimo_min) WHERE id=1", str(form.get('empresa')), str(form.get('color')), float(form.get('gps')), int(form.get('tol')), int(form.get('anti')), int(form.get('vac_ant')), int(form.get('intentos')), float(form.get('jornada')), str(form.get('f_manana')), str(form.get('f_tarde')), int(form.get('gps_est')), int(form.get('enc_aprueba')), str(form.get('pw_pre')), str(form.get('pw_suf')), int(form.get('vac_base')), conf_vac, conf_txt, h_extra, extra_min)

            elif action == "guardar_logo":
                logo = form.get("logo")
                if logo and hasattr(logo, 'filename') and logo.filename:
                    raw = await logo.read(5 * 1024 * 1024)
                    ext = check_magic_bytes(raw)
                    if ext in ['png', 'jpg']:
                        with open(os.path.join("uploads", "favicon.png"), "wb") as f: f.write(raw)
                        return {"msg": "Logo corporativo actualizado de manera correcta."}
                return JSONResponse(status_code=400, content={"msg": "Archivo no admitido."})

            elif action == "importar_csv":
                archivo = form.get("archivo_csv")
                if not archivo or not hasattr(archivo, 'filename'): return JSONResponse(status_code=400, content={"msg": "Archivo requerido."})
                raw = await archivo.read(2 * 1024 * 1024)
                try:
                    cfg = await db.fetchrow("SELECT vacaciones_base FROM configuracion WHERE id=1")
                    v_base = cfg['vacaciones_base'] if cfg and cfg['vacaciones_base'] else 14

                    text = raw.decode('utf-8-sig')
                    reader = csv.DictReader(io.StringIO(text), delimiter=';')
                    nuevos, actualizados, credenciales = 0, 0, []
                    async with db.transaction():
                        for i, row in enumerate(reader, start=2):
                            if 'dni' not in row or 'nombre' not in row: raise CSVInvalido(f"Fila {i}: Falta DNI o Nombre.")
                            dni = str(row['dni']).strip()
                            if not dni: continue
                            existe = await db.fetchval("SELECT 1 FROM usuarios WHERE dni=$1", dni)
                            if existe:
                                # No se toca la clave ni req_cambio de usuarios existentes: solo datos.
                                await db.execute("UPDATE usuarios SET nombre=$2, rol=$3, sucursal=$4, hora_entrada=$5, hora_salida=$6, dias_vacaciones=$7, activo=1, fecha_baja=NULL WHERE dni=$1", dni, row['nombre'].strip(), int(row.get('rol', 2)), row.get('sucursal','').strip(), row.get('hora_entrada','09:00'), row.get('hora_salida','18:00'), int(row.get('dias_vacaciones', v_base)))
                                actualizados += 1
                            else:
                                temp_pw = gen_temp_pw()
                                hashed = await asyncio.to_thread(hash_pw, temp_pw)
                                await db.execute("INSERT INTO usuarios (dni,nombre,rol,sucursal,hora_entrada,hora_salida,password,activo,dias_vacaciones,req_cambio,fecha_baja) VALUES ($1,$2,$3,$4,$5,$6,$7,1,$8,1,NULL)", dni, row['nombre'].strip(), int(row.get('rol', 2)), row.get('sucursal','').strip(), row.get('hora_entrada','09:00'), row.get('hora_salida','18:00'), hashed, int(row.get('dias_vacaciones', v_base)))
                                credenciales.append({"dni": dni, "clave": temp_pw})
                                nuevos += 1
                    return {"msg": f"Importación completada: {nuevos} nuevos, {actualizados} actualizados. Las claves provisorias se muestran una sola vez.", "credenciales": credenciales}
                except CSVInvalido as e:
                    # Mensaje armado por la validacion de arriba (sin detalles internos).
                    return JSONResponse(status_code=400, content={"msg": str(e)})
                except (UnicodeDecodeError, ValueError, KeyError) as e:
                    logger.warning("Importacion de CSV rechazada: %r", e)
                    return JSONResponse(status_code=400, content={"msg": "No se pudo leer el CSV: revisar que sea UTF-8, separado por punto y coma, con las columnas esperadas y valores numericos validos."})

        if action == "guardar_convocados":
            fecha = form.get('d2')
            suc_target = form.get('d3')
            dnis_str = form.get('d1')
            dnis = dnis_str.split(',') if dnis_str else []
            if adm['rol'] == 1: suc_target = adm['sucursal']
            # El encargado convoca hasta las 18:00 del dia anterior; el administrador puede corregir despues (el reporte lo usa).
            limite = datetime.strptime(fecha, "%Y-%m-%d").replace(hour=18, minute=0, second=0) - timedelta(days=1)
            if adm['rol'] == 1 and datetime.now() > limite: return JSONResponse(status_code=400, content={"msg": "Tiempo límite operativo excedido."})

            valid_dnis = []
            for d in dnis:
                if not d: continue
                tgt = await db.fetchrow("SELECT sucursal FROM usuarios WHERE dni=$1", str(d))
                if tgt and tgt['sucursal'] == suc_target: valid_dnis.append(d)

            async with db.transaction():
                await db.execute("DELETE FROM feriados_convocados WHERE fecha=$1 AND dni IN (SELECT dni FROM usuarios WHERE sucursal=$2)", str(fecha), str(suc_target))
                for d in valid_dnis:
                    await db.execute("INSERT INTO feriados_convocados (dni, fecha) VALUES ($1,$2) ON CONFLICT DO NOTHING", str(d), str(fecha))

        elif action == "crear_user":
            if adm['rol'] != 0: return JSONResponse(status_code=403, content={"msg": "Acceso denegado."})
            cfg = await db.fetchrow("SELECT vacaciones_base FROM configuracion WHERE id=1")
            v_base = cfg['vacaciones_base'] if cfg and cfg['vacaciones_base'] else 14

            d1, d2, d3, d4, d5, d6 = form.get('d1').strip(), form.get('d2'), int(form.get('d3','2')), form.get('d4'), form.get('d5'), form.get('d6')
            d9 = int(form.get('d9', v_base))
            try: dias = norm_dias(form.get('dias')) or DIAS_LAB_DEFECTO
            except ValueError as ex: return JSONResponse(status_code=400, content={"msg": str(ex)})

            temp_pw = gen_temp_pw()
            hashed = await asyncio.to_thread(hash_pw, temp_pw)
            res = await db.execute("INSERT INTO usuarios (dni,nombre,rol,sucursal,hora_entrada,hora_salida,password,activo,dias_vacaciones,req_cambio,dias_laborables) VALUES ($1,$2,$3,$4,$5,$6,$7,1,$8,1,$9) ON CONFLICT (dni) DO NOTHING", str(d1), str(d2), int(d3), str(d4), str(d5), str(d6), hashed, int(d9), dias)
            if res == "INSERT 0 0":
                return JSONResponse(status_code=400, content={"msg": "Ya existe un usuario con ese DNI."})
            if form.get('extra_libre') is not None:
                await db.execute("UPDATE usuarios SET extra_libre=$1 WHERE dni=$2", 1 if str(form.get('extra_libre')) == '1' else 0, str(d1))
            if form.get('dias_remoto') is not None:
                await db.execute("UPDATE usuarios SET dias_remoto=$1 WHERE dni=$2", norm_remoto(form.get('dias_remoto')), str(d1))
            return {"msg": f"Registro creado. Credencial provisoria (mostrar una sola vez): {temp_pw}"}

        elif action == "editar_user":
            d1, d2, d3, d4, d5, d6, d8, d9 = form.get('d1').strip(), form.get('d2'), int(form.get('d3','2')), form.get('d4'), form.get('d5'), form.get('d6'), int(form.get('d8','1')), int(form.get('d9','14'))
            d_new = str(form.get('d_new', d1)).strip()
            # Dias laborables: None (no vino en el formulario) deja los que tenia.
            try: dias = norm_dias(form.get('dias'))
            except ValueError as ex: return JSONResponse(status_code=400, content={"msg": str(ex)})
            if adm['rol'] == 1:
                # Un encargado solo edita empleados (rol 2) de su sucursal y no puede:
                # asignar rol admin/encargado, mover de sucursal, ni renombrar el DNI. Asi no
                # puede escalar privilegios ni editarse a si mismo el rol (es rol 1, no rol 2).
                tgt = await db.fetchrow("SELECT sucursal, rol FROM usuarios WHERE dni=$1", str(d1))
                if not tgt or tgt['sucursal'] != adm['sucursal']:
                    return JSONResponse(status_code=403, content={"msg": "Usuario no correspondiente a la jurisdicción."})
                if tgt['rol'] in (0, 1):
                    return JSONResponse(status_code=403, content={"msg": "No puede editar administradores ni encargados."})
                d3 = 2
                d4 = adm['sucursal']
                d_new = str(d1)
            calle, altura, depto, cp, mail, tel = form.get('calle',''), form.get('altura',''), form.get('depto',''), form.get('cp',''), form.get('mail',''), form.get('tel','')
            mapa_file = form.get("mapa")
            filename_mapa = None

            curr_u = await db.fetchrow("SELECT activo, fecha_baja FROM usuarios WHERE dni=$1", str(d1))
            f_baja = curr_u['fecha_baja'] if curr_u else None

            # Fecha de baja: la del formulario si viene (permite corregirla), si no la del dia al desactivar.
            f_baja_form = (form.get('fecha_baja') or '').strip()
            if d8 == 1:
                f_baja = None
            elif f_baja_form:
                try: datetime.strptime(f_baja_form, "%Y-%m-%d")
                except ValueError: return JSONResponse(status_code=400, content={"msg": "Fecha de baja inválida."})
                f_baja = f_baja_form
            elif not f_baja:
                f_baja = datetime.now().strftime("%Y-%m-%d")

            if mapa_file and hasattr(mapa_file, 'filename') and mapa_file.filename:
                raw = await mapa_file.read(5 * 1024 * 1024 + 1)
                ext = check_magic_bytes(raw)
                if ext:
                    filename_mapa = f"map_{uuid.uuid4().hex}.{ext}"
                    with open(os.path.join("uploads", filename_mapa), "wb") as f: f.write(raw)

            if filename_mapa:
                await db.execute("UPDATE usuarios SET dni=$1, nombre=$2, rol=$3, sucursal=$4, hora_entrada=$5, hora_salida=$6, activo=$7, dias_vacaciones=$8, calle=$9, altura=$10, depto=$11, cp=$12, mail=$13, telefono=$14, mapa=$15, fecha_baja=$17, dias_laborables=COALESCE($18, dias_laborables) WHERE dni=$16", d_new, str(d2), int(d3), str(d4), str(d5), str(d6), d8, int(d9), str(calle), str(altura), str(depto), str(cp), str(mail), str(tel), filename_mapa, str(d1), f_baja, dias)
            else:
                await db.execute("UPDATE usuarios SET dni=$1, nombre=$2, rol=$3, sucursal=$4, hora_entrada=$5, hora_salida=$6, activo=$7, dias_vacaciones=$8, calle=$9, altura=$10, depto=$11, cp=$12, mail=$13, telefono=$14, fecha_baja=$16, dias_laborables=COALESCE($17, dias_laborables) WHERE dni=$15", d_new, str(d2), int(d3), str(d4), str(d5), str(d6), d8, int(d9), str(calle), str(altura), str(depto), str(cp), str(mail), str(tel), str(d1), f_baja, dias)

            # Horas extra por su cuenta (2.21.0): lo decide el administrador; si el formulario no lo trae queda como estaba.
            if form.get('extra_libre') is not None and adm['rol'] == 0:
                await db.execute("UPDATE usuarios SET extra_libre=$1 WHERE dni=$2", 1 if str(form.get('extra_libre')) == '1' else 0, d_new)
            # Dias fijos de home office (2.22.0): igual, solo el administrador.
            if form.get('dias_remoto') is not None and adm['rol'] == 0:
                await db.execute("UPDATE usuarios SET dias_remoto=$1 WHERE dni=$2", norm_remoto(form.get('dias_remoto')), d_new)

        elif action == "reset_pass":
            dni_target = form.get('d1').strip()
            if adm['rol'] == 1:
                tgt = await db.fetchrow("SELECT sucursal FROM usuarios WHERE dni=$1", dni_target)
                if not tgt or tgt['sucursal'] != adm['sucursal']: return JSONResponse(status_code=403, content={"msg": "Jurisdicción denegada."})

            temp_pw = gen_temp_pw()
            hashed = await asyncio.to_thread(hash_pw, temp_pw)
            await db.execute("UPDATE usuarios SET password=$1, req_cambio=1, intentos=0, bloqueado_hasta=NULL WHERE dni=$2", hashed, dni_target)
            # Cierra todas las sesiones abiertas del usuario reseteado.
            await sessions.revoke_all_sessions_for_user(DB.pool, dni_target)
            return {"msg": f"Clave reseteada. Nueva credencial (mostrar una sola vez): {temp_pw}"}

        elif action == "quitar_mfa":
            # 2.18.0: quien perdio el celular y los codigos de recuperacion. Solo el administrador.
            if adm['rol'] != 0: return JSONResponse(status_code=403, content={"msg": "Acceso denegado."})
            dni_target = form.get('d1').strip()
            await db.execute("UPDATE usuarios SET mfa_secret=NULL, mfa_last_step=NULL, mfa_recovery=NULL WHERE dni=$1", dni_target)
            await sessions.revoke_all_sessions_for_user(DB.pool, dni_target)
            logger.info("MFA quitado por el administrador %s al DNI %s", adm['dni'], dni_target)
            return {"msg": "Verificación en dos pasos desactivada. La persona entra solo con su clave y puede volver a activarla."}

        elif action == "desbloquear_user":
            if adm['rol'] != 0: return JSONResponse(status_code=403, content={"msg": "Acceso denegado."})
            dni_target = form.get('d1').strip()
            await db.execute("UPDATE usuarios SET intentos=0, bloqueado_hasta=NULL WHERE dni=$1", dni_target)
            return {"msg": "ok"}

        elif action == "salida_manual":
            fich_id = int(form.get('d1'))
            d2 = form.get('d2')
            if not re.match(r'^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]$', d2): return JSONResponse(status_code=400, content={"msg": "Formato de hora incorrecto."})

            fich = await db.fetchrow("SELECT dni FROM fichajes WHERE id=$1", fich_id)
            if not fich: return JSONResponse(status_code=404, content={"msg": "Registro inexistente."})

            if adm['rol'] == 1:
                tgt = await db.fetchrow("SELECT sucursal FROM usuarios WHERE dni=$1", fich['dni'])
                if not tgt or tgt['sucursal'] != adm['sucursal']: return JSONResponse(status_code=403, content={"msg": "Empleado fuera de jurisdicción."})

            await db.execute("UPDATE fichajes SET salida_manual=$1, motivo_salida=$2 WHERE id=$3", str(d2), str(form.get('d3')), fich_id)
            await recalcular_extra(db, fich_id)

        elif action == "extra_estado":
            # Aprobar o rechazar las horas extra de una jornada (2.20.0). El encargado, solo las de su sucursal y nunca las propias.
            fich_id, estado = int(form.get('d1')), str(form.get('d2'))
            if estado not in ('APROBADA', 'RECHAZADA'): return JSONResponse(status_code=400, content={"msg": "Estado inválido."})
            fich = await db.fetchrow("SELECT f.dni, f.minutos_extra, u.sucursal FROM fichajes f JOIN usuarios u ON u.dni=f.dni WHERE f.id=$1", fich_id)
            if not fich or not fich['minutos_extra']: return JSONResponse(status_code=404, content={"msg": "Esa jornada no tiene horas extra."})
            if adm['rol'] == 1 and (fich['sucursal'] != adm['sucursal'] or fich['dni'] == adm['dni']):
                return JSONResponse(status_code=403, content={"msg": "No podés decidir estas horas extra."})
            await db.execute("UPDATE fichajes SET extra_estado=$1, extra_por=$2 WHERE id=$3", estado, f"{adm['nombre']} · {datetime.now().strftime('%Y-%m-%d %H:%M')}", fich_id)

        elif action == "pedir_extra":
            # Pedido de horas extra a un empleado (2.21.0): dia, cantidad y motivo. Solo el administrador.
            # El empleado lo acepta o no desde la app; lo aceptado y trabajado queda aprobado solo, hasta el tope pedido.
            if adm['rol'] != 0: return JSONResponse(status_code=403, content={"msg": "Solo el administrador pide horas extra."})
            dni_t, fecha, motivo = str(form.get('d1') or '').strip(), str(form.get('d2') or ''), str(form.get('d4') or '').strip()[:300]
            try:
                mins = int(form.get('d3'))
                datetime.strptime(fecha, "%Y-%m-%d")
            except (TypeError, ValueError):
                return JSONResponse(status_code=400, content={"msg": "Fecha o cantidad inválida."})
            if not 1 <= mins <= 720: return JSONResponse(status_code=400, content={"msg": "La cantidad va de 1 minuto a 12 horas."})
            if not await db.fetchval("SELECT horas_extra FROM configuracion WHERE id=1"):
                return JSONResponse(status_code=400, content={"msg": "Primero activá Contar Horas Extra en Ajustes del Sistema."})
            tgt = await db.fetchrow("SELECT activo, extra_libre FROM usuarios WHERE dni=$1", dni_t)
            if not tgt or tgt['activo'] != 1: return JSONResponse(status_code=404, content={"msg": "Empleado inexistente o inactivo."})
            if tgt['extra_libre']: return JSONResponse(status_code=400, content={"msg": "Ese empleado hace horas extra por su cuenta: no necesita pedido."})
            res = await db.execute("INSERT INTO pedidos_extra (dni, fecha, minutos, motivo, pedido_por, pedido_en) VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT (dni, fecha) DO NOTHING",
                                   dni_t, fecha, mins, motivo, str(adm['nombre']), datetime.now().strftime("%Y-%m-%d %H:%M"))
            if res == "INSERT 0 0": return JSONResponse(status_code=400, content={"msg": "Ya hay un pedido para ese día. Borralo para hacer otro."})

        elif action == "borrar_pedido_extra":
            if adm['rol'] != 0: return JSONResponse(status_code=403, content={"msg": "Solo el administrador borra pedidos de horas extra."})
            # 2.21.1: un pedido aceptado y ya trabajado no se borra (son horas que el empleado hizo y quedaron aprobadas).
            res = await db.execute("DELETE FROM pedidos_extra p WHERE p.id=$1 AND NOT (p.estado='ACEPTADO' AND EXISTS (SELECT 1 FROM fichajes f WHERE f.dni=p.dni AND f.fecha_hora LIKE p.fecha || '%' AND f.minutos_extra > 0))", int(form.get('d1')))
            if res == "DELETE 0":
                if await db.fetchval("SELECT 1 FROM pedidos_extra WHERE id=$1", int(form.get('d1'))):
                    return JSONResponse(status_code=400, content={"msg": "Ese pedido ya fue trabajado: no se puede borrar."})
                return JSONResponse(status_code=404, content={"msg": "Pedido inexistente."})

        elif action == "corregir_entrada":
            fich_id = int(form.get('d1'))
            nueva_hora = form.get('d2')
            justificante = form.get('d3')
            if not re.match(r'^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]$', nueva_hora) or not justificante or str(justificante).strip() == "":
                return JSONResponse(status_code=400, content={"msg": "Información requerida faltante."})

            fich = await db.fetchrow("SELECT dni, fecha_hora FROM fichajes WHERE id=$1", fich_id)
            if not fich: return JSONResponse(status_code=404, content={"msg": "Registro inexistente."})

            if adm['rol'] == 1:
                tgt = await db.fetchrow("SELECT sucursal FROM usuarios WHERE dni=$1", fich['dni'])
                if not tgt or tgt['sucursal'] != adm['sucursal']: return JSONResponse(status_code=403, content={"msg": "Fuera de jurisdicción."})

            fecha_base = fich['fecha_hora'].split(' ')[0]
            nueva_fecha_hora = f"{fecha_base} {nueva_hora}:00"
            usr = await db.fetchrow("SELECT hora_entrada FROM usuarios WHERE dni=$1", fich['dni'])
            cfg = await db.fetchrow("SELECT tolerancia_tarde, franco_manana_ingreso FROM configuracion WHERE id=1")

            franco_corr = await db.fetchrow("SELECT turno FROM mediofrancos WHERE dni=$1 AND fecha=$2", fich['dni'], fecha_base)

            tol = cfg['tolerancia_tarde'] if cfg else 10
            h_ent_str = usr['hora_entrada'] if usr else "09:00"
            t_limite = datetime.strptime(h_ent_str, "%H:%M") + timedelta(minutes=tol)
            t_nueva = datetime.strptime(nueva_hora, "%H:%M")

            if franco_corr:
                tarde = 0
            else:
                tarde = 1 if t_nueva > t_limite else 0

            mins_tarde = minutos_tarde(nueva_hora, h_ent_str) if tarde else 0
            await db.execute("UPDATE fichajes SET fecha_hora=$1, tarde=$2, motivo_entrada=$3, minutos_tarde=$5 WHERE id=$4", nueva_fecha_hora, tarde, justificante.strip(), fich_id, mins_tarde)
            await recalcular_extra(db, fich_id)

        elif action == "asignar_franco":
            d1_raw = form.get('d1')
            d1 = d1_raw.split(' - ')[-1].strip() if ' - ' in d1_raw else d1_raw.strip()

            d2, d3 = form.get('d2'), form.get('d3')
            f_dt = datetime.strptime(d2, "%Y-%m-%d")
            dias_para_restar = f_dt.weekday() + 2
            limite = (f_dt - timedelta(days=dias_para_restar)).replace(hour=12, minute=0, second=0)
            if adm['rol'] == 1 and datetime.now() > limite: return JSONResponse(status_code=400, content={"msg": "El límite de tiempo para esta acción ha expirado."})

            tgt = await db.fetchrow("SELECT sucursal FROM usuarios WHERE dni=$1", str(d1))
            if tgt and (adm['rol'] == 0 or tgt['sucursal'] == adm['sucursal']):
                await db.execute("INSERT INTO mediofrancos (dni, fecha, turno, asignado_por) VALUES ($1,$2,$3,$4)", str(d1), str(d2), str(d3), str(adm['nombre']))
            else: return JSONResponse(status_code=400, content={"msg": "La asignación no es válida."})

        elif action == "estado_solicitud":
            cfg = await db.fetchrow("SELECT encargados_aprueban FROM configuracion WHERE id=1")
            puede_aprobar = True if adm['rol'] == 0 else (cfg and cfg['encargados_aprueban'] == 1)

            if not puede_aprobar:
                return JSONResponse(status_code=403, content={"msg": "Permisos insuficientes para esta operación."})

            d1, d2, d3, d4 = form.get('d1'), form.get('d2'), form.get('d3'), form.get('d4')
            sol = await db.fetchrow("SELECT s.dni, s.concepto, s.horas, s.estado, s.fecha_ausencia, s.fecha_fin, ts.tipo, ts.descuenta_dias, ts.horas_por_dia FROM solicitudes s JOIN tipos_solicitud ts ON s.concepto=ts.nombre WHERE s.id=$1", int(d1))
            if sol:
                async with db.transaction():
                    if sol['tipo'] == 'DIAS' and d2 == 'APROBADA':
                        try:
                            n_in = datetime.strptime(d3, "%Y-%m-%d") if d3 else datetime.strptime(sol['fecha_ausencia'], "%Y-%m-%d")
                            n_fi = datetime.strptime(d4, "%Y-%m-%d") if d4 else datetime.strptime(sol['fecha_fin'], "%Y-%m-%d")
                            if n_fi < n_in: return JSONResponse(status_code=400, content={"msg": "Inconsistencia en las fechas proporcionadas."})
                            n_d = (n_fi - n_in).days + 1
                            if sol['descuenta_dias'] == 1 and sol['estado'] != 'APROBADA':
                                await db.execute("UPDATE usuarios SET dias_vacaciones = dias_vacaciones - $1 WHERE dni=$2", int(n_d), sol['dni'])
                            # Cambiar fechas o estado deja sin efecto la conformidad firmada (2.19.0): hay que firmar de nuevo.
                            await db.execute("UPDATE solicitudes SET estado=$1, fecha_ausencia=$2, fecha_fin=$3, horas=$4, conformidad_en='', conformidad_ip='', conformidad_texto='' WHERE id=$5", str(d2), n_in.strftime("%Y-%m-%d"), n_fi.strftime("%Y-%m-%d"), float(n_d * float(sol['horas_por_dia'] if sol['horas_por_dia']>0 else 1)), int(d1))
                        except ValueError: return JSONResponse(status_code=400, content={"msg": "Formato de fecha no válido."})
                    else:
                        if sol['descuenta_dias'] == 1 and sol['estado'] == 'APROBADA' and d2 != 'APROBADA':
                            await db.execute("UPDATE usuarios SET dias_vacaciones = dias_vacaciones + $1 WHERE dni=$2", int(sol['horas']), sol['dni'])
                        await db.execute("UPDATE solicitudes SET estado=$1, conformidad_en='', conformidad_ip='', conformidad_texto='' WHERE id=$2", str(d2), int(d1))
    return {"msg": "ok"}


DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
DIAS_LAB_DEFECTO = "0,1,2,3,4,5"   # lunes a sabado (weekday() de Python: 0=lunes)


def norm_dias(v) -> str | None:
    """Dias laborables del formulario ('0,1,4') normalizados. None si el campo no vino; ValueError si es invalido."""
    if v is None: return None
    partes = [p.strip() for p in str(v).split(',') if p.strip()]
    if not partes or any(p not in "0123456" or len(p) != 1 for p in partes):
        raise ValueError("Elegí al menos un día laborable.")
    return ",".join(sorted(set(partes)))


def norm_remoto(v) -> str:
    """Dias fijos de home office del formulario ('1,3'); vacio = ninguno. Lo que no es un dia se descarta."""
    return ",".join(sorted({p.strip() for p in str(v).split(',')} & set("0123456")))


def es_laborable(e: dict, curr) -> bool:
    return str(curr.weekday()) in (e.get('dias_laborables') or DIAS_LAB_DEFECTO).split(',')


async def recalcular_extra(db, fich_id: int) -> int:
    """Calcula y guarda los minutos extra de un fichaje que ya tiene salida (2.20.0). Lo llaman el fichaje de salida,
    la salida forzada y la correccion de entrada. Si la cuenta cambia, vuelve a quedar pendiente de aprobacion.
    Usa el horario del legajo de ese momento: lo guardado no se mueve si despues cambia el horario."""
    cfg = await db.fetchrow("SELECT horas_extra, extra_minimo_min, franco_manana_ingreso, franco_tarde_salida FROM configuracion WHERE id=1")
    f = await db.fetchrow("SELECT f.dni, f.fecha_hora, f.salida_manual, f.minutos_extra, u.hora_entrada, u.hora_salida, u.dias_laborables, u.extra_libre FROM fichajes f JOIN usuarios u ON u.dni=f.dni WHERE f.id=$1", fich_id)
    if not cfg or not cfg['horas_extra'] or not f or not f['salida_manual']: return 0
    fecha = f['fecha_hora'][:10]
    franco = await db.fetchval("SELECT turno FROM mediofrancos WHERE dni=$1 AND fecha=$2", f['dni'], fecha)
    h_ent = cfg['franco_manana_ingreso'] if franco == 'MAÑANA' else f['hora_entrada']
    h_sal = cfg['franco_tarde_salida'] if franco == 'TARDE' else f['hora_salida']
    todo = bool(await db.fetchval("SELECT 1 FROM feriados WHERE fecha=$1", fecha)) or not es_laborable(dict(f), datetime.strptime(fecha, "%Y-%m-%d"))
    minimo, estado, por, tope = cfg['extra_minimo_min'] or 0, 'PENDIENTE', '', None
    if not f['extra_libre']:
        # 2.21.0: sin la casilla del legajo solo cuenta lo que la empresa pidio y el empleado acepto. Queda aprobado
        # solo, hasta el tope pedido y sin minimo (lo pedido vale aunque sea poco).
        ped = await db.fetchrow("SELECT minutos, pedido_por, respondido_en FROM pedidos_extra WHERE dni=$1 AND fecha=$2 AND estado='ACEPTADO'", f['dni'], fecha)
        if not ped: tope = 0
        else: tope, minimo, estado, por = ped['minutos'], 0, 'APROBADA', f"Pedido de {ped['pedido_por']} · aceptado {ped['respondido_en']}"
    try: mins = minutos_extra(f['fecha_hora'][11:16], f['salida_manual'], h_ent or '09:00', h_sal or '18:00', minimo, todo)
    except ValueError: mins = 0   # horario mal cargado en el legajo: no frena el fichaje
    if tope is not None: mins = min(mins, tope)
    if mins != (f['minutos_extra'] or 0):
        await db.execute("UPDATE fichajes SET minutos_extra=$1, extra_estado=$2, extra_por=$3 WHERE id=$4", mins, estado if mins else '', por if mins else '', fich_id)
    return mins


async def recalcular_extra_dia(db, dni: str, fecha: str) -> None:
    """Rehace la cuenta de la jornada de ese dia, si existe: al aceptar o borrar un pedido despues de haber fichado."""
    fid = await db.fetchval("SELECT id FROM fichajes WHERE dni=$1 AND fecha_hora LIKE $2 ORDER BY id DESC LIMIT 1", dni, f"{fecha}%")
    if fid: await recalcular_extra(db, fid)


async def calcular_asistencia(d_desde: str, d_hasta: str, suc: str = "", dni: str = "") -> list[dict]:
    """Empleados del rango con sus jornadas evaluadas con las reglas de la liquidacion. La usan el CSV del panel
    y la API v1. Inactivos: solo si su fecha de baja cae en el rango, y hasta esa fecha."""
    desde = datetime.strptime(d_desde, "%Y-%m-%d")
    hasta = datetime.strptime(d_hasta, "%Y-%m-%d")
    async with get_db() as db:
        p = []
        q = "SELECT * FROM usuarios WHERE 1=1"
        if suc:
            p.append(suc)
            q += f" AND sucursal=${len(p)}"
        if dni:
            p.append(dni)
            q += f" AND dni=${len(p)}"

        q += " ORDER BY nombre, dni"
        empleados_raw = [dict(r) for r in await db.fetch(q, *p)]
        empleados = []

        # Filtro de inclusión inteligente basado en fecha de corte
        for e in empleados_raw:
            if e['activo'] == 1:
                empleados.append(e)
            elif e['fecha_baja'] and e['fecha_baja'] >= d_desde:
                empleados.append(e)

        sucs_db = {row['nombre']: dict(row) for row in await db.fetch("SELECT * FROM sucursales")}

        fich_map = {}
        for r in await db.fetch("SELECT * FROM fichajes WHERE fecha_hora BETWEEN $1 AND $2", d_desde, d_hasta+' 23:59:59'):
            fich_map.setdefault(r['dni'], {})[r['fecha_hora'][:10]] = dict(r)

        fran_map = {(r['dni'], r['fecha']): r['turno'] for r in await db.fetch("SELECT dni, fecha, turno FROM mediofrancos WHERE fecha BETWEEN $1 AND $2", d_desde, d_hasta)}
        fer_map = {r['fecha']: r['sucs_abren'] for r in await db.fetch("SELECT fecha, sucs_abren FROM feriados WHERE fecha BETWEEN $1 AND $2", d_desde, d_hasta)}
        convocados_set = {(r['dni'], r['fecha']) for r in await db.fetch("SELECT dni, fecha FROM feriados_convocados WHERE fecha BETWEEN $1 AND $2", d_desde, d_hasta)}
        multidias_db = [dict(r) for r in await db.fetch("SELECT s.dni, s.concepto, s.fecha_ausencia, s.fecha_fin, ts.descuenta_dias, ts.horas_por_dia FROM solicitudes s JOIN tipos_solicitud ts ON s.concepto=ts.nombre WHERE ts.tipo='DIAS' AND COALESCE(ts.remoto,0)=0 AND s.estado='APROBADA'")]

    def evaluar_dia(e, curr):
        # Una jornada de un empleado, con las reglas de la liquidacion. None: dia posterior a la baja (no se informa).
        f_str = curr.strftime("%Y-%m-%d")
        if e['activo'] == 0 and e['fecha_baja'] and f_str > e['fecha_baja']:
            return None
        d = {"fecha": f_str, "estado": "", "ingreso": "", "salida": "", "salida_estimada": False, "horas": 0,
             "tarde": False, "minutos_tarde": 0, "minutos_extra": 0, "extra_estado": "", "falta": False, "vacacion": False, "trabajado": False, "franco": "", "motivo_entrada": "", "motivo_salida": ""}
        fer_abren = fer_map.get(f_str)
        es_feriado_abierto = fer_abren is not None and sucursal_abre(fer_abren, e['sucursal'])
        permiso_multidia = next((v for v in multidias_db if v['dni'] == e['dni'] and v['fecha_ausencia'] <= f_str <= v['fecha_fin']), None)
        fich = fich_map.get(e['dni'], {}).get(f_str)
        if fich:
            d["ingreso"] = fich['fecha_hora'][11:16]
            d["salida"] = fich['salida_manual'] or ""
            d["motivo_entrada"] = fich.get('motivo_entrada') or ""
            d["motivo_salida"] = fich.get('motivo_salida') or ""
            # Horas extra: los minutos son los detectados; solo las APROBADA suman en el resumen.
            d["minutos_extra"] = int(fich.get('minutos_extra') or 0)
            d["extra_estado"] = fich.get('extra_estado') or ""

        laborable = es_laborable(e, curr)
        if curr.weekday() == 6 and not laborable:
            d["estado"] = "Domingo"
        elif not laborable and not fich:
            # Dia que el empleado no trabaja: no es falta ni consume licencia. Si igual ficho, cuenta como trabajado.
            d["estado"] = "No laborable"
        elif permiso_multidia:
            d["estado"] = permiso_multidia['concepto']
            if permiso_multidia['descuenta_dias'] == 1: d["vacacion"] = True
            if permiso_multidia['horas_por_dia'] > 0: d["horas"] = permiso_multidia['horas_por_dia']
        elif fich:
            d["trabajado"] = True
            d["estado"] = "Trabajado (feriado)" if fer_abren is not None else "Trabajado (home office)" if fich.get('remoto') else "Trabajado"
            franco = fran_map.get((e['dni'], f_str))
            d["franco"] = franco or ""
            if fich['tarde'] and not franco:
                d["tarde"] = True
                d["minutos_tarde"] = int(fich.get('minutos_tarde') or 0)

            h_in = datetime.strptime(fich['fecha_hora'], "%Y-%m-%d %H:%M:%S").time()
            if fich['salida_manual']: h_out = datetime.strptime(fich['salida_manual'], "%H:%M").time()
            else:
                if es_feriado_abierto:
                    cierre_suc = sucs_db[e['sucursal']]['hora_cierre_feriado']
                    h_out = min(datetime.strptime(cierre_suc, "%H:%M") + timedelta(minutes=30), datetime.strptime(cierre_suc, "%H:%M")).time()
                else:
                    cierre_suc = sucs_db[e['sucursal']]['hora_cierre']
                    h_out_limit = min(datetime.strptime(cierre_suc, "%H:%M") + timedelta(minutes=30), datetime.strptime(e['hora_salida'], "%H:%M"))
                    if franco == 'TARDE': h_out_limit = min(h_out_limit, datetime.strptime("12:00", "%H:%M"))
                    h_out = h_out_limit.time()
                d["salida"] = h_out.strftime("%H:%M"); d["salida_estimada"] = True
            hs = (h_out.hour * 60 + h_out.minute - h_in.hour * 60 - h_in.minute) / 60
            d["horas"] = max(0, hs)
        elif es_feriado_abierto and ((e['dni'], f_str) in convocados_set):
            d["falta"] = True; d["estado"] = "Falta (feriado convocado)"
        elif fer_abren is None:
            d["falta"] = True; d["estado"] = "Falta"
        else:
            d["estado"] = "Feriado"
        return d

    def jornadas(e):
        curr = desde
        while curr <= hasta:
            d = evaluar_dia(e, curr)
            if d is not None: yield d
            curr += timedelta(days=1)


    return [{"dni": e['dni'], "nombre": e['nombre'], "sucursal": e['sucursal'], "jornadas": list(jornadas(e))} for e in empleados]


def resumen_asistencia(emp: dict) -> dict:
    """Totales de un empleado a partir de sus jornadas (la fila del reporte resumido)."""
    r = {"dias_trabajados": 0, "llegadas_tarde": 0, "minutos_tarde": 0, "faltas": 0, "fechas_faltas": [], "horas": 0, "dias_vacaciones": 0, "minutos_extra": 0}   # 0 entero: sin horas el CSV dice 0, no 0.0
    for d in emp["jornadas"]:
        r["horas"] += d["horas"]
        if d["trabajado"]: r["dias_trabajados"] += 1
        if d["tarde"]: r["llegadas_tarde"] += 1; r["minutos_tarde"] += d.get("minutos_tarde", 0)
        if d["vacacion"]: r["dias_vacaciones"] += 1
        if d.get("extra_estado") == "APROBADA": r["minutos_extra"] += d.get("minutos_extra", 0)
        if d["falta"]: r["faltas"] += 1; r["fechas_faltas"].append(d["fecha"])
    r["horas"] = round(r["horas"], 2)
    return r


EXTRA_ESTADOS = {"PENDIENTE": "Pendiente", "APROBADA": "Aprobada", "RECHAZADA": "Rechazada"}


def csv_asistencia(empleados: list[dict], tipo: str) -> str:
    """CSV (;) del reporte resumido o detallado, con las celdas protegidas contra formulas."""
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';', quotechar='"')
    def scsv(v): return "'" + str(v) if str(v).startswith(('=','+','-','@')) else str(v)

    if tipo == "detallado":
        writer.writerow(['DNI', 'Nombre', 'Sucursal', 'Fecha', 'Día', 'Estado', 'Ingreso', 'Salida', 'Salida estimada', 'Horas', 'Llegada Tarde', 'Minutos Tarde', 'Medio Franco', 'Motivo Ingreso', 'Motivo Salida', 'Minutos Extra', 'Horas Extra'])
        for e in empleados:
            for d in e["jornadas"]:
                dia = DIAS_SEMANA[datetime.strptime(d["fecha"], "%Y-%m-%d").weekday()]
                writer.writerow([scsv(e['dni']), scsv(e['nombre']), scsv(e['sucursal']), d["fecha"], dia, scsv(d["estado"]), d["ingreso"], d["salida"],
                                 "Sí" if d["salida_estimada"] else "", round(d["horas"], 2) if d["horas"] else "", "Sí" if d["tarde"] else "", d.get("minutos_tarde", 0) if d["tarde"] else "", d["franco"],
                                 scsv(d["motivo_entrada"]), scsv(d["motivo_salida"]), d.get("minutos_extra") or "", EXTRA_ESTADOS.get(d.get("extra_estado"), "")])
    else:
        writer.writerow(['DNI', 'Nombre', 'Sucursal', 'Días Trabajados', 'Llegadas Tarde', 'Minutos Tarde', 'Tiempo Tarde (h:mm)', 'Cantidad Faltas Totales', 'Fechas de Faltas', 'Horas Totales', 'Días Vacaciones Tomados', 'Minutos Extra Aprobados', 'Horas Extra Aprobadas (h:mm)'])
        for e in empleados:
            r = resumen_asistencia(e)
            faltas_str = " | ".join(r["fechas_faltas"]) if r["fechas_faltas"] else "-"
            mt, mx = r["minutos_tarde"], r["minutos_extra"]
            writer.writerow([scsv(e['dni']), scsv(e['nombre']), scsv(e['sucursal']), r["dias_trabajados"], r["llegadas_tarde"], mt, f"{mt // 60}:{mt % 60:02d}", r["faltas"], scsv(faltas_str), r["horas"], r["dias_vacaciones"], mx, f"{mx // 60}:{mx % 60:02d}"])
    return output.getvalue()


def nombre_reporte(tipo: str, dni: str, empleados: list) -> str:
    nombre = "Reporte_Detallado" if tipo == "detallado" else "Reporte_Consolidated"
    if dni and empleados: nombre += "_" + re.sub(r'[^0-9A-Za-z]', '', str(dni))
    return nombre


def respuesta_csv(contenido: str, nombre: str) -> Response:
    r = Response(content=contenido.encode('utf-8-sig'), media_type="text/csv")
    r.headers["Content-Disposition"] = f'attachment; filename="{nombre}.csv"'
    return r


@router.get("/api/reporte_excel")
async def reporte_excel(request: Request, d_desde: str, d_hasta: str, suc: str="", dni: str="", tipo: str="resumido", adm: dict = Depends(requiere_panel)):
    if tipo not in ("resumido", "detallado"):
        return JSONResponse(status_code=400, content={"msg": "Tipo de reporte no válido."})
    if adm['rol'] == 1:
        suc = adm['sucursal']
    empleados = await calcular_asistencia(d_desde, d_hasta, suc, dni)
    return respuesta_csv(csv_asistencia(empleados, tipo), nombre_reporte(tipo, dni, empleados))
