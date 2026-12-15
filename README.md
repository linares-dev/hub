# Homelab Hub

Suite web self-hosted de utilidades para el homelab: PDFs, YouTube a MP3, calendario con webhook de Grafana, calistenia, gastos y un Ops Hub (snippets/runbooks y visor de logs). Un único contenedor (FastAPI + SPA en JavaScript sin dependencias, cero CDNs), SQLite en modo WAL y estética DEATHKWONDO (negro con un único acento rojo).

La app **no tiene login propio**: solo es accesible a través del proxy con Authelia (`https://hub.lab.home.arpa`) y, además, filtra por IP de origen (ver «Seguridad»). Las especificaciones están en `SPEC.md` y el estado del trabajo en `PROGRESS.md`.

| Vista | Qué hace |
|---|---|
| `/pdf` | Unir, dividir por rango, reordenar/rotar, extraer texto e imágenes a un PDF (valida el tipo real por *magic bytes*). |
| `/ytmp3` | URL de YouTube → MP3 con yt-dlp + ffmpeg, cola (1–2 en paralelo), estado en vivo y borrado de temporales por TTL. |
| `/calendar` | Vistas mes/semana/agenda, eventos y ventanas de mantenimiento, alertas de Grafana y renovaciones de suscripciones. |
| `/calisthenics` | Evaluación inicial, mapa de progresión, rutinas por día/foco, registro de series y gráficas. |
| `/expenses` | Ingresos, gastos por categoría, suscripciones recurrentes, resumen mensual y avisos de renovación (importes en céntimos). |
| `/ops` | Snippets y runbooks (Markdown saneado, etiquetas, copiar en un clic) y Log-Lens (filtros por nivel, servicio, texto y fechas). |
| `/bgremove` | Quita el fondo de una imagen en el servidor, con comprobación automática, descarga PNG/WebP y borrado automático tras `BG_TTL_MINUTES`. |
| `/sqlviz` | Sube un script `.sql` (MySQL/MariaDB, PostgreSQL o SQLite), lo guarda y dibuja su esquema como diagrama relacional con recomendaciones. **Nunca lo ejecuta.** Se puede borrar desde la web. |

## Arranque

Los datos, los temporales y el `.env` real viven **fuera** del repo y de cualquier carpeta servida, en `/srv/homelab-hub/`:

```bash
mkdir -p /srv/homelab-hub/{data,tmp,logs}
chown 10001:10001 /srv/homelab-hub/data /srv/homelab-hub/tmp          # usuario no-root del contenedor
cp .env.example /srv/homelab-hub/.env && chmod 600 /srv/homelab-hub/.env
# edita /srv/homelab-hub/.env: genera WEBHOOK_TOKEN y LOG_TOKEN con
#   python3 -c "import secrets;print(secrets.token_urlsafe(32))"
docker compose --env-file /srv/homelab-hub/.env up -d --build
curl -fsS http://127.0.0.1:8080/health        # {"status":"ok","db":"ok","schema":N}
```

`docker-compose.yml` usa rutas absolutas (`/srv/homelab-hub/data`, `/tmp`, `/logs` en solo lectura) y `env_file: /srv/homelab-hub/.env`. El contenedor corre como `10001`, con sistema de ficheros de solo lectura, sin capacidades, 1 GB de memoria, `restart: unless-stopped` y *healthcheck* contra `/health`. El puerto se cambia con `HUB_PORT`.

## Variables de entorno (`.env`)

| Variable | Por defecto | Descripción |
|---|---|---|
| `TZ` | `Europe/Madrid` | Zona horaria de la app (calendario, alertas, logs). |
| `HUB_PORT` | `8080` | Puerto publicado en el host. |
| `ALLOW_FULL_IPS` | `192.168.1.104,192.168.1.200` | IPs con acceso total (Caddy y pruebas). |
| `ALLOW_WEBHOOK_IPS` | `192.168.1.105` | IPs que solo pueden hacer `POST /api/webhooks/grafana`. |
| `WEBHOOK_TOKEN` | — | Token del webhook de Grafana (obligatorio; vacío = el webhook rechaza todo). |
| `LOG_TOKEN` | — | Token de `POST /api/ops/logs/ingest` (vacío = rechaza todo). |
| `MAX_UPLOAD_MB` | `50` | Límite de subida por petición. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TO`, `SMTP_STARTTLS` | vacío / `587` / `1` | Correo de alertas. Sin `SMTP_HOST` (o sin `SMTP_FROM`/`SMTP_TO`) queda en **dry-run**: se registra en `mail_log` y no se envía. `SMTP_TO` admite varios destinos separados por comas. |
| `YT_TTL_MINUTES` | `60` | Minutos que se conserva un MP3 antes de borrarlo. |
| `YT_CONCURRENCY` | `1` | Descargas simultáneas (máx. 2). |
| `YT_TIMEOUT_MINUTES` | `15` | Tiempo máximo de una descarga. |
| `YT_TOOLS_DIR` | `<data>/tools` | Dónde se instala un yt-dlp actualizado (ver más abajo). |
| `LOG_SOURCES` | vacío | Ficheros de log para Log-Lens: `nombre=/ruta/fichero.log;otro=/ruta/otro.log`. Rutas concretas montadas en solo lectura (el compose monta `/srv/homelab-hub/logs` en `/logs:ro`); nunca `/var/log` entero. |
| `LOG_MAX_SCAN_MB` | `16` | Tope de lectura por petición de Log-Lens. |
| `SQL_MAX_MB` | `10` | Tamaño máximo de un script SQL (nunca más que `MAX_UPLOAD_MB`). |

## Contact point de Grafana (con token)

Grafana (Unified Alerting) → *Alerting → Contact points → Add contact point*:

- **Integration:** Webhook
- **URL:** `http://192.168.1.202:8080/api/webhooks/grafana` (IP interna del LXC; Grafana en `192.168.1.105` está permitida *solo* para esta ruta, sin pasar por Authelia)
- **HTTP Method:** POST
- **Authorization Header – Scheme:** `Bearer`, **Credentials:** el valor de `WEBHOOK_TOKEN` (también vale la cabecera `X-Webhook-Token: <token>`)

El token se compara en tiempo constante. Cada alerta se registra una vez por *fingerprint*; un cambio `firing` ⇄ `resolved` cuenta como novedad y genera un evento en el calendario y un correo (o dry-run). Las repeticiones idénticas se cuentan pero no avisan. Prueba manual:

```bash
curl -sS -X POST http://192.168.1.202:8080/api/webhooks/grafana \
  -H "Authorization: Bearer $WEBHOOK_TOKEN" -H 'Content-Type: application/json' \
  -d '{"alerts":[{"status":"firing","labels":{"alertname":"prueba","severity":"warning"},"annotations":{"summary":"alerta de prueba"},"startsAt":"2026-12-13T10:00:00Z","fingerprint":"prueba-1"}]}'
```

## Log-Lens

- **Ficheros:** configura `LOG_SOURCES` y coloca (o monta, solo lectura) los ficheros bajo `/srv/homelab-hub/logs`. Se entienden líneas ISO 8601, syslog y JSON por línea. La lectura es de más reciente a más antigua, por páginas, sin cargar el fichero entero (tope `LOG_MAX_SCAN_MB` por petición; si se alcanza, «Seguir buscando» continúa por lo más antiguo).
- **API:** `POST /api/ops/logs/ingest` con `Authorization: Bearer $LOG_TOKEN` (o `X-Log-Token`) y `{"entries":[{"message":"…","level":"ERROR|WARN|INFO","service":"…","ts":"ISO 8601 opcional"}]}` (máx. 500 por petición; se conservan las últimas 100 000). Aparece como fuente `api`. Solo accesible desde las IPs de acceso total.
- Nunca ejecuta comandos ni acepta rutas del navegador: solo elige un nombre de fuente configurado.

## Estructura

```
app/                 backend FastAPI
  main.py            composición de la app, routers, SPA y cabeceras
  security.py        allowlist por IP, tokens, cabeceras, nombres de fichero y rutas seguras
  db.py, migrations/ SQLite WAL + migraciones versionadas (NNN_nombre.sql)
  routers/           un router por módulo (pdf, ytmp3, calendar, webhooks, calisthenics, expenses, ops, logs, sqlviz, health)
  services/          lógica de cada módulo (pdfops, ytqueue, notify, expenses_svc, logparse, sqlschema, …)
  backup.py          copia en caliente de la BD
web/                 SPA (index.html + static/{css,js,fonts}); tokens.css es la única fuente de colores
tests/               pytest (allowlist, webhook, módulos, seguridad)
tools/               e2e con Playwright, capturas y backup.sh
docs/screenshots/    capturas de cada vista (1440×900 y 390×844)
Dockerfile, docker-compose.yml, .env.example, SPEC.md, PROGRESS.md
```

## Biblioteca de snippets de diagnóstico (Ops Hub)

`tools/seed_ops_snippets.py` carga en Ops Hub una biblioteca de unos 50 snippets y runbooks para conocer un servidor desde su configuración: sistema y hardware, carga y memoria, servicios y systemd, cron, Docker, puertos y conexiones, red y DNS, firewall, **nmap** (descubrimiento, puertos, versiones, UDP, scripts NSE y comparación de escaneos), disco y SMART, LVM, logs, usuarios y SSH, permisos peligrosos, TLS, paquetes, ficheros de configuración cambiados, nginx, MariaDB, PHP-FPM, Tailscale y Proxmox, más 4 runbooks (auditoría rápida, servidor lento, servicio que no arranca y exposición de red).

```bash
python tools/seed_ops_snippets.py http://IP_DEL_HUB:8080             # añade los que falten (idempotente, por título)
python tools/seed_ops_snippets.py http://IP_DEL_HUB:8080 --update    # además sobrescribe los existentes con la versión del repo
python tools/seed_ops_snippets.py http://IP_DEL_HUB:8080 --dry-run   # solo cuenta
```

Todos los comandos son de **solo lectura** (un test impide añadir `rm`, `reboot`, `kill`, `apt install`…). Los de nmap son para equipos propios. Cada bloque de código tiene su botón de copiar. Para añadir más, edita la lista en el script y vuelve a ejecutarlo. Los snippets viven en `hub.db` (entran en la copia de seguridad) y se pueden editar o borrar desde la web.

## Quitar fondo (`/bgremove`)

- **Qué hace:** subes una imagen (PNG, JPEG o WebP; tipo real por magic bytes, tope `MAX_UPLOAD_MB` y `BG_MAX_MPIXELS`) y se le borra el fondo **en este servidor** (ONNX Runtime en CPU, nada sale a Internet). Se ve antes/después sobre cuadros, negro o gris, se descarga como PNG o WebP (con recorte opcional al sujeto) y se puede borrar a mano.
- **Se borra solo:** original y resultado viven en `/srv/homelab-hub/tmp/bgremove/<id>/` y desaparecen `BG_TTL_MINUTES` (30 por defecto) después de terminar el trabajo; la cuenta atrás se ve en la tarjeta. El housekeeping (cada 60 s) también limpia carpetas huérfanas y trabajos atascados. Máx. 6 en cola y 20 guardadas.
- **Métodos:** `auto` (por color si el fondo del borde es liso, luego silueta e isnet, y elige el de mejor nota), `silueta` (U²-Net recortado, 44 MB), `isnet-general-use` (179 MB, mejores bordes, ~1 GB de RAM), `u2netp` (4,6 MB, rápido) y `color` (flood desde el borde, solo fondos lisos). Se descartó RMBG-2.0 (licencia no comercial) y BiRefNet (muy pesado en CPU).
- **Modelos:** `.onnx` en `/srv/homelab-hub/data/models/` (no van en la imagen). Se descargan solos al arrancar (`BG_AUTO_DOWNLOAD=1`) o con el botón «Instalar modelos», solo desde GitHub por HTTPS y verificando tamaño y sha256 fijados en `bgengine.py`.
- **Comprobación del resultado:** fondo realmente quitado, sujeto conservado, sujeto cortado por los bordes, piezas sueltas, huecos internos, halo del color del fondo, nitidez del borde, uniformidad del fondo (método por color) y **segunda opinión** contra otro método más potente. Estado `ok`, `revisar` (hay avisos) o `fallo`.
- **Imágenes que fallan:** formato o archivo roto → 415/422 y no se guarda nada. Error o falta de memoria → trabajo `failed` con mensaje y consejo, el original se conserva hasta caducar y se puede **Reintentar** con otro método. Resultado dudoso → se muestra con la lista de avisos y «Probar con este método». En `auto`, si un método falla se prueba el siguiente.
- Tests: `tests/test_bgremove.py` (29) y `tools/e2e_bgremove.py BASE OUT [DIR_FOTOS]`.

## Esquema SQL (`/sqlviz`)

- **Qué hace:** sube un `.sql` (volcado de `mysqldump`/`pg_dump`/SQLite o un script de esquema). Se analiza como **texto** con un lector propio (`app/services/sqlschema.py`): `CREATE TABLE`, claves primarias y foráneas (también las añadidas con `ALTER TABLE`), únicos, índices y vistas. `INSERT`, `COPY`, `DROP`, funciones y el resto se descartan sin interpretarlos. Ninguna sentencia llega nunca a una base de datos.
- **Diagrama:** tablas arrastrables, relaciones `N:1`/`1:1`, zoom (botones, Ctrl + rueda o pellizco), selección con resalte y panel de detalle (columnas, claves, índices, quién referencia a quién). Las relaciones **sugeridas** (columnas `x_id` sin clave foránea) se pueden mostrar en trazo discontinuo.
- **Recomendaciones:** desplegable cerrado por defecto (se construye al abrirlo). Errores (referencias a tablas o columnas inexistentes, tipos distintos en una relación, tablas o columnas duplicadas), avisos (sin clave primaria, dinero en `float`, contraseñas en `varchar` corto, dependencias circulares) y mejoras (clave foránea sin índice, índices redundantes, relaciones implícitas, tablas aisladas).
- **Guardado y borrado:** el script se guarda en la BD del Hub (`hub.db`, entra en las copias de seguridad) hasta que lo borres con el botón de la papelera. Máx. 50 scripts; el mismo contenido no se guarda dos veces. Se rechazan los binarios (415), lo vacío o sin tablas (422) y lo que pase de `SQL_MAX_MB` (413).
- Ejemplo con fallos a propósito: `docs/ejemplo-tienda.sql`.

## Avisos, tareas y bandeja (ampliación dic-2026)
- **Avisos (`/settings`)**: `app/services/push.py` envía por ntfy (`NTFY_URL`, `NTFY_TOKEN`; sin ellos queda en simulado). Silencio configurable (por defecto 23:00–07:30 Europe/Madrid): lo retenido sale en un único resumen al acabar. Los avisos de partido (`kind="match"`) solo existen con el **modo partido** activo y suenan aunque sea hora de silencio (configurable). Cada aviso queda en el historial con su estado.
- **Tareas programadas**: `app/services/scheduler.py`; cada módulo registra las suyas (`register_jobs()`). Última ejecución, duración, resultado y errores de cada una en **Ops Hub → Tareas** (se pueden ejecutar a mano o pausar).
- **Bandeja (`/inbox`)**: texto, enlaces y archivos entre PC y móvil. El móvil entra por `DROP_URL` (vhost sin Authelia, solo LAN y Tailscale) y se vincula con un **QR de un solo uso (2 min)** o con un **código corto de 8 caracteres** (`XXXX-XXXX`, mismo emparejamiento: usar uno invalida el otro) que se escribe en la **app anclada a inicio de iOS**, porque esa app guarda su propia vinculación, separada de Safari; cada móvil recibe un token de 256 bits que solo se guarda como hash, es revocable desde el PC y registra su último uso (máx. `INBOX_MAX_DEVICES`). Límites: `INBOX_MAX_MB` por archivo, `INBOX_QUOTA_MB` en total, `INBOX_MAX_ITEMS`, caducidad `INBOX_TTL_DAYS` (lo fijado no caduca); límites de uso por IP y por token y bloqueo de 15 min tras 10 tokens falsos. Los archivos viven en `data/inbox/<id>/` (fuera de lo servido, nunca se ejecutan ni se sirven inline) y la carpeta está **excluida del backup**. Por `DROP_HOST` la app solo responde a `/inbox/m/*` y `/fcb/calendar.ics`; el resto da 404.

## Radar (`/radar`)
Plazas TIC públicas, ayudas y becas, y cursos gratuitos. Un solo motor lee fuentes abiertas (BOE, BDNS, CIDO/BOPB, RAISC, cursos del SOC y de Conforcat), filtra por reglas y palabras clave contra un **perfil por categorías** y solo avisa (`hub-radar`) cuando algo nuevo encaja con puntuación suficiente. El perfil no admite NIE, renta, importes, notas ni discapacidad: esos requisitos los compruebas tú en la convocatoria, y el Radar los señala como «Comprueba». Lo descartado se ve con su motivo. DOGC, SOC y SEPE no se leen (su `robots.txt` lo prohíbe). Las 6 tareas `radar_*` se ven en /ops. Capturas: `docs/screenshots/radar-*`.

## Eventos tech (`/eventos`)
CTFs online abiertos y presenciales en Barcelona (CTFtime), hackathons presenciales (Devpost, solo España) y actividades tech de la agenda de Catalunya. Avisa por `hub-eventos` cuando aparece uno nuevo con puntuación suficiente y, si pulsas «Seguir», 24 h antes de que empiece. Lo que no cubre ninguna fuente abierta (Meetup, Eventbrite, Luma, MLH) sale como «no disponible» en la pestaña Fuentes. Tareas `eventos_*` visibles en /ops. Capturas: `docs/screenshots/eventos-*`.

## Seguridad

- **Allowlist por IP** (IP del socket; `X-Forwarded-For` se ignora): `ALLOW_FULL_IPS` accede a todo; `ALLOW_WEBHOOK_IPS` solo a `POST /api/webhooks/grafana`; `/health` es público; el resto recibe 403. Además, el firewall del LXC solo admite el 8080 desde esas IPs.
- Cabeceras: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY` y CSP `default-src 'self'` (sin scripts ni estilos en línea).
- Validación estricta: tipo real de los PDFs, URLs de YouTube canonizadas (lista blanca de dominios, sin listas de reproducción, `subprocess` con lista de argumentos y `--`), nombres de fichero saneados y rutas resueltas dentro del directorio permitido.
- El Markdown de Ops Hub se dibuja construyendo nodos DOM (nunca `innerHTML`); los enlaces solo admiten `http(s)`, `mailto` o rutas relativas.
- Ningún secreto, base de datos, PDF ni MP3 dentro del repo ni de la carpeta servida (`.gitignore` y el espejo los excluyen).

## Actualizar yt-dlp (sin reconstruir la imagen)

YouTube cambia a menudo; yt-dlp necesita además un runtime JS (la imagen incluye Deno 2.x, y la app pasa `--js-runtimes deno`).

```bash
docker exec homelab-hub pip install --no-cache-dir --target /data/tools -U "yt-dlp[default]"
curl -fsS http://127.0.0.1:8080/api/ytmp3/info        # muestra la versión activa
```

La app antepone `/data/tools` al `PYTHONPATH` en cada descarga, así que no hace falta reiniciar. Para volver a la versión de la imagen: `rm -rf /srv/homelab-hub/data/tools`. Para fijar otra versión de la imagen: edita `requirements.txt` y `docker compose --env-file /srv/homelab-hub/.env up -d --build`.

## Copias de seguridad y restauración

- **Copia en caliente** (consistente aunque la app esté escribiendo): `tools/backup.sh` (equivale a `docker exec homelab-hub python -m app.backup --keep 7`). Deja `hub-AAAAMMDD-HHMMSS.db` en `/srv/homelab-hub/data/backups/`, comprueba su integridad y rota (7 por defecto). Cron diario sugerido: `30 3 * * * /opt/homelab-hub/tools/backup.sh (log en /srv/homelab-hub/data/backup.log)`.
- **Copia del LXC:** `/srv/homelab-hub/data` está en el rootfs del LXC 202, que entra en el job vzdump «Mensual todos» (`all`), junto con las copias de la BD.
- **Restaurar:**

```bash
cd /opt/homelab-hub
docker compose --env-file /srv/homelab-hub/.env stop
cp /srv/homelab-hub/data/hub.db /srv/homelab-hub/data/hub.db.antes-de-restaurar        # por si acaso
rm -f /srv/homelab-hub/data/hub.db-wal /srv/homelab-hub/data/hub.db-shm
cp /srv/homelab-hub/data/backups/hub-AAAAMMDD-HHMMSS.db /srv/homelab-hub/data/hub.db
chown 10001:10001 /srv/homelab-hub/data/hub.db
docker compose --env-file /srv/homelab-hub/.env up -d
curl -fsS http://127.0.0.1:8080/health
```

## Pruebas

```bash
/opt/hub-venv/bin/python -m pytest              # backend (incluye la allowlist por IP y la seguridad)
python tools/e2e_calendar.py BASE OUT TOKEN     # e2e con Playwright por módulo (e2e_pdf, e2e_ytmp3, e2e_calisthenics, e2e_expenses, e2e_ops, e2e_sqlviz)
python tools/check_views.py BASE                # las vistas cargan sin errores de consola ni scroll horizontal
HUB_SCREENSHOTS_WIPE=1 python tools/screenshots.py BASE docs/screenshots LOG_TOKEN WEBHOOK_TOKEN   # BORRA los datos: solo en una instancia de pruebas
```

## Capturas

Cada vista a 1440×900 (escritorio) y 390×844 (móvil), vacía y con datos de ejemplo, en [`docs/screenshots/`](docs/screenshots/):

| Vista | Escritorio | Móvil |
|---|---|---|
| Inicio | [home](docs/screenshots/home-1440x900.png) | [home](docs/screenshots/home-390x844.png) |
| PDFs | [vacío](docs/screenshots/pdf-vacio-1440x900.png) · [datos](docs/screenshots/pdf-datos-1440x900.png) | [vacío](docs/screenshots/pdf-vacio-390x844.png) · [datos](docs/screenshots/pdf-datos-390x844.png) |
| YouTube a MP3 | [vacío](docs/screenshots/ytmp3-vacio-1440x900.png) · [datos](docs/screenshots/ytmp3-datos-1440x900.png) | [vacío](docs/screenshots/ytmp3-vacio-390x844.png) · [datos](docs/screenshots/ytmp3-datos-390x844.png) |
| Calendario | [vacío](docs/screenshots/calendar-vacio-1440x900.png) · [datos](docs/screenshots/calendar-datos-1440x900.png) | [vacío](docs/screenshots/calendar-vacio-390x844.png) · [datos](docs/screenshots/calendar-datos-390x844.png) |
| Calistenia | [vacío](docs/screenshots/calisthenics-vacio-1440x900.png) · [mapa](docs/screenshots/calisthenics-mapa-datos-1440x900.png) · [rutina](docs/screenshots/calisthenics-rutina-datos-1440x900.png) · [progreso](docs/screenshots/calisthenics-progreso-datos-1440x900.png) | [vacío](docs/screenshots/calisthenics-vacio-390x844.png) · [mapa](docs/screenshots/calisthenics-mapa-datos-390x844.png) · [rutina](docs/screenshots/calisthenics-rutina-datos-390x844.png) · [progreso](docs/screenshots/calisthenics-progreso-datos-390x844.png) |
| Gastos | [vacío](docs/screenshots/expenses-vacio-1440x900.png) · [datos](docs/screenshots/expenses-datos-1440x900.png) | [vacío](docs/screenshots/expenses-vacio-390x844.png) · [datos](docs/screenshots/expenses-datos-390x844.png) |
| Ops · snippets | [vacío](docs/screenshots/ops-snippets-vacio-1440x900.png) · [datos](docs/screenshots/ops-snippets-datos-1440x900.png) | [vacío](docs/screenshots/ops-snippets-vacio-390x844.png) · [datos](docs/screenshots/ops-snippets-datos-390x844.png) |
| Quitar fondo | [vacío](docs/screenshots/bgremove-vacio-1440x900.png) · [resultado](docs/screenshots/bgremove-datos-1440x900.png) · [móvil](docs/screenshots/bgremove-datos-390x844.png) |
| Esquema SQL | [vacío](docs/screenshots/sqlviz-vacio-1440x900.png) · [datos](docs/screenshots/sqlviz-datos-1440x900.png) | [vacío](docs/screenshots/sqlviz-vacio-390x844.png) · [datos](docs/screenshots/sqlviz-datos-390x844.png) |
| Ops · Log-Lens | [vacío](docs/screenshots/ops-logs-vacio-1440x900.png) · [datos](docs/screenshots/ops-logs-datos-1440x900.png) | [vacío](docs/screenshots/ops-logs-vacio-390x844.png) · [datos](docs/screenshots/ops-logs-datos-390x844.png) |

- **FC Barcelona (`/fcb`)**: `app/services/fcb*.py`. Fuentes: TheSportsDB (clave pública, parcial), football-data.org (`FOOTBALL_DATA_TOKEN`), API-Football (`API_FOOTBALL_KEY`, 100 peticiones/día) y RSS de prensa; lo que no cubran se muestra como «no disponible» o «pendiente de clave». Modo partido (aviso 1 h antes con alineación, inicio, goles y final) y modo sin spoilers (oculta resultados en el servidor y calla goles y final). Calendario suscribible: `https://drop.lab.home.arpa/fcb/calendar.ics?token=…` (se crea y revoca en la pestaña «Calendario y fuentes»; el token solo se muestra al crearlo).

- **Meteo y nieve (`/meteo`)**: `app/services/meteo.py`. Lluvia en Barcelona (aviso a las 07:30 solo si el día supera `rain_min_mm` y `rain_min_prob`), nieve prevista por estación (Open-Meteo, a la altitud de referencia) y alerta de powder en las estaciones marcadas cuando la nieve prevista en 24 h llega a `powder_cm` (20 por defecto); peligro de aludes de los boletines oficiales por microrregión (EAWS/ICGC); incidencias del Servei Català de Trànsit en C-16, C-17, N-260, N-145, C-14, N-152, N-230, C-28, C-13 y L-500; y un diario de esquí (días, estación, condiciones, gasto, resumen de temporada y CSV). Estado de pistas y carreteras de Andorra: «no disponible» (sin fuente abierta). Los umbrales se cambian en la pestaña Ajustes. Claves: ninguna; `METEOFRANCE_API_KEY` sigue sin uso.

