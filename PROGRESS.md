# PROGRESS — Homelab Hub

Última actualización: 2026-12-13 ~17:00 Europe/Madrid. Módulos 1–7 completos y verificados; el 7 (Esquema SQL) se añadió a petición del usuario tras cerrar el goal.

## Fases
- [x] Fase 0 — Infraestructura (LXC 202, firewall, Docker, espejo, Caddy+Authelia)
- [x] Fase D — Sistema de diseño (SPEC §6) — hecha 2026-12-12 23:xx Madrid
- [x] Fase 1 — PDFs (/pdf) — backend (`app/routers/pdf.py`, `app/services/pdfops.py`, `app/uploads.py`), vista `web/static/js/views/pdf.js`; verificado con pytest (95 OK, incluye allowlist por IP, magic bytes, rangos, path traversal) y `tools/e2e_pdf.py` (subir, unir, descargar, errores)
- [x] Fase 2 — YouTube a MP3 (/ytmp3) — `app/services/ytqueue.py` (validación/canonización de URL, cola con workers, TTL), `app/routers/ytmp3.py`, vista `views/ytmp3.js`; 75 tests propios (URLs, path traversal, TTL, cola, errores); e2e real con yt-dlp 2026.12.06: «Me at the zoo» → MP3 válido (ID3, 128 kbps, 19 s); actualización sin rebuild probada
- [x] Fase 3 — Calendario + webhook de Grafana (/calendar) — `routers/{calendar,webhooks}.py`, `services/notify.py` (SMTP con dry-run automático), `views/calendar.js` (mes/semana/agenda, CRUD, panel de alertas); 52 tests nuevos (token en ambas cabeceras, fail-closed, dedupe por fingerprint, firing/resolved, SMTP simulado y caído, CRUD y validación); e2e Playwright en escritorio y móvil (evento alta/edición/borrado, alerta por webhook, sin errores de consola). Bug real hallado y corregido: `database is locked` en WAL con `BEGIN` diferido (ahora `BEGIN IMMEDIATE`, test de regresión)
- [x] Fase 4 — Calistenia Pro (/calisthenics) — `services/{cali_data,calisthenics}.py` (7 líneas de progresión, nivel actual/siguiente objetivo, lastre mínimo, rutinas deterministas por día/foco), `routers/calisthenics.py`, `views/calisthenics.js` (mapa, evaluación, rutina→registro, registro, progreso con gráficas SVG); 44 tests; e2e Playwright escritorio+móvil (20 comprobaciones, sin errores de consola)
- [x] Fase 5 — Gastos (/expenses) — `services/expenses_svc.py` (céntimos enteros, periodicidad con día ancla, resumen mensual, fijo vs variable, comparativa, renovaciones, cargo automático al vencer, renovaciones en el calendario), `routers/expenses.py`, `views/expenses.js`; 57 tests; e2e Playwright escritorio+móvil (26 comprobaciones, sin errores de consola). Retoques visuales en CSS común: gráficas ≤720 px y KPI compactos en móvil
- [x] Fase 6 — Ops Hub (/ops) — Snippets y runbooks (`routers/ops.py`, Markdown→DOM seguro en `web/static/js/md.js`, sin innerHTML) y Log-Lens (`routers/logs.py`, `services/logparse.py`: lectura inversa paginada con tope de escaneo, fuentes `LOG_SOURCES` solo lectura + API `/api/ops/logs/ingest` con token); 61 tests + e2e Playwright escritorio+móvil (46 comprobaciones, incl. prueba de XSS sin ejecución). Bug hallado y corregido: regex global compartida en llamadas recursivas del renderizador (bucle infinito)
- [x] Fase P — Pulido visual final — todos los módulos usan el CSS/JS compartido (sin estilos sueltos); revisión de capturas 1440×900 y 390×844 (vacío y con datos) módulo a módulo; correcciones: gráficas ≤720 px, KPI compactos en móvil, horas locales en alertas/snippets, clases compartidas nuevas. Capturas finales en `docs/screenshots/` (34, `tools/screenshots.py`), enlazadas en el README
- [x] Fase 7 — Verificación final, README y portal — pytest 388 OK, /health 200, 6 vistas sin errores de consola (`tools/check_views.py`), `docker compose build` sin errores, espejo al día y sin secretos, enlaces del portal publicados. Pendiente de tu OK: acceso final tras login en Authelia y alerta real de Grafana (ver Bloqueos)
- [x] Módulo 7 — Esquema SQL (/sqlviz) — `routers/sqlviz.py`, `services/sqlschema.py` (analizador de texto, no ejecuta nada), migración 007 (`sql_scripts`), vista `views/sqlviz.js` (diagrama SVG propio, arrastrar/zoom/pellizco, detalle, recomendaciones en `<details>` cerrado), `tests/test_sqlviz.py`, `tools/e2e_sqlviz.py`, ejemplo `docs/ejemplo-tienda.sql`, capturas `docs/screenshots/sqlviz-*`
- [x] Módulo 8 — Quitar fondo (/bgremove) — `services/bgengine.py` (motor: métodos, comprobación, cadena auto), `services/bgremove.py` (trabajos, TTL, modelos con sha256), `routers/bgremove.py`, migración 008, `views/bgremove.js`, `tests/test_bgremove.py`, `tools/e2e_bgremove.py`. Contenedor a 1536m por ONNX. Caducidad comprobada en vivo (fila y carpeta borradas <75 s tras vencer).
- [x] Snippets de diagnóstico de Ops Hub (2026-12-14) — `tools/seed_ops_snippets.py` (48 entre snippets y runbooks: sistema, servicios, puertos, nmap, red, disco, logs, seguridad, config…), idempotente, solo lectura (test que prohíbe comandos destructivos), `tools/e2e_ops_snippets.py`; vista previa de la lista sin marcas Markdown.

## Ampliación dic-2026 (2026-12-14) — OKs recibidos, infraestructura aplicada; el código lo hace el /goal
SPEC §7 actualizada con las decisiones del usuario (bloques DECIDIDO) y la infraestructura aplicada (§7.10). Sin código de módulos escrito todavía. **Orden del /goal (manda sobre las letras):** avisos → bandeja+QR (C) → barça (D) → meteo (B+E) → radar (F) → eventos (G).
- [x] Infra de la ampliación (2026-12-14): ntfy en el 202 (`/opt/ntfy`, `192.168.1.202:8090`, deny-all, usuarios `hub` y `movil`, token en `.env`), `202.fw` IN 8090, vhosts `ntfy.lab` y `drop.lab` en Caddy, `exclude-path data/inbox` en el vzdump. Informe `informes/2026-12-14-hub-infra-avisos.md` del repo del homelab.
- [ ] Usuario: instalar la CA del lab en el iPhone, confiar en ella, instalar ntfy y suscribirse a `hub-test` (`docs/avisos-iphone.md`); probar con `/root/homelab/hub-infra/ntfy-prueba.sh` en el 200.
- [x] Fase A — Avisos (2026-12-14 22:05 Madrid): `services/push.py` (ntfy, silencio 23:00–07:30, excepción de partido solo con modo partido, dedupe, resumen al acabar el silencio, dry-run), `services/scheduler.py` (tareas con última ejecución y errores, visibles en /ops → Tareas), `routers/settings.py`, vistas `/settings` y pestaña Tareas. 20 tests nuevos, suite completa en verde. Verificado con ntfy real: el usuario `movil` recibe los avisos; silencio forzado → retenido; partido con modo ON suena, OFF se suprime; resumen único. Falta solo que el usuario confirme que llega al iPhone.
- [ ] Fase B — Meteo básica (lluvia matinal, powder en La Molina/Masella/Grandvalira/Pal Arinsal con 20 cm/24 h, 13 estaciones de consulta, diario de esquí) — depende de A
- [x] Fase C — Bandeja móvil↔PC (2026-12-14 22:50 Madrid): `services/inbox_svc.py`, `routers/inbox.py`, página móvil autocontenida `web/inbox_m/` y vista `/inbox` con QR (segno). Tokens por dispositivo (hash, revocación inmediata, último uso), rate limit por IP y token, bloqueo por fallos, 100 MB/2 GB/200 elementos, caducidad 7 d, `drop.lab` solo ve `/inbox/m/*`. 49 tests nuevos; e2e con QR decodificado y flujo en ambos sentidos; probado por `drop.lab` real a través de Caddy. Falta que el usuario lo pruebe con el iPhone (necesita la CA y Tailscale).
- [ ] Fase D — FC Barcelona (football-data.org + TheSportsDB, prueba de API-Football, `.ics`, sin spoilers, registro de cobertura) — claves pendientes del usuario: `FOOTBALL_DATA_TOKEN`, `API_FOOTBALL_KEY`
- [ ] Fase E — Meteo avanzada (pistas, aludes, carreteras C-16/C-17/N-260/N-152/N-145/C-14 + N-230/C-28/C-13/L-500) — auditoría de cobertura previa; clave `METEOFRANCE_API_KEY` pendiente del usuario; Andorra «no disponible»
- [ ] Fase F — Radar (perfil por categorías, grupos B/C1, Cataluña y estatal; sin NIE/renta/notas)
- [ ] Fase G — Eventos tech (presenciales en Barcelona + CTF online)
Bloqueos para el /goal: ninguno para las fases A, B, C y G; D y E funcionan «degradadas» hasta que el usuario cree las claves.
Estado previo (2026-12-14 20:30 Madrid): cron 03:30 UTC activo; 202 en «Mensual todos»; 436 tests en verde; /health 200; 202 con 16 GB libres y ~1,8 GB de RAM disponible.

## Cambio de alcance (2026-12-12, noche)
- Añadida la sección 6 del SPEC (diseño y acabado). Orden: esqueleto/PDFs en curso → **Fase D (sistema de diseño) ya** → seguir módulos → **Fase P** antes de la verificación final. Estado: esqueleto de la app y backend de PDFs escritos, tests en ajuste; la UI actual es provisional (azul) y se reemplaza en la Fase D.

## Sistema de diseño (Fase D, [x])
- Tokens: `web/static/css/tokens.css` (único archivo de variables; solo acento `--red`). Fuentes autoalojadas woff2 (`web/static/fonts/`, @fontsource 5.3.1 con integridad npm verificada, SIL OFL): Anton + JetBrains Mono 300/400/700. CSS compartido: `web/static/css/app.css`; componentes JS: `web/static/js/ui.js` (pageHead, card, button, field, toggle, seg, dropzone, dataTable con orden/filtro, modal/confirmDialog, toast, emptyState, skeleton, errorBox, iconos SVG propios, gráficas SVG rojo/grises). Galería: `/design`. Los módulos no llevan estilos propios.
- Verificación: `tools/visual_check.py BASE OUT [rutas]` (Playwright headless desde el 200: capturas 1440×900 y 390×844, falla con errores de consola/red o scroll horizontal) + interacciones (colapsar barra, modal, menú móvil). Resultado: 0 problemas en `/`, `/pdf` y `/design` en ambos tamaños; capturas revisadas a mano (se corrigió botón de menú visible en escritorio, huecos en rejillas, texto de gráficas diminuto, etiqueta cortada).
- Despliegue de pruebas: `docker compose --env-file /srv/homelab-hub/.env up -d --build` en `/opt/homelab-hub` (contenedor `homelab-hub`, healthy; `curl :8080/health` → 200). Venv de tests: `/opt/hub-venv` (`python -m pytest`).

## Notas de YouTube a MP3
- yt-dlp reciente necesita un runtime JS para YouTube: se instala **Deno** vía el paquete PyPI `deno` (en el venv de la imagen) y se pasa `--js-runtimes deno`. Versiones en la imagen: yt-dlp 2026.12.06, ffmpeg 7.1.6, deno 2.9.9.
- Actualizar yt-dlp SIN reconstruir: `docker exec homelab-hub pip install --no-cache-dir --target /data/tools -U "yt-dlp[default]"` (el código antepone `/data/tools` al PYTHONPATH de cada descarga; no hace falta reiniciar). Volver a la versión de la imagen: borrar `/srv/homelab-hub/data/tools`.
- Temporales en `/srv/homelab-hub/tmp/ytmp3/<job>/`, borrados a los `YT_TTL_MINUTES` (60 por defecto); la limpieza corre cada minuto.

## Dónde está todo
- **LXC 202 `hub`** — 192.168.1.202 (estática), Debian 12, unprivileged, nesting=1 + keyctl=1, 2 núcleos, 2048 MB + 512 MB swap, rootfs 24 GB (local-lvm), onboot. Entra en el job de backup «Mensual todos» (`all`). Acceso de administración: `ssh pve 'pct exec 202 -- …'` (el 200 también puede por SSH, `202.fw` IN 22 desde .200; sin claves de root configuradas aún).
- **Repo principal:** `/opt/homelab-hub/` (rama `main`, sin remoto; historial movido desde el 102, commit raíz `7e0e061`).
- **Datos/tmp/.env:** `/srv/homelab-hub/{data,tmp}` (uid 10001, 750) y `/srv/homelab-hub/.env` (root, 600; `TZ`, `WEBHOOK_TOKEN`, `LOG_TOKEN`). Compose con rutas absolutas y `--env-file /srv/homelab-hub/.env`.
- **Espejo de solo lectura en el 102:** `/var/www/portfolio/proyectos/homelab-hub/` = `https://web.lab.home.arpa/index.php?dir=proyectos` (tras Authelia). Mecanismo: hook `post-commit` → `/usr/local/bin/hub-mirror` (rsync/SSH, clave `/root/.mirror/ed25519`, host key del 102 fijada en `/root/.mirror/known_hosts`) → usuario `hubmirror` del 102 (`rrsync -wo` en ese directorio, `from=192.168.1.202`). Excluye `/.git /.env /data /tmp`, BDs, PDFs, MP3, `node_modules`, `__pycache__`. Log: `/var/log/hub-mirror.log`. Los hooks no se versionan (si se reclona el repo hay que recrearlo). En el 102: `10-portal.conf` con `AllowUsers portalpush hubmirror` (copia `/root/10-portal.conf.bak-20261212`) y regla IN 22 desde .202 en `102.fw` (copia `/root/102.fw.bak-20261212-hubmirror` en el host).
- **Proxy:** `https://hub.lab.home.arpa` → `192.168.1.202:8080` (Caddy en atlas, `import authelia`, sin `proxy_auth`) y regla `two_factor` para `hub.lab.home.arpa` en Authelia. Sin login → 302 a `auth.lab` (comprobado; con la app aún sin desplegar, tras el login daría 502). DNS: el wildcard `*.lab.home.arpa` de AdGuard ya lo cubre; certificado de la CA `lab` automático. Copias en atlas: `Caddyfile.bak-hub-20261212-2146` y `configuration.yml.bak-hub-20261212-2146`; snapshot `pre-claude-20261212-2139` de la VM 100. Authelia no admite recarga de `access_control` en caliente: se reinició (cierra sesiones).
- **Firewall `202.fw`** (policy DROP): IN 8080 solo desde .104, .105 y .200; IN 22 e ICMP solo desde .200; OUT: DNS 1.1.1.1/9.9.9.9, TCP 80/443 y SSH a .103; red privada bloqueada. **587 cerrado: correo en dry-run.** IPv6 desactivado dentro.
- **Software instalado en el 202:** Docker CE 29.10.2 + compose v5.8.1 (repo oficial, huella de la clave comprobada), ffmpeg 5.1.9, Python 3.11.2, pytest 7.2.1, git, rsync, sqlite3 (probado `docker run hello-world`).
- **Puerto:** 8080 libre en el 202 (no hay otro servidor web allí).
- **Allowlist por IP en la app:** definida en `SPEC.md` §0 (.104 y .200 todo; .105 solo `POST /api/webhooks/grafana`; `/health` para todos; resto 403) con tests obligatorios.

## Portal (accesos directos)
- Se definen en `enlaces:` de `/root/homelab/portal/topologia.yaml` (LXC 200, repo `homelab-admin`), formato `- {nombre: "X", url: "https://…/"}`; sin iconos ni estilos por enlace (`static/app.js` los pinta todos igual en `nav.links`). `gen.py` (timer `portal-gen`, 5 min) los vuelca a `status.json` y lo sube por rsync al 102. Antes de editar: `cp portal/topologia.yaml portal/topologia.yaml.bak-<ts>`; commit en el repo del homelab. Las sondas están en el mismo fichero (`sondas:`); falta añadir la de `hub.lab` cuando la app responda.

## Decisiones
- Webhook de Grafana por IP interna con token (sin bypass en Authelia); la allowlist limita .105 a esa ruta.
- Usuario de la app en el contenedor: uid/gid 10001. Sesiones de Authelia: todo `hub.lab` exige two_factor.
- `web.lab.home.arpa` queda protegido tal como está (decisión del usuario).

## Pendientes fuera del Hub (no tocar esta noche, decisión del usuario)
- Error del último vzdump del 102 («`/root/vzdump-copia-prueba.sh job-end` failed: exit code 1», envoltorio de prueba del hook).
- 10 paquetes pendientes de actualizar en el host `pvt`.

## Bloqueos
- Con OK/acción del usuario: (1) comprobar el acceso por `https://hub.lab.home.arpa` iniciando sesión con 2FA (sin sesión todas las rutas dan 302 a Authelia y, desde la IP de Caddy, el upstream responde 200); (2) alerta de prueba real de Grafana: crear el contact point (ver README) con `WEBHOOK_TOKEN`; (3) SMTP (587 cerrado, dry-run); (4) el usuario debe borrar los restos en el 102: `pct exec 102 -- rm -rf /var/www/portfolio/proyectos/homelab-hub/.git /srv/homelab-hub` si siguen ahí.
- (histórico) Ninguno. Correo SMTP: dry-run hasta que el usuario lo configure (el 587 está cerrado en `202.fw`).
- Con OK del usuario más adelante: alerta real de Grafana, acceso final por el proxy con la app desplegada.

## Verificaciones
- 2026-12-12: curl sin sesión → `web.lab`, `web.lab/index.php?dir=proyectos` y `hub.lab` dan 302 a `auth.lab`; portal, auth, grafana, vault, pve y test igual que antes.
