#!/bin/sh
# Copia en caliente de la BD del Hub (ejecutar en el LXC 202). Las copias quedan en /srv/homelab-hub/data/backups
# (rootfs del LXC, incluido en el job vzdump «Mensual todos»). Conserva las últimas KEEP (7) y registra en
# /srv/homelab-hub/data/backup.log. Cron diario: /etc/cron.d/homelab-hub-backup (03:30).
set -eu
LOG=/srv/homelab-hub/data/backup.log
{ echo "== $(date -Is)"; docker exec homelab-hub python -m app.backup --keep "${KEEP:-7}"; } >> "$LOG" 2>&1 || { echo "== $(date -Is) FALLO" >> "$LOG"; exit 1; }
