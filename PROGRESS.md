# PROGRESS — Homelab Hub

Última actualización: 2026-12-12 22:3x Europe/Madrid (preparación; todavía sin código de módulos).

## Fases
- [~] Fase 0 — Infraestructura (preparada; esperando OK del usuario, ver «Bloqueos»)
- [ ] Fase 1 — PDFs (/pdf)
- [ ] Fase 2 — YouTube a MP3 (/ytmp3)
- [ ] Fase 3 — Calendario + webhook Grafana (/calendar)
- [ ] Fase 4 — Calistenia Pro (/calisthenics)
- [ ] Fase 5 — Gastos (/expenses)
- [ ] Fase 6 — Ops Hub (/ops)
- [ ] Fase 7 — Verificación final, README, portal

## Rutas (LXC 102 `web`, 192.168.1.103)
- Código: `/var/www/portfolio/proyectos/homelab-hub/` (= `https://web.lab.home.arpa/index.php?dir=proyectos`; vhost `portfolio` de nginx, `root /var/www/portfolio`; el explorador `index.php` lista `proyectos/`). Git inicializado aquí (rama `main`, sin remoto).
- Datos/tmp: `/srv/homelab-hub/data` y `/srv/homelab-hub/tmp` (dueño uid 10001, 750). `.env` real: `/srv/homelab-hub/.env` (root:root, 600, con `WEBHOOK_TOKEN` y `LOG_TOKEN` ya generados; no está en el repo).
- Compose: rutas absolutas y `docker compose --env-file /srv/homelab-hub/.env up -d --build`.
- Acceso al 102 desde el 200: solo `ssh pve 'pct exec 102 -- …'` (sin SSH root).

## Servidor web y protección (comprobado 2026-12-12)
- nginx `portfolio`: `location ~ /\. { return 404; }` → bloquea `.env` y `.git` dentro de `proyectos/` (probado, ver «Verificaciones»). PHP solo se ejecuta para `/index.php` y `/trezor/`; el resto de `proyectos/` se sirve como estático (código y SPEC legibles tras login).
- `web.lab.home.arpa` ya está detrás de Authelia (two_factor) desde 2026-12-12 21:22 UTC: regla `domain: web.lab.home.arpa` añadida tras la de `/trezor` en `access_control`, y `import authelia` en el `handle` general del vhost de Caddy. Copias en atlas: `/opt/stacks/caddy/Caddyfile.bak-webauth-20261212-2122` y `/opt/stacks/authelia/config/configuration.yml.bak-webauth-20261212-2122`; snapshot `pre-claude-20261212-2121` de la VM 100. Authelia se reinició (cierra sesiones).
- Dominio propuesto del Hub: `hub.lab.home.arpa`. **No hace falta tocar AdGuard**: ya existe el rewrite `*.lab.home.arpa → 100.116.174.53` en dns1 y dns2, y Caddy emite el certificado con la CA `lab` (`import lab_tls`) al declarar el vhost.
- Puerto: nginx del 102 escucha solo en 80 (3306/25 en loopback, 22); **8080 libre**.

## Portal (accesos directos)
- Se definen en `enlaces:` de `/root/homelab/portal/topologia.yaml` (LXC 200, repo `homelab-admin`), formato `- {nombre: "X", url: "https://…/"}`; **sin iconos ni estilos por enlace** (`static/app.js` los pinta todos igual como `<a>` en `nav.links`).
- `gen.py` (timer `portal-gen`, cada 5 min) los copia a `status.json` y lo sube por rsync al 102 (`/var/www/portal`). Copia previa a editar: `cp portal/topologia.yaml portal/topologia.yaml.bak-<ts>` y commit en el repo del homelab.
- Las sondas (`sondas:` en el mismo fichero) se pueden añadir también (p. ej. `hub.lab`).

## Decisiones
- Webhook de Grafana: **llamada directa por IP interna** (`http://192.168.1.103:8080/api/webhooks/grafana`, token en `X-Webhook-Token`), sin bypass en Authelia; requiere regla IN 8080 desde 192.168.1.105 en `102.fw` (ver bloqueos). Más simple y no abre ninguna excepción en Authelia.
- Usuario de la app: uid/gid 10001 (no-root) dentro del contenedor.

## Bloqueos (necesitan OK del usuario)
Ver lista de la fase 0 en la respuesta de preparación: recursos del 102, `keyctl=1`, firewall 102.fw, vhost Caddy `hub.lab`, regla Authelia `hub.lab`, backup de `/srv/homelab-hub/data`, SMTP saliente.

## Verificaciones
- 2026-12-12: curl sin sesión a `web.lab` y `web.lab/index.php?dir=proyectos` → 302 a `auth.lab`; portal/auth/grafana/vault/pve/test igual que antes.
