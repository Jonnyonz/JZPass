# JZPass

Sistema de recursos humanos y control de asistencia: fichaje de entrada y salida con
validación por GPS contra la sucursal, solicitudes del personal (licencias, vacaciones,
permisos) con adjuntos, medio francos, feriados y convocatorias, y un panel para
administradores y encargados con reportes en Excel. Parte de **JZTech Suite**. Software libre,
pensado para correr en una PC de oficina común.

- [Funcionalidades](#funcionalidades)
- [Detalle técnico](#detalle-técnico)
- [Instalación rápida con Docker](#instalación-rápida-con-docker)
- [Instalación nativa (sin Docker)](#instalación-nativa-sin-docker)
- [Acceso desde la red (HTTPS)](#acceso-desde-la-red-https)
- [Configuración](#configuración)
- [Operación](#operación)
- [Regenerar el lockfile](#regenerar-el-lockfile)
- [Cambios](#cambios)
- [Contribuir y licencia](#contribuir-y-licencia)

---

## Funcionalidades

El ingreso es con **DNI (o legajo) y clave**. Hay tres roles (`usuarios.rol`):

| Rol | Valor | Qué puede hacer |
|---|---|---|
| Administrador | `0` | Todo, en todas las sucursales: personal, sucursales, feriados, conceptos de solicitud, configuración, logo, importación de personal por CSV, reportes. |
| Encargado | `1` | Lo mismo pero limitado a **su sucursal**: fichajes, correcciones, medio francos, convocatorias. Puede aprobar solicitudes solo si la configuración lo habilita. |
| Empleado | `2` | Fichar, ver su historial y saldo de vacaciones, crear y cancelar solicitudes. |

**Empleado y encargado** (`/`, app móvil instalable): pestañas Fichaje, Permisos y Legajo; el encargado suma
**Aprobar** (solicitudes pendientes de su sucursal, si en Ajustes está activo "encargados aprueban") y un acceso
al panel; el administrador suma **Agenda** y la pestaña **Admin**, que abre el panel `/panel`. La campana muestra los anuncios con firma de recibido. En el celular se instala desde el menú
del navegador ("Agregar a la pantalla de inicio" / "Instalar app"): abre a pantalla completa y conserva el
cascarón sin red, pero el fichaje y las solicitudes exigen conexión. Tema claro/oscuro.
- **Fichaje con GPS:** el navegador toma la ubicación y el servidor calcula la distancia a la
  sucursal del empleado. Si supera el límite configurado (50 m por defecto), el fichaje se
  rechaza, salvo que el "GPS estricto" esté desactivado o sea un día de home office del empleado
  (días fijos en su legajo, o una solicitud aprobada de un concepto con "Home office: Sí"). Marca las llegadas tarde según la
  tolerancia y guarda los minutos de demora (contados desde la hora de entrada), evita fichajes duplicados (anti-rebote) y no deja fichar la salida antes de la
  jornada mínima. Si la sucursal del empleado está desactivada o no existe, el fichaje se rechaza
  con un aviso para que el administrador lo reasigne.
- **Feriados y convocatorias:** cada feriado indica qué sucursales abren (todas, ninguna o una
  lista). En las que abren nadie está obligado a ir salvo el personal convocado para ese día, que
  se elige al guardar el feriado o desde el día en el calendario; el reporte marca falta solo a
  los convocados que no ficharon. El encargado convoca hasta las 18:00 del día anterior; el
  administrador puede corregir la convocatoria después.
- **Solicitudes** según los conceptos definidos por el admin (certificado opcional u obligatorio,
  algunos descuentan días de vacaciones). Siempre se puede adjuntar un PDF, JPG o PNG de hasta 5 MB.
  Un concepto puede pedir **dos documentos**: el de la solicitud y una constancia de cierre que la
  app reclama (campana, Inicio y Avisos) cuando el permiso terminó. Las vacaciones se piden con un
  aviso previo mínimo configurable.
- **Agenda** (solo administrador): calendario con feriados, vacaciones aprobadas, medios francos y
  convocatorias, y la lista de medios francos propios.

**Panel** (`/panel`, admin y encargado), rediseñado en 2.11.0 según `design_handoff_jzpass_admin`:
navegación lateral por secciones (Operación, Comunicación, Administración), buscador Ctrl+K,
formularios en panel lateral y modo claro/oscuro. Secciones: Inicio (tablero en vivo: presentes,
tardanzas, pendientes, alertas de fichaje, presentismo por sucursal, histograma de llegadas, lo que
requiere atención y los próximos 30 días), Asistencias (En vivo por sucursal y Registros con salida
manual, corrección de entradas y reporte Excel), Solicitudes (bandejas con lista y detalle, aprobar o
rechazar desde el detalle; bandeja "Falta documentación" con los permisos terminados sin constancia de
cierre; los dos documentos visibles en el detalle), Calendario (feriados con casilleros de sucursales,
convocatorias, francos y licencias), Medios Francos, Notificaciones, Empleados (lista con ficha: horas y
tardanzas del mes, legajo, últimos fichajes e "Historial y documentos" con todos los adjuntos),
Sucursales (tarjetas con Editar, Ver personal y Desactivar / Reactivar: una sucursal que cerró se
desactiva y conserva fichajes y reportes; solo se elimina si no tiene empleados ni fichajes),
Personalización y Ajustes del Sistema (parámetros, conceptos con "Documentos: uno o dos", importación
CSV, API).
Todo se calcula en el cliente con los datos de `/api/datos_panel`: el rediseño no agregó endpoints.
El encargado ve solo Inicio, Asistencias, Solicitudes, Calendario, Medios Francos y Empleados de su
sucursal. Reporte consolidado en Excel por rango de fechas y sucursal, resumido o detallado; incluye
a los empleados dados de baja cuyo último día cae dentro del período (hasta su fecha de baja).

**Altas de personal:** al crear un usuario (a mano o por CSV) se genera una clave temporal que
el empleado tiene que cambiar en su primer ingreso.

**Bajas:** al pasar un empleado a Inactivo, el legajo muestra la **fecha de baja** (último día que se
informa en el reporte); si se deja vacía toma la del día y se puede corregir después. Los inactivos no
pueden ingresar y se ven en Personal con "Mostrar inactivos".

---

## Detalle técnico

### Stack

| Componente | Versión |
|---|---|
| Python | 3.11 en la imagen (`python:3.11-slim`); también probado en 3.13 |
| FastAPI / Starlette | 0.143.1 / 1.8.0 |
| Uvicorn | 0.54.0 |
| asyncpg | 0.32.0 (SQL directo, sin ORM) |
| itsdangerous | 2.2.0 (tokens CSRF firmados) |
| slowapi | 0.1.10 (rate limit) |
| PostgreSQL | 15 (imagen `postgres:15-alpine`) |
| [jztech-core](https://github.com/Jonnyonz/jztech-core) | 0.1.6 (librería de seguridad común de JZTech) |

El panel enlaza `/jz/suite.css`, el sistema visual común que sirve `jztech-core` 0.2.0 (`montar_ui`
en `main.py`): tokens claro/oscuro, botones y badges de toda la suite; `dashboard.html` solo tiene lo
propio del panel. Dependencias fijadas con hash: `requirements.in` (directas) → `requirements.txt` (lockfile,
se instala con `pip install --require-hashes`).

### Estructura

```
JZPass/
├── main.py              # App: lifespan, CORS, CSRF, cabeceras, routers, index/panel
├── database.py          # Variables, pool, esquema, sesiones, claves, rate limit, utilidades
├── routers/
│   ├── auth.py          # login, logout, CSRF, cambio de clave, configuración inicial
│   ├── empleado.py      # datos del empleado, fichaje, solicitudes
│   ├── admin.py         # datos del panel, acciones de administración, reporte Excel
│   ├── integraciones.py # claves de API (/api/claves) y API de solo lectura /api/v1
│   └── archivos.py      # descarga de adjuntos
├── index.html           # login + app móvil del personal (PWA)
├── manifest.webmanifest # instalación en el celular; sw.js guarda el cascarón; icono.svg + icono-{180,192,512}.png
├── dashboard.html       # panel de admin/encargado
├── uploads/             # adjuntos y logo (volumen en Docker)
├── install.sh           # instalador con Docker
├── install-native.sh    # instalador sin Docker (Debian/Ubuntu + systemd)
├── tools/jzpass-actualizar  # actualizador de la instalación sin Docker
├── docker-compose.yml, Dockerfile, .dockerignore
├── requirements.in, requirements.txt
```

### Modelo de datos

La app crea el esquema sola al arrancar (y agrega columnas nuevas si faltan):

| Tabla | Contenido |
|---|---|
| `usuarios` | Personal (clave: `dni`): rol, sucursal, horario, saldo de vacaciones, hash de clave, bloqueo, datos de contacto, estado activo/inactivo y fecha de baja |
| `sucursales` | Nombre, coordenadas (para el GPS), horarios (incluidos los de feriado) y `activa` (una sucursal que cerró se desactiva: conserva fichajes y reportes; solo se borra si no tiene empleados ni fichajes) |
| `fichajes` | Entradas y salidas con ubicación, distancia a la sucursal, llegada tarde, minutos de tardanza y horas extra con su estado |
| `solicitudes`, `tipos_solicitud` | Solicitudes del personal (con la conformidad de vacaciones firmada, si se usa) y los conceptos que las definen |
| `mediofrancos`, `feriados`, `feriados_convocados` | Medio francos, feriados (`sucs_abren`: `TODAS`, `NINGUNA` o nombres separados por coma) y personal convocado |
| `configuracion` | Una sola fila (`id=1`) con los parámetros del sistema |
| `jztech_sessions` | Sesiones abiertas: hash del token, DNI y vencimiento |
| `claves_api` | Claves de API para integraciones: nombre, hash SHA-256, pista `jzp_ab12…`, último uso, revocada |

### Seguridad

- **Sesiones opacas en base:** la cookie `HttpOnly` + `Secure` + `SameSite=Strict` lleva un
  token aleatorio (7 días); en la base se guarda solo su hash SHA-256, así que una copia de la
  base no permite robar sesiones. El logout la borra, y el cambio de clave o el reset por un
  admin cierran todas las sesiones del usuario.
- **Claves con Argon2id** (parámetros mínimos de OWASP). Las claves bcrypt de versiones
  anteriores se migran solas en el primer login correcto. Política: 8+ caracteres, una
  mayúscula, dos números y un carácter especial.
- **Denegar por defecto:** toda ruta exige sesión salvo una lista explícita de públicas (login,
  configuración inicial, CSRF y las dos páginas). Los permisos de panel (admin o encargado) se validan en el
  servidor.
- **CSRF:** cada acción (`POST`/`PUT`/`DELETE`) lleva un token firmado que se pide a
  `/api/csrf-token` y está atado al DNI de la sesión.
- **Fuerza bruta:** rate limit por IP (login 20/min; configuración inicial y cambio de clave
  5/min) y bloqueo de la cuenta tras N intentos fallidos (configurable). La IP real se toma de
  `X-Forwarded-For` solo desde los proxies de `TRUSTED_PROXIES`. Un DNI inexistente tarda lo
  mismo que uno real (no revela qué DNI existen).
- **Adjuntos:** se valida el tipo real del archivo (magic bytes), no la extensión. Se guardan en
  disco (`uploads/`, fuera de la base) con nombre aleatorio; la base guarda solo el nombre y la
  descarga pasa por `/api/archivo/{nombre}` con control por rol y sucursal.
- **Cabeceras:** CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options`, `Referrer-Policy`,
  HSTS y `Permissions-Policy` (geolocalización habilitada solo para el propio sitio, por el
  fichaje; cámara y micrófono bloqueados).
- **Configuración inicial con token:** el primer administrador solo se crea con el
  `SETUP_TOKEN`, y una sola vez.
- La imagen de Docker no incluye el `.env`, `.git`, el entorno virtual ni `uploads/`.

---

## Instalación rápida con Docker

Requisitos: Linux con Docker y el plugin `docker compose`, `git` y `openssl`.

### Opción A: a mano (recomendada)

```bash
git clone https://github.com/Jonnyonz/JZPass.git
cd JZPass
cp .env.example .env
# Completar en .env:
#   JWT_SECRET   -> openssl rand -hex 32   (mínimo 32 caracteres)
#   DB_PASSWORD  -> openssl rand -hex 16
#   SETUP_TOKEN  -> openssl rand -hex 24
#   ALLOWED_ORIGINS -> la URL exacta con la que se va a entrar (con puerto)
docker compose up -d --build
```

### Opción B: instalador

`install.sh` (como root) instala Docker si falta, clona el repo en `./jzpass_erp`, genera el
`.env` con secretos aleatorios, levanta los contenedores y deja la app escuchando por http en el puerto 8000
(`APP_PORT`) de todas las interfaces (`JZPASS_BIND` lo cambia). Pregunta el dominio público (o se pasa con
`JZPASS_DOMAIN=rrhh.empresa.com`), que queda en `ALLOWED_ORIGINS`. Al terminar muestra dónde quedó escuchando,
la dirección pública y el token inicial. No instala ningún proxy: el HTTPS lo pone el proxy del servidor (ver
[Acceso desde la red](#acceso-desde-la-red-https)). Si el proxy está en otro equipo, `JZPASS_PROXY_IP=<su IP>`
lo suma a `TRUSTED_PROXIES`.

**Imagen publicada.** Desde la 2.17.0 cada versión se publica como imagen en GitHub Container Registry
(`ghcr.io/jonnyonz/jzpass:vX.Y.Z`, la arma GitHub al crear el tag). `install.sh` baja la de la versión instalada
en vez de compilar en el servidor, y deja `JZPASS_IMAGE` en el `.env`. Si no puede bajarla (todavía no está
publicada, no hay conexión con `ghcr.io`, o el código no está parado en el tag de su versión), compila en el
servidor como antes. `JZPASS_BUILD=1` fuerza compilar. Al terminar dice cuál de las dos usó.

Se puede volver a correr para actualizar: hace `git pull` y respeta el `.env`, la base y
`uploads/`. Si falta el `.env` pero quedó la base de una instalación anterior, **se detiene sin
borrar nada** y explica las opciones: restaurar el `.env`, o empezar de cero borrando esos datos
con `JZPASS_RESET_DB=1`. Una instalación anterior con Caddy propio (`jzpass_caddy`) se pasa sola a este
esquema: se saca el contenedor, la carpeta `caddy/` y las claves que ya no se usan del `.env`.

### Primer ingreso

1. Abrir `http://localhost:8000` (o el puerto de `APP_PORT`).
2. La pantalla detecta que no hay usuarios y pide el `SETUP_TOKEN` del `.env`.
3. Crear el administrador con su DNI, nombre y clave. El token deja de servir después.
4. En el panel: cargar sucursales (con sus coordenadas: son el centro del radio de fichaje),
   conceptos de solicitud, feriados y el personal (a mano o por CSV).

> La cookie de sesión es `Secure`: por `http://` el login solo funciona entrando por
> `localhost`, y el navegador solo da la ubicación GPS en sitios seguros. Para usarlo desde
> celulares u otras PCs hace falta HTTPS (ver [Acceso desde la red](#acceso-desde-la-red-https)).

---

## Instalación nativa (sin Docker)

### Opción A: `install-native.sh` (Debian 12/13, Ubuntu 24.04)

Deja JZPass como servicio del sistema, listo para producción:

| Qué | Dónde |
|---|---|
| Código de cada versión, con su propio entorno de Python | `/opt/jzpass/releases/<commit>/` (en uso: `/opt/jzpass/current`) |
| Adjuntos, mapas y logo (no se tocan al actualizar) | `/var/lib/jzpass/uploads/` |
| Configuración y secretos (`root:jzpass`, `0640`) | `/etc/jzpass/jzpass.env` |
| Servicio | `jzpass` (usuario propio sin login, código de solo lectura), escuchando por http en `0.0.0.0:8020` |
| Base | `jzpass_db` en el PostgreSQL del servidor (las tablas las crea la app al arrancar) |
| Actualizador | `sudo jzpass-actualizar` |

```bash
git clone https://github.com/Jonnyonz/JZPass.git
cd JZPass
sudo JZPASS_DOMAIN=rrhh.miempresa.com ./install-native.sh
```

Al terminar muestra dónde quedó escuchando, la dirección pública y el token para crear el administrador.
Se puede volver a correr: no pisa los secretos ni lo agregado a mano en el `.env`. Instala las dependencias
sin compilar, verificando los hashes (con una carpeta `wheelhouse/` al lado, sin internet). Variables
opcionales: `JZPASS_DOMAIN`, `JZPASS_PORT` (8020), `JZPASS_BIND` (0.0.0.0) y `JZPASS_PROXY_IP` (IP del proxy si
está en otra máquina). Un Caddy que haya configurado una versión anterior del instalador no se desinstala
solo: el instalador avisa cómo sacarlo.

**Actualizar:** `sudo jzpass-actualizar` trae la última versión, respalda la base (`/var/backups/jzpass`),
cambia y verifica que responda; si no responde, vuelve sola a la anterior (y restaura la base si el esquema
cambió). `--buscar` solo avisa si hay versión nueva; `--volver` vuelve a la anterior.

**Instalaciones nativas anteriores** (código directo en `/opt/jzpass`): volver a correr `install-native.sh`
desde un clon nuevo las pasa a este esquema, con la misma base, secretos, puerto y dominio; los adjuntos se
copian a `/var/lib/jzpass/uploads` y el código viejo queda en `/opt/jzpass/anterior-*`.

### Opción B: a mano (desarrollo)

```bash
sudo apt install -y python3 python3-venv postgresql git openssl
sudo -u postgres psql -c "CREATE USER jzadmin WITH PASSWORD 'CLAVE';"
sudo -u postgres psql -c "CREATE DATABASE jzpass_db OWNER jzadmin;"

git clone https://github.com/Jonnyonz/JZPass.git
cd JZPass
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt

# La app no lee el .env sola: exportar las variables
export DATABASE_URL=postgresql://jzadmin:CLAVE@127.0.0.1:5432/jzpass_db
export JWT_SECRET=$(openssl rand -hex 32)
export SETUP_TOKEN=$(openssl rand -hex 24); echo "SETUP_TOKEN: $SETUP_TOKEN"
export ALLOWED_ORIGINS=http://localhost:8000

# Desde la raíz del repo (usa uploads/ y los HTML con rutas relativas)
uvicorn main:app --host 127.0.0.1 --port 8000
```

---

## Acceso desde la red (HTTPS)

Desde celulares u otras PCs hace falta HTTPS: la cookie de sesión es `Secure` y el navegador solo da la
ubicación GPS en sitios seguros. Los instaladores dejan la app escuchando por http en su puerto (8000 con
Docker, 8020 sin Docker); el HTTPS lo pone el proxy del servidor, que recibe el dominio
(`https://rrhh.miempresa.com`) y lo reenvía a `http://<IP del servidor>:<puerto>`. El dominio queda en
`ALLOWED_ORIGINS`.

---

## Configuración

### Variables de entorno (`.env`)

| Variable | Obligatoria | Default | Para qué sirve |
|---|---|---|---|
| `JWT_SECRET` | Sí | — | Firma de los tokens CSRF (el nombre quedó de versiones anteriores, que usaban JWT). Mínimo 32 caracteres (`openssl rand -hex 32`). La app no arranca sin ella. |
| `DB_USER` / `DB_PASSWORD` / `DB_NAME` | Sí (Docker) | `jzadmin` / — / `jzpass_db` | Credenciales de Postgres. Con Docker, el compose arma `DATABASE_URL` con ellas. |
| `DATABASE_URL` | Sí (sin Docker) | — | `postgresql://usuario:clave@host:puerto/base`. La app no arranca sin ella. |
| `SETUP_TOKEN` | Sí (primera vez) | vacío | Crea el primer administrador, una sola vez. Vacío = deshabilitado. |
| `ALLOWED_ORIGINS` | Sí | `http://localhost:8000` | Orígenes permitidos por CORS, separados por coma. Tiene que coincidir exacto con la URL de acceso, puerto incluido. |
| `APP_PORT` | No | `8000` | Puerto donde Docker publica la app. |
| `APP_BIND` | No | `0.0.0.0` | Interfaz donde Docker publica la app. Detrás de un proxy: `127.0.0.1`. |
| `TRUSTED_PROXIES` | No | `127.0.0.1/32,::1/128,172.16.0.0/12` | Proxies de confianza para `X-Forwarded-For` (IP real para el rate limit). |
| `TZ` | No | `America/Argentina/Buenos_Aires` | Zona horaria (afecta la hora de los fichajes). |

### Parámetros del sistema (panel → Ajustes del Sistema)

| Parámetro | Default | Para qué sirve |
|---|---|---|
| Nombre de la empresa y color primario | `JZ PASS`, `#007bff` | Identidad visual. El logo se sube desde Estructura Organizacional. |
| Distancia GPS (m) | 50 | Radio máximo alrededor de la sucursal para poder fichar. |
| GPS estricto | activado | Si se desactiva, se puede fichar fuera del radio. |
| Tolerancia de llegada tarde (min) | 10 | Minutos después del horario antes de marcar "tarde". |
| Anti-rebote (min) | 5 | Tiempo mínimo entre dos fichajes del mismo empleado. |
| Jornada mínima (h) | 3 | No se puede fichar la salida antes de cumplirla. |
| Medio franco | ingreso 15:00 / salida 12:00 | Con franco de mañana, el horario de ingreso pasa a ser las 15:00; con franco de tarde, la salida se habilita desde las 12:00. |
| Vacaciones base (días) | 14 | Saldo inicial de vacaciones de cada empleado nuevo. |
| Aviso previo de vacaciones (días) | 14 | Anticipación mínima para pedir vacaciones. |
| Intentos de login | 5 | Intentos fallidos antes de bloquear la cuenta 15 minutos. |
| Encargados aprueban | no | Si los encargados pueden aprobar solicitudes de su sucursal. |
| Contar horas extra | no | Dos caminos según el legajo. Quien tiene tildado *Hace horas extra por su cuenta*: al registrar la salida, el tiempo fichado antes de la hora de entrada, después de la de salida, o en un día no laborable o feriado queda por aprobar en Asistencias (aprueba el administrador, o el encargado para su sucursal). El resto: solo suma si el administrador le pidió horas extra para ese día desde su ficha y el empleado aceptó en la app; quedan aprobadas solas hasta la cantidad pedida. Solo lo aprobado va al reporte. |
| Mínimo para hora extra (min) | 30 | Un tramo cuenta solo si llega a este mínimo, y entonces cuenta entero. No corre para las horas pedidas. |
| Conformidad de vacaciones | no | Al aprobar vacaciones, el empleado firma en la app (con su DNI) un texto de conformidad; queda con fecha, hora e IP y se imprime desde la solicitud. El texto se edita ahí mismo: `[datos]`, `[día inicio]`, `[día fin]` y `[total de días de vacaciones]` se completan solos. |

### Importar personal por CSV

Columnas: `dni` y `nombre` (obligatorias); `rol` (0/1/2, default 2), `sucursal`,
`hora_entrada` (default `09:00`), `hora_salida` (default `18:00`) y `dias_vacaciones`
(default: vacaciones base). Si el DNI ya existe se actualizan sus datos sin tocar la clave; si
es nuevo se genera una clave temporal y el resultado de la importación muestra las credenciales.

---

## API para integraciones (n8n, planillas, WhatsApp)

Desde **Ajustes del Sistema → Integraciones (API)** (administrador) se generan claves de API de solo lectura,
`jzp_...`: se muestran una sola vez, se guardan como hash y se revocan desde la misma pantalla. Se mandan en cada
pedido como `Authorization: Bearer jzp_...` (sin sesión ni CSRF). Los errores vienen como `{"detail": "..."}` y
sin clave responde 401 con `WWW-Authenticate: Bearer`, igual que Flex y Tracker360.

- `GET /api/v1/reportes/asistencia?desde=AAAA-MM-DD&hasta=AAAA-MM-DD&sucursal=&dni=&tipo=resumido|detallado&formato=json|csv`:
  el mismo reporte del panel (incluye a los dados de baja cuyo último día cae en el rango; máximo un año).
  `resumido` devuelve por empleado días trabajados, llegadas tarde, minutos de tardanza, minutos extra aprobados, faltas con sus fechas,
  horas y vacaciones; `detallado` devuelve las jornadas (fecha, día, estado, ingreso, salida, horas, tarde,
  minutos de tardanza, medio franco, motivos, minutos extra y su estado).
  `formato=csv` baja el mismo archivo `;` que el botón del panel.
- `GET /api/v1/empleados?sucursal=&activos=true`: personal sin datos de contacto ni claves (`activos=false` suma
  los dados de baja con su fecha).
- `GET /api/v1/sucursales`: nombre y horarios de cierre.

Con n8n: nodo *Schedule* al cierre del día, nodo *HTTP Request* al reporte con `desde` y `hasta` del día y la clave
en una credencial *Header Auth* (`Authorization: Bearer jzp_...`), y de ahí el mensaje (WhatsApp, correo) o la
planilla. No hace falta un usuario de solo lectura en Postgres.

## Operación

```bash
docker compose ps
docker compose logs -f jzpass-app

# Actualizar a la última versión: volver a correr install.sh (respalda la base y baja la imagen publicada)
sudo bash install.sh
# A mano, compilando en el servidor (si el .env tiene JZPASS_IMAGE, sacar esa línea antes):
git pull
docker compose up -d --build

# Backup y restauración de la base
docker compose exec -T jzpass-db pg_dump -U jzadmin jzpass_db > backup_$(date +%F).sql
docker compose exec -T jzpass-db psql -U jzadmin -d jzpass_db < backup_AAAA-MM-DD.sql

docker compose down        # detener (la base queda en el volumen pgdata)
```

Incluir también la carpeta `uploads/` (adjuntos y logo) en las copias de seguridad.

Si al construir la imagen Docker Hub responde `429 Too Many Requests` (límite de descargas anónimas
por IP, compartido por todos los equipos de la red), iniciar sesión una vez con `docker login`
(cuenta gratuita: el límite pasa a ser por cuenta) y repetir. Alternativa sin cuenta: traer la imagen
base del espejo público de Amazon y construir con el constructor clásico, que no vuelve a consultar
Docker Hub:

```bash
docker pull public.ecr.aws/docker/library/python:3.11-slim
docker tag public.ecr.aws/docker/library/python:3.11-slim python:3.11-slim
DOCKER_BUILDKIT=0 docker compose up -d --build
```

---

## Regenerar el lockfile

Al cambiar `requirements.in`, el lockfile se regenera siempre en Linux, dentro de la misma
imagen base del Dockerfile. En Windows `pip-compile` resuelve dependencias propias de Windows y
el build de Docker falla.

```bash
docker run --rm -v "$PWD:/w" -w /w python:3.11-slim sh -c \
  "pip install pip-tools==7.4.1 && pip-compile --allow-unsafe --generate-hashes \
   --output-file=requirements.txt requirements.in"
```

---

## Cambios

Lo que cambia en cada actualización está en `CHANGELOG.md`.

---

## Contribuir y licencia

Las contribuciones son bienvenidas: ver `CONTRIBUTING.md`. Cada commit tiene que llevar `Signed-off-by`
(`git commit -s`, Developer Certificate of Origin), ser un único cambio y estar
probado. Sin emojis en la interfaz: íconos solo en SVG.

Licencia: **AGPLv3** (GNU Affero General Public License v3). Ver `LICENSE`. Si ofrecés una versión modificada como servicio en red, tenés que publicar su código fuente.
