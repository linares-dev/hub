# Homelab Hub: especificación

Suite web self-hosted de utilidades para el homelab. Monorepo modular que arranca con un solo comando de Docker Compose y se despliega en un LXC dedicado: el 202 `hub` (192.168.1.202, Debian 12 unprivileged, nesting=1 y keyctl=1, 2 núcleos, 2 GB RAM + 512 MB swap, 24 GB; incluido en el job de backup «Mensual todos»).

## 0. Infraestructura y límites
- Repo principal en `/opt/homelab-hub/` del LXC 202 (git, rama `main`, sin remoto). Datos, temporales y .env real en `/srv/homelab-hub/` del mismo LXC (`data/`, `tmp/` y `.env` con chmod 600; fuera del repo). docker-compose.yml usa rutas absolutas para los volúmenes y --env-file /srv/homelab-hub/.env (documéntalo).
- Espejo de solo lectura en el LXC 102 (`web`): `/var/www/portfolio/proyectos/homelab-hub/` (lo que muestra https://web.lab.home.arpa/index.php?dir=proyectos, detrás de Authelia). Lo sincroniza el hook `post-commit` del repo (`/opt/homelab-hub/.git/hooks/post-commit` → `/usr/local/bin/hub-mirror`, rsync por SSH con la clave `/root/.mirror/ed25519` hacia el usuario `hubmirror` del 102, restringido con `rrsync -wo` a ese directorio y a la IP .202). Excluye `.git`, `.env`, `data`, `tmp`, BDs, PDFs y MP3. Los hooks no se versionan: documéntalo en el README.
- Nunca dejes secretos, la BD, los PDFs ni los MP3 en el repo ni en el espejo proyectos/, aunque web.lab.home.arpa esté detrás de Authelia.
- Docker en un LXC necesita nesting=1 (y keyctl=1 si el contenedor es unprivileged); el 202 ya los tiene. Cualquier cambio en el host Proxmox, el proxy inverso, Authelia, AdGuard (dns1/dns2), la CA local o la configuración de backups requiere mi OK previo. Excepción: tienes mi OK para editar los accesos directos de portal.lab.home.arpa (sección 4).
- Bajo /goal: si algo necesita mi OK, anótalo como bloqueo en PROGRESS.md y sigue con lo que no dependa de ello. No te quedes esperando en bucle.
- La app NO tiene login propio: solo será accesible a través del proxy con Authelia (propón un nombre tipo hub.lab.home.arpa, con registro en ambos AdGuard y certificado de la CA local). **Hecho (2026-12-12):** `hub.lab.home.arpa` → `192.168.1.202:8080` (vhost de Caddy en atlas con `import authelia` y regla `two_factor` en Authelia); el wildcard `*.lab.home.arpa` de AdGuard y la CA `lab` de Caddy ya cubren DNS y certificado. El puerto 8080 está libre en el 202.
- Webhook de Grafana: no puede pasar el 2FA. Protégelo con un token (cabecera Authorization: Bearer o X-Webhook-Token, valor en .env, comparación en tiempo constante) y haz que Grafana lo llame por IP interna, o usa un bypass en Authelia SOLO para /api/webhooks/grafana. Elige la opción más simple y segura y justifícala en 1 línea. **Decidido:** Grafana (orion, .105) llama directamente a `http://192.168.1.202:8080/api/webhooks/grafana` con token, sin bypass en Authelia (la allowlist por IP de abajo limita a .105 a esa única ruta).
- Firewall del 202 (`202.fw`, policy DROP): entrada TCP 8080 solo desde .104 (Caddy), .105 (Grafana) y .200 (pruebas); SSH e ICMP solo desde .200; salida solo DNS 1.1.1.1/9.9.9.9, TCP 80/443 y SSH a .103 (espejo); toda la red privada bloqueada. **El 587 (SMTP) está cerrado a propósito: el correo se queda en dry-run hasta que el usuario lo configure.**
- Allowlist por IP de origen en la app (middleware FastAPI, antes de cualquier router; la IP es la del socket, no se confía en `X-Forwarded-For` salvo que venga de .104): `.104` y `.200` acceden a todo; `.105` solo a `POST /api/webhooks/grafana` (más el token); `/health` para todos; cualquier otro caso → 403. Hacen falta tests de la allowlist (cada IP × ruta, cabecera `X-Forwarded-For` falsificada, método incorrecto) y las IPs deben ser configurables en `.env`.
- Git: un commit por fase y commits intermedios frecuentes (al menos cada tarea cerrada) para que un corte en cualquier momento no pierda trabajo. No hagas push a ningún remoto sin mi OK.

## 1. Reglas de trabajo
- Hora límite: el trabajo termina el 2026-12-13 a las 11:30 (hora de Madrid). Empieza CADA turno ejecutando y mostrando `TZ=Europe/Madrid date`. No empieces una tarea que no puedas terminar y commitear antes de las 11:30. A partir de las 11:30 no hagas trabajo nuevo: commit de lo que haya, PROGRESS.md actualizado y un resumen de estado (hecho, pendiente, bloqueos).
- Sin relleno: no expliques teoría ni pegues código en el chat. Al cerrar cada fase, 1-2 líneas de estado Y la salida resumida de los comandos de verificación (un evaluador solo ve lo que aparece en la conversación).
- PROGRESS.md: checklist de fases ([ ], [~], [x]), archivos clave, decisiones, bloqueos y último comando de verificación con su resultado. Léelo al empezar cada turno y actualízalo antes de cambiar de fase.
- Fases: completa y verifica un módulo antes del siguiente. No reescribas módulos marcados [x] salvo para corregir un bug de la verificación (anótalo).
- Control de bucles: si algo falla 2 veces seguidas por la misma causa, cambia de enfoque o simplifica; si sigue bloqueado, anótalo y pasa a lo siguiente.
- Stack: SPA modular (HTML/CSS/JS o Vite + Vanilla JS), tema oscuro, responsiva, barra lateral, cero CDNs externos (las librerías van empaquetadas en local; mejor SVG/canvas propio si es sencillo). Backend con Python + FastAPI, un router por módulo, SQLite en modo WAL y migraciones simples versionadas. Zona horaria por defecto: Europe/Madrid (configurable).

## 2. Módulos (en este orden)
1. PDFs (/pdf): unir, dividir por rango, reordenar/rotar páginas, extraer texto e imágenes PNG/JPG a un solo PDF. Validar el tipo real del archivo (magic bytes).
2. YouTube a MP3 (/ytmp3): URL + calidad/bitrate con yt-dlp + ffmpeg. Allowlist de dominios de YouTube, sin playlists por defecto, subprocess con lista de argumentos (sin shell). Cola con concurrencia de 1-2, estado en tiempo real (polling o SSE) y limpieza de temporales por TTL configurable en .env. Comprueba si yt-dlp necesita ahora un runtime JS (p. ej. Deno) para YouTube; yt-dlp debe poder actualizarse sin reconstruir la imagen (o documenta cómo). Uso personal.
3. Calendario + Grafana (/calendar): vistas mensual, semanal y agenda para eventos y ventanas de mantenimiento. POST /api/webhooks/grafana compatible con Grafana Unified Alerting: registra cada alerta (dedupe por fingerprint, distingue firing/resolved) y envía correo SMTP configurable en .env, con dry-run automático si no hay SMTP.
4. Calistenia Pro (/calisthenics): evaluación inicial (movimientos, holds, reps, lastre), mapa de progresión por habilidades (nivel actual y siguiente objetivo), generador de rutinas por día/foco y registro de sesiones/marcas con gráficas de progreso.
5. Gastos (/expenses): ingresos, gastos por categoría y suscripciones recurrentes. Resumen mensual, comparativa visual, gasto fijo vs. variable y alertas de próximas renovaciones (opcionalmente también como eventos del calendario). Importes en céntimos (enteros), EUR por defecto.
6. Ops Hub (/ops), con dos pestañas:
   - Snippets & Runbooks: buscador con etiquetas, Markdown renderizado y sanitizado contra XSS, copiar en un clic, CRUD en SQLite.
   - Log-Lens: filtros por nivel (ERROR/WARN/INFO), servicio, texto y fechas. Lee logs montados en solo lectura (rutas concretas en .env/compose, nunca /var/log entero) o recibe entradas por API protegida con token. Nunca ejecuta comandos del sistema desde el navegador. Lectura paginada, sin cargar archivos enteros en memoria.

7. Esquema SQL (/sqlviz), añadido el 2026-12-13 a petición del usuario: subida de un script `.sql` (MySQL/MariaDB, PostgreSQL, SQLite) que se **guarda** y se **dibuja** como diagrama relacional (tablas con columnas y claves, relaciones N:1/1:1, arrastrar, zoom, selección con detalle). **Nunca ejecuta** el SQL: solo lo analiza como texto. Se puede **borrar desde la web** (con confirmación). Desplegable «Recomendaciones» (errores, avisos y mejoras del esquema) **cerrado por defecto**. Límites: `SQL_MAX_MB`, 50 scripts, binarios rechazados.
8. Quitar fondo (/bgremove), añadido el 2026-12-14 a petición del usuario: subida de una imagen (PNG/JPEG/WebP validada por magic bytes), eliminación local del fondo con varios métodos (ONNX en CPU y por color), comprobación automática del resultado, gestión de los fallos (mensaje, reintento con otro método), descarga PNG/WebP y borrado automático de original y resultado a los `BG_TTL_MINUTES`.

## 3. Despliegue y seguridad
- Dockerfile multi-stage slim; docker-compose.yml que arranca con docker compose up -d --build; puerto configurable (por defecto 8080, si está libre); usuario no-root; restart: unless-stopped; healthcheck contra /health; límites de memoria.
- Nombres de archivo sanitizados y rutas resueltas que deben quedar dentro del directorio permitido (anti path traversal). Validación estricta de entradas y URLs. Límite de subida configurable en .env.
- Cabeceras: X-Content-Type-Options: nosniff, Referrer-Policy: strict-origin-when-cross-origin, X-Frame-Options: DENY y CSP default-src 'self'.
- .env.example (dentro del repo) solo con placeholders; el .env real en /srv/homelab-hub/ y en .gitignore. Nada hardcodeado.
- Backups: script de copia en caliente de SQLite (sqlite3 .backup o la API de backup de Python) y propuesta para incluir /srv/homelab-hub/data en el backup del homelab (con mi OK). Documenta la restauración.

## 4. Verificación final y portal
- GET /health devuelve 200 y comprueba la BD.
- pytest en verde: webhook de Grafana en dry-run (con y sin token), CRUD de gastos, calistenia y snippets, operaciones PDF, validación de URLs de ytmp3 y path traversal.
- Las 6 vistas cargan sin errores de consola, comprobado con Playwright headless (no a ojo).
- docker compose build y arranque comprobados en el LXC.
- Ningún secreto ni dato dentro de proyectos/ (comprobado con un listado).
- Con mi OK: acceso a través del proxy + Authelia y una alerta de prueba real de Grafana.
- Portal (tienes mi OK): cuando la URL del Hub funcione a través del proxy, añade en portal.lab.home.arpa los accesos directos nuevos: uno a Homelab Hub y uno por módulo (/pdf, /ytmp3, /calendar, /calisthenics, /expenses, /ops), con el mismo formato, estilo e iconos que los accesos existentes. Haz una copia del archivo del portal antes de editarlo, no toques los accesos existentes y comprueba con curl que el portal sigue respondiendo 200 y muestra los enlaces nuevos. Si el Hub aún no es accesible por el proxy, anótalo como bloqueo y no añadas enlaces rotos.

## 5. README.md
Variables de entorno, comando de arranque, configuración del contact point de Grafana (con token), estructura del proyecto, cómo actualizar yt-dlp y cómo hacer y restaurar backups.

## 6. Diseño y acabado (obligatorio)
Objetivo: acabado premium, coherente y cuidado, no una plantilla genérica. Si en Claude Code tienes disponible la skill o plugin oficial frontend-design, úsala como guía, pero esta sección manda.

Identidad: sistema DEATHKWONDO adaptado a herramienta de uso diario: oscuro, técnico, con UN único acento rojo. Estética HUD/terminal sobria; la usabilidad va por delante del efecto.

Tokens (archivo único de variables CSS; no uses otros colores de acento):
--bg-0 #000000; --bg-1 #070708; --bg-2 #0b0b0d; --surface #0d0d0d; --line #2a2a2a; --line-red #3a1414; --red #FF2A2A (acento: acciones principales, estado activo, foco, LEDs); --red-hot #FF3A3A (hover); --text #e8e8e8; --text-2 #cfcfcf; --muted #8a8a8a (mínimo para texto legible); --deco #555555 (solo decoración, nunca información).
Para los estados usa el mismo sistema, sin colores nuevos: error = rojo, aviso = rojo con borde discontinuo o un icono, OK = texto claro con un LED gris o blanco. Gráficas: rojo para la serie principal y grises para el resto; nada de arcoíris.

Tipografía (autoalojada en woff2 con fontsource, font-display: swap, sin CDN): Anton para títulos de página y de módulo (mayúsculas, letter-spacing 3-6px); JetBrains Mono (300/400/700) para todo lo demás. Cuerpo de 15-16px; etiquetas de 11-13px en mayúsculas con letter-spacing 2-3px; números tabulares en tablas e importes.

Motivos (con moderación): encabezados tipo terminal en cada vista (> ls /pdf, > tail -f /logs…); tarjetas con fondo rojo al 4-7 %, borde --line-red y escuadras rojas en dos esquinas; scanlines/ruido con opacidad ≤ 0.04 solo en el fondo; un logo-retícula sencillo en SVG en la barra lateral. Como máximo un guiño informático por vista (p. ej. "it's always DNS" en el estado vacío de Log-Lens). Prohibido: emojis decorativos, fondos claros, barras de "nivel" con porcentajes, logos de marcas o personajes.

Sistema de componentes común (un solo CSS/JS compartido, no estilos sueltos por módulo): layout con barra lateral colapsable (iconos SVG propios + texto, estado activo en rojo) y header con breadcrumb; botones (primario, secundario, peligro, deshabilitado, cargando), inputs, selects, toggles y zonas de arrastre de archivos con estados hover/focus/error; tablas con orden y filtros; modales y confirmación para acciones destructivas; toasts; estados vacíos con texto útil y acción; skeletons de carga; mensajes de error claros. Espaciado en escala de 4px, radios pequeños (2-4px), transiciones de 120-200 ms.

Accesibilidad y calidad: contraste AA en todo el texto informativo; foco visible (contorno rojo) y navegación completa con teclado; respeta prefers-reduced-motion; responsive real con barra lateral convertida en menú en móvil; sin scroll horizontal en 390px.

Verificación visual (parte de cada módulo y de la verificación final): con Playwright, haz capturas de cada vista a 1440×900 y 390×844, en estado vacío y con datos de ejemplo. Ábrelas y revísalas tú mismo (alineación, jerarquía, espaciado, contraste, textos cortados, coherencia entre módulos) y corrige antes de marcar [x]. Guarda las capturas finales en docs/screenshots/ y enlázalas en el README.
