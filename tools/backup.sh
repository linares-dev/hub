#!/bin/sh
# Copia en caliente de la BD del Hub (ejecutar en el LXC 202). Las copias quedan en /srv/homelab-hub/data/backups
# (dentro del rootfs del LXC, que entra en el job vzdump «Mensual todos»). Ejemplo de cron diario:
#   30 3 * * *  /opt/homelab-hub/tools/backup.sh >> /var/log/hub-backup.log 2>&1
set -eu
docker exec homelab-hub python -m app.backup --keep "${KEEP:-14}"
