# Notas de los parches

Cambios de JZPass, del más nuevo al más viejo. Cada entrada corresponde a un push a `main`.

## 2.22.0 — 2026-12-23

Tag `v2.22.0`.

### Nuevo
- **Home office.** En un día de home office el empleado ficha desde cualquier lugar: no se controla la distancia a
  la sucursal. Hay dos maneras de definir esos días, y se pueden usar juntas:
  - **Días fijos en el legajo** (*Días fijos de home office*: por ejemplo martes y jueves). Los cambia solo el
    administrador.
  - **Pedido por fecha:** en *Ajustes → Conceptos* se crea un concepto por días con *Home office: Sí* (por ejemplo
    HOME OFFICE). El empleado lo pide desde la app como cualquier solicitud y, una vez aprobado, esos días ficha
    desde donde esté. A diferencia de una licencia, no le impide fichar ni cuenta como día de licencia.
- El fichaje hecho fuera del radio en un día de home office queda marcado: *Home office* en Inicio y en
  Asistencias del panel, y *Trabajado (home office)* en el reporte detallado. Si ese día ficha en la sucursal, es
  un fichaje común.
- La app le avisa al empleado en Inicio cuando hoy le toca home office.

### Para tener en cuenta
- Viene sin nada configurado: mientras no se tilden días en un legajo ni se cree un concepto de home office, todo
  funciona como antes.
- En home office la ubicación de la entrada se guarda igual que siempre (está en Privacidad). Un día de home office
  sin fichar es una falta, como cualquier otro día.

## 2.21.1 — 2026-12-23

Tag `v2.21.1`.

### Cambia
- **Un pedido de horas extra ya trabajado no se puede borrar.** Si el empleado lo aceptó y esa jornada ya tiene
  horas extra contadas, el botón *Borrar* desaparece de la ficha y el servidor rechaza el borrado. Los pedidos sin
  responder, no aceptados, o aceptados que todavía no se trabajaron se siguen pudiendo borrar.

## 2.21.0 — 2026-12-23

Tag `v2.21.0`.

### Cambia
- **Las horas extra ya no se detectan para todos.** Con *Contar Horas Extra* activo hay dos caminos, según el
  legajo:
  - **Hace horas extra por su cuenta** (casilla nueva en el legajo, la tilda el administrador): como en la 2.20.0,
    lo que fiche de más queda **por aprobar** en Asistencias.
  - **El resto: solo por pedido.** Quedarse después de hora sin un pedido aceptado no suma nada.

  Quien actualice desde la 2.20.0 con la opción ya activa tiene que tildar la casilla a quienes hacían horas extra
  por su cuenta: la casilla nace destildada para todos.

### Nuevo
- **Pedidos de horas extra.** El **administrador** abre la ficha del empleado y toca **Pedir horas extra**: día,
  cantidad de horas y motivo. El empleado lo recibe en **Avisos** de la app y elige **Aceptar** o **No puedo**.
  - Si acepta y las trabaja, quedan **aprobadas solas**, sin pasar por Asistencias, **hasta la cantidad pedida**: lo
    que se pase del tope no cuenta. Con pedido no corre el mínimo (si se pidieron 20 minutos, valen).
  - Sin respuesta o con *No puedo*, no suma aunque se quede. El Inicio del panel avisa cuando alguien no aceptó un
    pedido que todavía no pasó.
  - Un pedido por empleado y por día. Se responde una sola vez; para cambiarlo el administrador lo borra y lo hace
    de nuevo. (Desde la 2.21.1 un pedido ya trabajado no se puede borrar.)
  - Sirve también para regularizar: si se pide un día ya fichado y el empleado acepta, la jornada se recalcula.
  - La ficha del empleado muestra sus pedidos con el estado (sin responder, aceptado, no aceptó). El encargado los
    ve pero no pide ni borra. En Asistencias la jornada dice quién lo pidió y cuándo se aceptó.

### Arreglos
- La ficha del empleado cortaba la tarjeta *Horas extra aprobadas (mes)* en pantallas angostas: las tarjetas ahora
  se acomodan solas.

### Base de datos
- `usuarios.extra_libre` (0) y la tabla `pedidos_extra` (dni, fecha, minutos, motivo, estado, quién y cuándo lo
  pidió, cuándo se respondió). Se crean solas al arrancar.

## 2.20.0 — 2026-12-23

Tag `v2.20.0`.

### Nuevo
- **Horas extra con aprobación, opcionales y apagadas.** Se activan en **Ajustes del Sistema > Contar Horas Extra**,
  con un **mínimo en minutos** (30 por defecto). Con la opción activa, cuando se registra la salida el sistema mira
  la jornada contra el horario del legajo:
  - cuenta el tiempo fichado **después de la hora de salida** y **antes de la hora de entrada**. Cada tramo vale
    solo si llega al mínimo, y entonces vale entero: con salida 18:00 y mínimo 30, quien ficha 18:20 no suma nada y
    quien ficha 19:20 suma 1:20. Los dos tramos no se juntan para llegar al mínimo;
  - en un **día no laborable del legajo o en un feriado**, la jornada entera es extra;
  - con medio franco se usa el horario del franco (ingreso de franco mañana, salida de franco tarde).

  Lo detectado queda **por aprobar**. En **Asistencias > Registros** cada jornada muestra *Extra 1:20 h · por
  aprobar* con **Aprobar extra** y **Rechazar extra**; el filtro **Extra por aprobar** junta las pendientes de
  cualquier día y el Inicio avisa cuántas hay. Aprueba el administrador, o el encargado para su sucursal (nunca las
  propias). Queda guardado quién decidió y cuándo. Si después se fuerza otra salida o se corrige la entrada y la
  cuenta cambia, vuelve a quedar por aprobar.
  - **Solo se cuenta al registrar la salida** (desde la app o forzada desde el panel). Una jornada sin salida
    fichada sigue cerrando con la salida estimada y no genera horas extra.
  - **Reportes:** el resumido suma al final `Minutos Extra Aprobados` y `Horas Extra Aprobadas (h:mm)`; el detallado
    suma al final `Minutos Extra` (lo detectado) y `Horas Extra` (Pendiente, Aprobada o Rechazada). Van **al final**:
    las columnas que ya existían no se corren. `Horas Totales` sigue siendo todo el tiempo fichado.
  - **API `/api/v1/reportes/asistencia`:** el resumen trae `minutos_extra` (aprobados) y cada jornada `minutos_extra`
    y `extra_estado`.
  - **Ficha del empleado:** horas extra aprobadas del mes. **App:** al fichar la salida avisa si quedaron horas para
    aprobar.
  - No separa 50 % y 100 %: el reporte da el total con su fecha y la liquidación la hace quien liquida.
  - Las jornadas anteriores a activar la opción no se recalculan.

### Base de datos
- `configuracion.horas_extra` (0) y `extra_minimo_min` (30); `fichajes.minutos_extra`, `extra_estado` y `extra_por`.
  Se crean solas al arrancar.

## 2.19.0 — 2026-12-23

Tag `v2.19.0`.

### Nuevo
- **Minutos de llegada tarde.** Además de contar las veces, ahora se cuenta el tiempo. Se mide **desde la hora de
  entrada del empleado**, no desde el fin de la tolerancia: con entrada 09:00 y tolerancia de 10 minutos, quien
  ficha 09:25 llegó 25 minutos tarde (y quien ficha 09:08 no llegó tarde). En feriado con sucursal abierta se mide
  desde la apertura de feriado. Los minutos se guardan en el fichaje, así que cambiar después el horario del
  empleado no cambia la historia; al corregir una entrada desde el panel se recalculan.
  - **Reportes:** el resumido suma las columnas `Minutos Tarde` y `Tiempo Tarde (h:mm)` al lado de `Llegadas
    Tarde`; el detallado suma `Minutos Tarde` al lado de `Llegada Tarde`.
  - **Panel:** *Llegada tarde · 25 min* en Asistencias (En vivo y Registros), y la ficha del empleado muestra las
    llegadas tarde del mes con el tiempo total.
  - **API `/api/v1/reportes/asistencia`:** el resumen y cada jornada traen `minutos_tarde`.
- **Conformidad de vacaciones, opcional y apagada.** Se activa en **Ajustes del Sistema > Políticas de Licencias >
  Pedir Conformidad Firmada de las Vacaciones**. Con la opción activa, cuando se aprueban vacaciones el empleado
  recibe un aviso en la app con el texto de conformidad y lo **firma escribiendo su DNI** (igual que el recibido de
  los anuncios); queda guardado el texto firmado, la fecha, la hora y la IP. Desde la solicitud (panel y app) se
  abre la **hoja para imprimir**, con renglón de firma, aclaración y fecha por si además se quiere el papel.
  - El **texto es editable** en el mismo lugar. Se completan solos `[datos]` (nombre y DNI), `[día inicio]`,
    `[día fin]` y `[total de días de vacaciones]`. Si se deja vacío vuelve el texto inicial.
  - Se pide solo en los conceptos que descuentan días de vacaciones y solo para vacaciones que todavía no
    terminaron (al activarla no reclama las viejas).
  - Si después de firmada se cambian las fechas o se revoca la aprobación, la firma queda sin efecto y, si sigue
    aprobada, se vuelve a pedir.
- Privacidad: describe el dato nuevo (firma de la conformidad con fecha, hora e IP).

### Para actualizar
- Nada que hacer: las columnas nuevas se crean solas al arrancar. Los fichajes tarde anteriores se completan una
  sola vez con el horario que el empleado tiene hoy.
- **Cambia el archivo del reporte:** quien lea el CSV por posición de columna (planillas, flujos de n8n) tiene que
  correr las columnas: en el resumido entran dos después de `Llegadas Tarde` y en el detallado una después de
  `Llegada Tarde`. Quien lo lea por nombre de columna no tiene que tocar nada.

## 2.18.0 — 2026-12-21

Tag `v2.18.0`. Usa jztech-core 0.3.0.

### Nuevo
- **Verificación en dos pasos, opcional y apagada para todos.** Cada persona la activa desde su **Legajo >
  Verificación en dos pasos**: escanea un QR (o toca *Abrir en la app* si está en el mismo celular) con Google
  Authenticator, Microsoft Authenticator o Authy, escribe el código y su clave. Desde ahí, para entrar se pide la
  clave y el código de 6 números. Al activarla recibe **8 códigos de recuperación** de un solo uso por si pierde el
  celular, y se cierran sus otras sesiones abiertas. Se desactiva desde el mismo lugar con clave + código.
- **Panel:** la ficha muestra la marca *2 pasos* en quien la tiene activa, y el administrador puede **quitarla**
  (para quien perdió el celular y los códigos). Encargados no.
- **Captcha automático tras fallos.** Desde el 2º intento fallido de una cuenta, el login pide una verificación del
  dispositivo **antes de mirar la clave**. La resuelve el navegador solo (menos de 1 segundo; la persona no hace
  nada) y no usa servicios de terceros. A un bot que prueba claves cada intento le cuesta trabajo de CPU.
- Los códigos MFA incorrectos cuentan como intentos fallidos: el bloqueo de 15 minutos sigue igual
  (`intentos_login` en la configuración).
- Privacidad: describe los datos nuevos (secreto MFA y resumen de los códigos de recuperación de quien lo active).

### Para actualizar
- Nada que hacer: las columnas nuevas (`mfa_secret`, `mfa_last_step`, `mfa_recovery`) se crean solas al arrancar
  y quedan vacías, así que todo el mundo sigue entrando como antes.

## 2.17.1 — 2026-11-26

Tag `v2.17.1`.

### Arreglos
- **La app se reconecta sola a la base.** Si al arrancar PostgreSQL todavía no respondía (por ejemplo, tras un
  apagado brusco del servidor, cuando tarda minutos en recuperarse), la app quedaba sin base y respondía 503
  hasta que alguien la reiniciaba a mano. Ahora sigue probando cada 10 segundos y se recupera sin intervención.
- **El login dice lo que pasa.** Con la base caída, la pantalla de ingreso mostraba "Error de credenciales."
  aunque la clave estuviera bien. Ahora muestra "Servicio de base de datos no disponible." (la app y el panel
  leen también el mensaje de los errores que no arma la app).

## 2.17.0 — 2026-11-19

Tag `v2.17.0`.

### Nuevo
- **Imagen Docker publicada.** Cada versión se publica sola en GitHub Container Registry
  (`ghcr.io/jonnyonz/jzpass:vX.Y.Z` y `:latest`) cuando se crea el tag: la arma GitHub Actions
  (`.github/workflows/imagen.yml`), que antes verifica que el tag coincida con la versión del código.
- **`install.sh` baja la imagen en vez de compilar.** Al instalar o actualizar con Docker baja la imagen de la
  versión instalada y deja `JZPASS_IMAGE` en el `.env`. Actualizar ya no depende de Docker Hub ni de compilar en
  el servidor. Si no puede bajarla (todavía no está publicada, no hay conexión con `ghcr.io`, o el código no está
  parado en el tag de su versión), **compila en el servidor como antes**. `JZPASS_BUILD=1` fuerza compilar. Al
  terminar dice cuál usó ("Imagen: ...").
- La instalación sin Docker (`install-native.sh`) no cambia. La app tampoco: esta versión solo cambia cómo se
  distribuye.

## 2.16.0 — 2026-11-19

Tag `v2.16.0`.

### Nuevo
- **Días laborables por empleado.** El legajo (Nuevo / Editar empleado) tiene siete casillas, de lunes a domingo.
  Un día sin tildar no cuenta como falta en los reportes ni en la API (`estado` "No laborable"), y en Inicio y
  Asistencia el empleado figura como "No laborable" en vez de "Falta injustificada". Si ficha igual ese día, se
  cuenta como trabajado. Un día no laborable tampoco suma como día de licencia tomado, igual que ya pasaba con el
  domingo.
- Todos los empleados existentes quedan de lunes a sábado, como hasta ahora: hay que destildar el sábado a quien
  no lo trabaja. La columna nueva `usuarios.dias_laborables` se crea sola al arrancar.
- El domingo sigue sin computar, salvo para quien lo tenga tildado como laborable.

## 2.15.0 — 2026-11-16

Tag `v2.15.0`.

### Nuevo
- **Política de Privacidad y Términos y Condiciones de Uso como páginas propias:** `/privacy.html` y `/terms.html`,
  públicas y con botón Volver (también con Esc). Las enlazan el pie de la app del personal y el del panel.

### Cambiado
- **Textos legales reescritos según lo que el sistema hace hoy.** Los cuatro párrafos anteriores, repetidos en la
  app y en el panel, afirmaban cosas que no eran ciertas: que la información se guardaba cifrada y auditada, que no
  había comunicación con terceros y que los adjuntos los veía solo Recursos Humanos. La política nueva sigue la Ley
  25.326 y dice: qué datos tiene el legajo; que la ubicación se pide solo al fichar, se guarda en la entrada y no en
  la salida; que un certificado médico es un dato de salud; que los encargados ven los adjuntos de su sucursal; qué
  entrega la API de solo lectura; que la base y los adjuntos no se cifran en el disco; y cuánto se conserva cada
  cosa. Los términos cubren la cuenta personal, los fichajes, las solicitudes y lo que le toca a la organización.
- Se quitan de `index.html` y `dashboard.html` las ventanas con los textos viejos.

## 2.14.0 — 2026-11-11

Tag `v2.14.0`.

### Cambiado
- **El panel toma el sistema visual de la suite desde jztech-core 0.2.0:** `main.py` monta `/jz/suite.css`
  (`montar_ui`) y `dashboard.html` lo enlaza antes de su propio `<style>`. Los tokens claro/oscuro, alias,
  animaciones, `.btn` y `.badge` salen de ahí; en el HTML queda solo lo propio del panel. Mismo aspecto que
  antes, pero una sola fuente de verdad para Tracker360, JZPass y las demás apps. La app móvil (`index.html`)
  conserva sus propios tokens hasta que se unifique su handoff.
- Dependencia `jztech-core` 0.1.7 → 0.2.0 (lockfile regenerado en Linux).

## 2.13.1 — 2026-11-11

Tag `v2.13.1`.

### Arreglado
- **El fichaje rechaza una sucursal inactiva o inexistente** con un mensaje claro (403), en vez de fallar con error
  interno. Hoy no puede ocurrir porque desactivar exige que no queden empleados activos, pero cierra el hueco
  si esa regla cambia o si la sucursal se borró por fuera de la app.

## 2.13.0 — 2026-11-11

Tag `v2.13.0`.

### Nuevo
- **Desactivar sucursales:** en Sucursales cada tarjeta tiene **Desactivar / Reactivar** (columna nueva
  `sucursales.activa`, se agrega sola). Una sucursal inactiva deja de aparecer para asignar personal, convocar,
  abrir en feriados, en el tablero en vivo y en la plantilla CSV, pero conserva fichajes, reportes e historial;
  en los filtros de Asistencias, Empleados y Reportes figura como "(inactiva)". No se puede desactivar con
  empleados activos asignados (reasignarlos o darlos de baja primero). `/api/v1/sucursales` devuelve `activa`.

### Arreglado
- **Eliminar sucursal ya no deja datos huérfanos:** el servidor rechaza el borrado si la sucursal tiene
  empleados o fichajes (antes borraba la fila y los empleados quedaban sin local, con el fichaje roto).

## 2.12.0 — 2026-11-11

Tag `v2.12.0`.

### Nuevo
- **Dos documentos por concepto:** en Ajustes > Conceptos, "Documentos: uno al pedir / dos: al pedir y al
  volver". Con dos, la solicitud aprobada pide la **constancia de cierre** cuando termina el permiso (pasó la
  fecha hasta, o la fecha más la hora de regreso). Columnas nuevas `tipos_solicitud.requiere_cierre` y
  `solicitudes.archivo_cierre` (se agregan solas al arrancar).
- **Aviso de documentación pendiente en la app:** la campana y el Inicio suman los permisos terminados sin
  constancia, la pestaña Avisos los lista con el botón "Subir constancia" y la tarjeta de la solicitud muestra
  "Falta la constancia de cierre · Subir". `POST /api/solicitud/adjuntar` recibe `cual=inicio|cierre` y valida
  (concepto con cierre, solicitud aprobada, permiso terminado; el de inicio solo mientras está pendiente).
- **Panel:** bandeja **Falta documentación** en Solicitudes, aviso en "Requiere tu atención" del Inicio, los dos
  documentos en el detalle, y la ficha del empleado abre **Historial y documentos** (cada solicitud con sus
  adjuntos y el total de documentos).
- **Feriados en varias sucursales:** "Sucursales que abren" pasa de un desplegable de una sola a casilleros
  (Todas / cada sucursal); se guarda la lista separada por coma en `feriados.sucs_abren` (sin cambio de
  esquema). Al guardar un feriado con sucursales abiertas se abre directo la convocatoria del día.

### Arreglado
- **El campo de adjunto en la app aparecía solo con certificado "Obligatorio":** con "Opcional" no se podía
  adjuntar nada. Ahora se muestra siempre (con el texto según el concepto) y, si falta, la solicitud pendiente
  tiene "Adjuntar documento".
- **"Ver / editar personal convocado" se abría debajo del panel del día** (mismo z-index, antes en el DOM) y
  no se podía elegir a nadie. Ahora el panel del día se cierra al abrir la convocatoria. El modal avisa si el
  día no tiene feriado o la sucursal no abre ese día.
- **El administrador puede corregir la convocatoria después de las 18:00 del día anterior** (el reporte la usa
  para marcar falta); el límite sigue para el encargado.
- **Feriado con "sucursales que abren" vacío marcaba Falta a todos** en el reporte; ahora cuenta como feriado
  cerrado. La comparación de sucursal en feriados era por subcadena ("Centro" coincidía con "Centro Norte");
  ahora es exacta (`database.sucursal_abre`, compartida por fichaje, reporte y panel).

## 2.11.0 — 2026-11-07

Tag `v2.11.0`.

### Nuevo
- **Panel de administración rediseñado** (`dashboard.html`) según el handoff `design_handoff_jzpass_admin`:
  navegación lateral oscura por grupos (Operación, Comunicación, Administración) con contador de solicitudes
  pendientes, buscador **Ctrl+K** (módulos, acciones y empleados), formularios en panel lateral derecho
  (clic afuera o Esc cierran), avisos en toast y modo claro/oscuro con la misma clave de `localStorage`.
- **Inicio como tablero en vivo:** KPIs (presentes, llegadas tarde, pendientes, alertas de fichaje),
  presentismo por sucursal con barra apilada, histograma de llegadas cada 15 minutos con la línea de
  tolerancia, lista "Requiere tu atención" (fuera de radio, sin fichar, pendientes, caducadas, anuncios con
  firmas pendientes) y "Próximos 30 días".
- **Asistencias** con dos modos: *En vivo* (una tarjeta por sucursal con el estado de cada persona) y
  *Registros* (tabla con total de horas y badge de GPS, ausentes incluidos a pedido, reporte Excel).
- **Solicitudes como bandeja:** pestañas Pendientes / Aprobadas / En curso / Culminadas / Rechazadas /
  Caducadas, lista a la izquierda y detalle a la derecha con datos, adjunto, impacto (vacaciones, cobertura
  de la sucursal ese día, solicitudes del año) e historial; aprobar, rechazar, revocar o archivar desde el
  detalle (con edición de fechas en las de varios días).
- **Empleados con ficha:** lista con buscador y "Mostrar Inactivos", ficha con horas del mes, llegadas
  tarde, fichajes fuera de radio, datos del legajo, documento adjunto, historial y últimos fichajes;
  acciones Editar, Restablecer clave, Dar de baja / Reactivar y Desbloquear.
- **Sucursales** en tarjetas (coordenadas, radio GPS, personas, horarios) con Editar y "Ver personal";
  **Personalización** con muestras de color y vista previa del portal; **Ajustes** por grupos con
  interruptores para los sí/no, tipos de solicitud en tarjetas (editar o borrar) e importación CSV con
  zona para soltar el archivo, plantilla descargable y las claves provisorias de los nuevos mostradas al
  terminar (antes se descartaban).
- Calendario con celdas por día, eventos coloreados por tipo y lista "Este mes"; al tocar un día se
  gestionan feriado (con quitar), convocatoria y medio franco desde el mismo panel.

### Notas
- Solo frontend: no cambian endpoints ni base de datos. Lo que el diseño pedía y la API no expone
  (fichaje manual de un empleado sin registro, comentario al rechazar, ausencias históricas, fecha de
  ingreso a la empresa, borradores de anuncios) se omitió en vez de inventarlo.
- Las fuentes del diseño (Instrument Sans, JetBrains Mono) se usan si están instaladas; el CSP no permite
  Google Fonts, así que de lo contrario se usa la fuente del sistema.

## 2.10.2 — 2026-11-06

Tag `v2.10.2`.

### Arreglado
- **El administrador administra desde la app:** pestaña **Admin** en la barra inferior (abre el panel `/panel`) y
  botón "Administrar el sistema" en Legajo. La 2.10.1 lo había quitado por una mala lectura del pedido.
- **Agenda solo para el administrador:** el encargado tampoco la ve (en 2.10.1 la conservaba). El empleado sigue sin
  verla. El encargado conserva su acceso al panel desde Legajo.

## 2.10.1 — 2026-11-06

Tag `v2.10.1`.

### Cambiado
- **Agenda solo para encargado y administrador:** el empleado ya no ve la pestaña Agenda ni el acceso "Próximo medio
  franco" (veía únicamente lo propio: feriados, sus medios francos y sus vacaciones aprobadas; nunca datos de otros).
- **El administrador no administra desde la app:** se quita el acceso al panel desde Legajo para el rol 0; el panel
  sigue en `/panel`. El encargado conserva su acceso (medios francos y convocatorias se asignan ahí).
- **Ícono de la app instalada:** el glifo JZ queda centrado y más grande sobre azul con degradé, dentro de la zona
  segura del recorte de Android; se suman `icono-192.png`, `icono-512.png` (manifest) e `icono-180.png`
  (`apple-touch-icon`, iPhone no acepta SVG). El `icono.svg` queda como alternativa.

## 2.10.0 — 2026-11-06

Tag `v2.10.0`. Solo frontend: no cambia la API ni la base.

### Cambiado (app móvil nueva para empleados y encargados)
- `index.html` rehecho según el diseño `design_handoff_jzpass_mobile` (tono "fiel"): header con campana, contenido por
  pestañas y barra inferior. **Fichaje** (tarjeta con horas de hoy, ingreso, salida y GPS; botón único que pulsa hasta
  el ingreso y pasa a rojo para la salida; accesos a vacaciones, solicitudes en curso, próximo medio franco y avisos),
  **Permisos** (solicitudes con estado, adjunto y cancelar; hoja inferior para la nueva solicitud con chips de
  concepto, fechas u horas según el tipo y certificado cuando el concepto lo exige), **Agenda** (calendario con
  feriados, vacaciones, medios francos y convocatorias; lista de medios francos), **Legajo** (datos, tema, panel
  para admin y encargado, cerrar sesión, privacidad y términos). Los **avisos** (anuncios con firma de recibido)
  salen de la campana. Login, configuración inicial y cambio de clave provisoria con el mismo estilo.
- **Encargado:** pestaña **Aprobar** con las solicitudes pendientes de su sucursal (aprobar o rechazar), visible solo
  si "encargados aprueban" está activo. Asignar medios francos y convocatorias quedan en el panel (`/panel`).
- Lo que la API del empleado no devuelve no se muestra (sin historial de fichajes ni horas del mes, horario, correo
  o teléfono): decisión de no agregar endpoints para la app.

### Agregado
- **Instalable en el celular (PWA):** `manifest.webmanifest`, `icono.svg` y `sw.js` (servido por `main.py` con la
  versión para renovar la caché en cada release). Guarda solo el cascarón; `/api` nunca se cachea y sin red el
  fichaje avisa el error.

## 2.9.0 — 2026-11-06

Tag `v2.9.0`. Tabla nueva `claves_api` (se crea sola al arrancar).

### Agregado (API para integraciones, como en Flex y Tracker360)
- **Claves de API** en Ajustes del Sistema > Integraciones (API), solo administrador: se generan con un nombre, se
  muestran una sola vez (`jzp_...`), se guardan como hash SHA-256, se ve el último uso y se revocan desde la misma
  pantalla. Se mandan como `Authorization: Bearer jzp_...`, sin sesión ni CSRF. Solo lectura.
- **API `/api/v1`** con esa clave: `GET /api/v1/reportes/asistencia?desde&hasta&sucursal&dni&tipo=resumido|detallado&formato=json|csv`
  (el mismo reporte del panel, incluidos los dados de baja dentro del período; `csv` baja el mismo archivo),
  `GET /api/v1/empleados?sucursal&activos` (sin contacto ni claves) y `GET /api/v1/sucursales`. Errores con
  `{"detail": ...}` y 401 con `WWW-Authenticate: Bearer`, como las otras apps.
- Sirve para armar un informe automático (n8n → WhatsApp, planilla) sin crear un usuario de solo lectura en la base.

### Cambiado
- El cálculo del reporte quedó en `calcular_asistencia` + `resumen_asistencia` + `csv_asistencia` (admin.py) y lo
  comparten el CSV del panel y la API; el CSV no cambia.
- `jztech-core` 0.1.7: el test de rutas protegidas vuelve a ver las rutas de los routers con FastAPI 0.143 (antes
  pasaba en vacío) y ahora comprueba sesión en todo salvo `/api/v1`, y clave de API en `/api/v1`.

### Por qué
- Flex y Tracker ya tenían API con clave y JZPass no: para automatizar el reporte por WhatsApp hubo que crear un
  usuario de solo lectura en Postgres. Ese usuario ya se puede dar de baja.

## 2.8.0 — 2026-11-06

Tag `v2.8.0`.

### Agregado (fecha de baja visible y editable)
- El legajo muestra el campo "Fecha de baja" cuando el estado es Inactivo. Si se deja vacío al desactivar, se
  completa con la fecha del día (como hasta ahora). Se puede corregir después: sirve para poner el último día
  real de trabajo y para completar las bajas viejas que quedaron sin fecha.
- La lista de usuarios, con "Mostrar Inactivos", muestra la fecha de baja al lado del estado.

### Por qué
- El reporte de asistencia ya incluía a los dados de baja hasta su fecha de baja, pero los desactivados antes
  de que existiera ese campo quedaron sin fecha y no aparecían, y no había forma de verla ni cambiarla.

## 2.7.3 — 2026-10-20

Tag `v2.7.3`.

### Agregado (fichaje más claro para el empleado)
- Al fichar aparece un aviso grande en el centro de la pantalla: verde con tilde y "ENTRADA REGISTRADA" o
  "SALIDA REGISTRADA" con la hora, o rojo con cruz y "NO SE REGISTRÓ" con el motivo (fuera de rango, anti-rebote,
  jornada mínima, sin ubicación, etc.). Vibra en el celular. Se cierra con "Entendido", tocando afuera o con Esc.
- Cartel arriba en la vista del empleado con lo que ya fichó hoy: "Ya marcaste tu ENTRADA hoy a las HH:MM" o
  "Ya marcaste tu SALIDA hoy a las HH:MM (entrada HH:MM)".
- El botón cambia según el día: "Registrar Fichaje" sin fichar, "Marcar Salida" en rojo después de la entrada y
  "Jornada finalizada" (bloqueado) después de la salida.
- `GET /api/empleado/datos` devuelve `fichaje_hoy` (`{entrada, salida}` o `null`).

### Cambiado
- Panel de solicitudes: las solicitudes culminadas ya no muestran "Revocar Aprobación" (ni en la tarjeta ni en
  "ver más").

## 2.7.2 — 2026-10-15

Tag `v2.7.2`.

### Cambiado (dependencias alineadas en las cuatro apps)
- Mismas versiones en Tracker360, JZPass, JZTravell y JZ Middle: FastAPI 0.143.1 (Starlette 1.8.0), Uvicorn
  0.54.0, Pydantic 2.14.1, asyncpg 0.32.0, argon2-cffi 25.1.0, httpx 0.28.1, bcrypt 5.0.0 y `jztech-core` 0.1.6.
  Las dependencias indirectas se actualizaron a su última versión compatible. Todas tienen binarios para
  Python 3.11 a 3.13 (la instalación sin Docker sigue sin necesitar compilador).
- FastAPI agrega desde la 0.142 la dependencia `opentelemetry-api` (paquete oficial de OpenTelemetry).
- `jztech-core` 0.1.6: con bcrypt 5, una clave de más de 72 caracteres contra un hash bcrypt viejo ya no da error.
- Se quita la clave `version:` del `docker-compose.yml` (Docker la ignora y avisa que es obsoleta).

## 2.7.1 — 2026-10-14

Tag `v2.7.1`, publicado en GitHub Releases. Junta los cambios posteriores a 2.7.0.

### Cambiado (firma de anuncios)
- Para firmar el recibido de un anuncio se escribe el DNI en vez de la contraseña (nadie la recordaba). Acepta
  el DNI con o sin puntos; tiene que ser el del usuario que tiene la sesión abierta. Sigue el límite de 5
  intentos por minuto.

### Corregido (instalador con Docker)
- `install.sh` ya no levanta los contenedores con `--remove-orphans`. En un servidor compartido, Docker puede
  contar como "huérfanos" del proyecto contenedores de otras aplicaciones que quedaron con la misma etiqueta de
  proyecto, y los borraba. El contenedor de Caddy de las instalaciones 2.6.0 se sigue sacando por su nombre
  (`jzpass_caddy`).

## 2.7.0 — 2026-10-13

Tag `v2.7.0`, publicado en GitHub Releases. Junta los cambios posteriores a 2.6.0.

### Agregado (aviso de versión nueva)
- El administrador ve en el inicio del panel un aviso cuando hay una versión más nueva publicada en GitHub
  Releases, con el enlace a qué cambia y cómo actualizar (`sudo bash install.sh` con Docker, `sudo jzpass-actualizar`
  sin Docker). Solo informa: no descarga ni cambia nada. La consulta se guarda una hora; sin internet no muestra
  nada. La versión instalada se ve al pie del panel. Necesita salida a internet hacia `api.github.com`.

### Agregado (anuncios generales con firma de recibido)
- Módulo **Notificaciones** en el panel (solo administrador): publicar un anuncio (título y mensaje) que les llega
  a todos los usuarios activos en ese momento. Listado de 10 por página con vistos y firmados de cada anuncio,
  botón **Anular** (deja de mostrarse a los empleados; el registro se conserva) y **Ver detalles**: tabla
  deslizable de quién lo vio y quién lo firmó, con búsqueda y filtro (firmaron / vieron sin firmar / no lo
  vieron), y **Descargar Reporte** (CSV `;` con fecha de visto, fecha de firma e IP de la firma).
- En la pantalla del empleado, arriba del fichaje, **Avisos de la empresa**: los 3 más nuevos sin firmar (el resto
  con "Ver todos"). **Ver más** despliega el mensaje y registra el visto (la primera vez); **Aceptado / Recibido**
  pide la contraseña del empleado (para que no sea un clic sin querer), registra la firma con fecha, hora e IP y
  saca el aviso de la lista. Hasta 5 intentos de firma por minuto y por sesión.
- Tablas nuevas `anuncios` y `anuncio_lecturas` (se crean solas al arrancar). Rutas en `routers/anuncios.py`.

### Corregido (seguridad)
- `esc()` de `index.html` y `dashboard.html` no escapaba nada (cada carácter se reemplazaba por sí mismo desde
  septiembre): un motivo de solicitud o un nombre con HTML se ejecutaba en el panel. Ahora escapa `& < > ' "`.

### Cambiado (instaladores sin Caddy)
- `install.sh` (Docker) e `install-native.sh` ya no levantan ni instalan Caddy: instalan JZPass y lo dejan
  escuchando por http en su puerto (8000 con Docker, 8020 sin Docker) de todas las interfaces (`JZPASS_BIND` lo
  cambia). El HTTPS lo pone el proxy del servidor. Al terminar muestran dónde quedó escuchando, la dirección
  pública (`JZPASS_DOMAIN`, que queda en `ALLOWED_ORIGINS`) y el token inicial. `JZPASS_PROXY_IP=<IP>` suma a
  `TRUSTED_PROXIES` la IP de un proxy que esté en otro equipo. Se saca el servicio `caddy` y su perfil `https`
  del compose. `JZPASS_HTTPS`, `JZPASS_IP`, `JZPASS_HTTPS_PORT` y `JZPASS_CADDY` se ignoran con un aviso.

### Cómo migra una instalación existente
- Con Docker: volver a correr `sudo bash install.sh` en la carpeta de la instalación. Respalda la base, saca el
  contenedor `jzpass_caddy` (`docker rm -f`), la carpeta `caddy/` y las claves que ya no se
  usan del `.env` (`CADDY_*`, `JZPASS_HTTPS`, `JZPASS_IP`, `COMPOSE_PROFILES=https`), y la app pasa a escuchar en
  `0.0.0.0` (un `APP_BIND=127.0.0.1` puesto a mano sin Caddy se respeta). Los volúmenes de certificados de
  Caddy no se borran solos: el instalador muestra el `docker volume rm`. Una instalación anterior a Caddy
  (2.5.1, sin esas claves) se actualiza igual que siempre.
- Sin Docker: volver a correr `sudo ./install-native.sh` desde el clon (el actualizador solo cambia el código y
  avisa si el servicio sigue escuchando solo en `127.0.0.1`). Un Caddy configurado por una versión anterior no
  se desinstala (puede usarlo otra app): el instalador avisa cómo sacarlo.

## 2.6.0 — 2026-10-06

Tag `v2.6.0`, publicado en GitHub Releases. Junta los cambios posteriores a 2.5.1.

### Agregado (HTTPS en la instalación con Docker)
- `install.sh` configura HTTPS: levanta un contenedor de Caddy (`jzpass_caddy`, perfil `https` del compose)
  delante de la app. Con dominio (`JZPASS_DOMAIN=rrhh.empresa.com`, o contestando la pregunta) saca el
  certificado solo; sin dominio usa la IP del servidor con la CA local de Caddy y deja el certificado raíz en
  `caddy/ca-local.crt`. Si el 443 ya está en uso, queda en el primero libre entre 8443, 9443 y 10443. Al terminar
  muestra un aviso con la dirección y qué hacer con el certificado. Sin HTTPS no se podía iniciar sesión desde
  otra PC ni fichar con el GPS del celular. `JZPASS_HTTPS=no` lo desactiva.
- Al actualizar respalda la base en `backups/` antes de reconstruir, y sigue con la versión recién bajada del
  propio instalador. Una instalación nueva deja la app escuchando solo en el servidor (se entra por Caddy).
- Ya no instala el `docker-compose` viejo por separado: usa el plugin `docker compose` del Docker oficial.

### Cambiado (instalación sin Docker)
- `install-native.sh` rehecho con el mismo esquema que Tracker360 y JZTravell (Debian 12/13, Ubuntu 24.04):
  cada versión en su propia carpeta con su entorno de Python (`/opt/jzpass/releases`), los adjuntos aparte en
  `/var/lib/jzpass/uploads` (no se tocan al actualizar), código de solo lectura para el servicio y HTTPS con
  Caddy por dominio (certificado automático) o por la IP del servidor (antes usaba un nombre de prueba en
  `/etc/hosts`). Instala las dependencias sin compilar, verificando los hashes. Ya no apaga Apache: si ocupa el
  puerto 80, Caddy atiende solo HTTPS. Antes de seguir comprueba que la base acepte la clave del `.env`.
- Una instalación nativa anterior se pasa sola a este esquema al volver a correr el instalador, conservando la
  base, los secretos, el puerto, el dominio y los adjuntos.

### Agregado
- Actualizador `sudo jzpass-actualizar` (`--buscar`, `--volver`): arma la versión nueva aparte, respalda la
  base, cambia y verifica que responda; si no responde, vuelve sola a la anterior y, si el esquema cambió,
  restaura la base como estaba.
- `.gitattributes`: los scripts de Linux siempre con finales de línea LF.

## 2.5.1 — 2026-10-05

### Cambiado
- Reportes de asistencia (resumido y detallado): los empleados salen ordenados por nombre. Antes el orden
  dependía de la base y podía cambiar entre una descarga y otra.

### Corregido
- Barra lateral (2.5.0): con la barra cerrada no se veían los iconos de los módulos (el navegador centraba
  icono + nombre dentro del botón y el icono quedaba afuera). Ahora se ven cerrada, abierta y en el celular.
- El inicio de sesión informaba rol "empleado" (2) a los administradores (rol 0). La pantalla no lo usaba
  (toma el rol de otro lado), así que no cambia nada para el usuario; queda correcto para quien lo consulte.

## 2.5.0 — 2026-10-05

### Agregado
- Reporte de asistencia resumido o detallado. El resumido es el de siempre (una fila por empleado, con días
  trabajados, llegadas tarde, faltas, horas y vacaciones). El detallado muestra día por día cada jornada:
  estado (trabajado, falta, feriado, domingo o el concepto de la licencia), ingreso, salida (marcando cuando
  es estimada porque no se fichó), horas, llegada tarde, medio franco y los motivos. Los dos usan el mismo
  cálculo, así que los totales del detallado coinciden con el resumido.
- El reporte se puede sacar para un empleado en particular (o para todos, como hasta ahora), filtrando la
  lista por sucursal. El archivo lleva el tipo y el DNI en el nombre.

### Cambiado
- Barra lateral del panel igual que la de Tracker360: angosta con los iconos y, al pasar el mouse, se
  despliega con el nombre de cada sección. En el celular se abre con el botón de menú y muestra los nombres.

### Corregido
- Conceptos de solicitud: ya no se puede crear uno sin nombre (el panel avisa y el servidor lo rechaza;
  antes quedaba un concepto vacío en la lista). El botón "Añadir Parámetro" se bloquea mientras guarda,
  para no crearlo dos veces con un doble clic.

## 2026-09-30

### Cambiado
- Los tests automáticos ya no forman parte del repositorio: se mantienen aparte, fuera del
  código del sistema. No cambia nada del funcionamiento.
