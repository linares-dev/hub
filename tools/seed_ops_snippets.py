"""Carga (o actualiza) la biblioteca de snippets de diagnóstico en Ops Hub, por la API. Idempotente: busca por título.
Uso: python tools/seed_ops_snippets.py BASE_URL [--update] [--dry-run]
Todos los comandos son de solo lectura (no cambian nada en el servidor) salvo que se indique lo contrario en el propio snippet."""
import json, sys, urllib.parse, urllib.request

S = []  # (título, tipo, etiquetas, cuerpo)
def add(title, tags, body, kind="snippet"): S.append((title, kind, tags, body.strip("\n")))

# ------------------------------------------------------------------ sistema
add("Identificar el sistema: SO, kernel, hardware y uptime", ["sistema", "inventario"], r"""
Primera pasada: qué máquina es y desde cuándo está encendida.

```bash
hostnamectl                      # nombre, SO, kernel, arquitectura, virtualización
cat /etc/os-release              # distribución y versión
uname -a                         # kernel y arquitectura
uptime -p; uptime -s             # tiempo encendido y desde cuándo
who -b; last reboot | head -5    # último arranque y reinicios previos
timedatectl                      # hora, zona horaria y NTP sincronizado
```
""")
add("Hardware: CPU, RAM, discos y PCI/USB", ["sistema", "hardware", "inventario"], r"""
```bash
lscpu | head -20                 # modelo, núcleos, hilos, caché, virtualización
free -h                          # RAM y swap
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL   # discos y particiones
lspci 2>/dev/null | head -30     # PCI (tarjetas de red, GPU, controladoras)
lsusb 2>/dev/null                # dispositivos USB
sudo dmidecode -t system -t memory 2>/dev/null | head -40   # fabricante, modelo y módulos de RAM
```
""")
add("Carga del sistema: CPU, memoria y procesos que más consumen", ["sistema", "rendimiento", "cpu", "memoria"], r"""
```bash
uptime                                   # load average (1, 5, 15 min); compáralo con nproc
nproc                                    # número de CPUs
top -b -n1 | head -15                    # resumen y procesos principales (sin interactivo)
ps aux --sort=-%cpu | head -10           # los 10 que más CPU usan
ps aux --sort=-%mem | head -10           # los 10 que más RAM usan
vmstat 1 5                               # cola de ejecución, swap, I/O y CPU durante 5 s
mpstat -P ALL 1 3 2>/dev/null            # CPU por núcleo (paquete sysstat)
```
""")
add("Memoria en detalle y presión de swap", ["sistema", "memoria", "rendimiento"], r"""
```bash
free -h
grep -E 'MemTotal|MemAvailable|SwapTotal|SwapFree|Dirty|Slab' /proc/meminfo
swapon --show                            # dispositivos de swap en uso
vmstat -s | head -12
cat /proc/pressure/memory 2>/dev/null    # PSI: tiempo perdido esperando memoria
dmesg -T 2>/dev/null | grep -i -E 'out of memory|oom-kill' | tail    # procesos matados por falta de RAM
```
""")
add("Procesos: árbol, por usuario y estados raros", ["sistema", "procesos"], r"""
```bash
ps -eo pid,ppid,user,stat,etime,%cpu,%mem,cmd --sort=-%cpu | head -20
pstree -pa | head -40                    # árbol de procesos con PID y argumentos
ps -eo stat,pid,cmd | awk '$1 ~ /^[DZ]/'  # D = bloqueados en I/O, Z = zombis
ps -u www-data -o pid,etime,cmd          # procesos de un usuario concreto
pgrep -a nginx                           # buscar por nombre
```
""")
add("Variables de entorno, límites y parámetros del kernel", ["sistema", "config", "kernel"], r"""
```bash
ulimit -a                                # límites del shell actual
cat /proc/<PID>/limits                   # límites de un proceso concreto (sustituye <PID>)
sysctl -a 2>/dev/null | grep -E 'vm.swappiness|net.ipv4.ip_forward|fs.file-max|net.core.somaxconn'
cat /proc/cmdline                        # parámetros con los que arrancó el kernel
lsmod | head -30                         # módulos del kernel cargados
cat /proc/sys/fs/file-nr                 # descriptores de fichero: usados / libres / máximo
```
""")

# ------------------------------------------------------------------ servicios
add("Servicios systemd: en ejecución, fallidos y habilitados", ["servicios", "systemd"], r"""
```bash
systemctl list-units --type=service --state=running     # servicios corriendo
systemctl --failed                                       # unidades fallidas (lo primero que hay que mirar)
systemctl list-unit-files --type=service --state=enabled # los que arrancan con el sistema
systemctl list-timers --all | head -20                   # temporizadores (sustituyen a cron)
systemctl status <servicio> --no-pager -l                # estado detallado de uno (sustituye <servicio>)
```
""")
add("Un servicio en profundidad: unidad, dependencias y logs", ["servicios", "systemd", "logs"], r"""
Sustituye `<servicio>` por el nombre (por ejemplo `nginx`, `ssh`, `docker`).

```bash
systemctl cat <servicio>                       # fichero de unidad completo, con los drop-ins
systemctl show <servicio> -p ExecStart,User,Restart,MainPID,MemoryCurrent,NRestarts
systemctl list-dependencies <servicio>         # de qué depende
systemctl list-dependencies --reverse <servicio>   # quién depende de él
journalctl -u <servicio> -n 100 --no-pager     # últimas 100 líneas del log
journalctl -u <servicio> --since "-1h" -p warning --no-pager   # avisos y errores de la última hora
```
""")
add("Arranque: qué tarda y qué falló", ["servicios", "systemd", "rendimiento"], r"""
```bash
systemd-analyze                          # tiempo total de arranque (kernel + userspace)
systemd-analyze blame | head -15         # unidades más lentas
systemd-analyze critical-chain | head -20  # cadena crítica del arranque
journalctl -b -p err --no-pager | head -40 # errores del arranque actual
journalctl --list-boots | tail -5        # arranques guardados
```
""")
add("Tareas programadas: cron, timers y at", ["servicios", "cron", "config"], r"""
```bash
crontab -l                               # cron del usuario actual
sudo ls -la /etc/cron.d /etc/cron.daily /etc/cron.hourly 2>/dev/null
sudo cat /etc/crontab
for u in $(cut -d: -f1 /etc/passwd); do sudo crontab -l -u "$u" 2>/dev/null | sed "s/^/$u: /"; done   # cron de todos los usuarios
systemctl list-timers --all --no-pager
atq 2>/dev/null                          # trabajos pendientes de at
```
""")
add("Docker: contenedores, imágenes, redes y volúmenes", ["servicios", "docker"], r"""
```bash
docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.PIDs}}'
docker compose ls                        # proyectos compose y su estado
docker system df                         # espacio usado por imágenes, contenedores y volúmenes
docker network ls; docker volume ls
docker inspect <contenedor> --format '{{json .HostConfig.RestartPolicy}} {{json .Mounts}}'
docker logs --tail 100 <contenedor>      # logs recientes
```
""")
add("Docker: configuración y seguridad de un contenedor", ["servicios", "docker", "seguridad"], r"""
```bash
docker inspect <contenedor> --format 'usuario={{.Config.User}} privilegiado={{.HostConfig.Privileged}} readonly={{.HostConfig.ReadonlyRootfs}} red={{.HostConfig.NetworkMode}}'
docker inspect <contenedor> --format '{{json .HostConfig.CapAdd}} {{json .HostConfig.CapDrop}}'
docker inspect <contenedor> --format '{{range .Mounts}}{{.Source}} -> {{.Destination}} ({{.Mode}}){{println}}{{end}}'
docker port <contenedor>                 # puertos publicados en el host
docker info --format '{{.ServerVersion}} {{.Driver}} {{.CgroupVersion}} rootless={{.SecurityOptions}}'
```
""")

# ------------------------------------------------------------------ puertos y red
add("Puertos en escucha y qué proceso los abre", ["puertos", "red", "servicios"], r"""
```bash
sudo ss -tulpn                           # TCP/UDP en escucha con proceso (la referencia moderna)
sudo ss -tlpn 'sport = :443'             # quién escucha en un puerto concreto
sudo lsof -iTCP -sTCP:LISTEN -nP         # alternativa con lsof
sudo ss -tlnp | awk 'NR>1 {print $4}' | sort -u   # solo dirección:puerto
```
Una dirección `0.0.0.0` o `[::]` está abierta a toda la red; `127.0.0.1` solo es local.
""")
add("Conexiones establecidas y estadísticas de sockets", ["puertos", "red"], r"""
```bash
ss -s                                    # resumen: totales por estado
ss -tn state established | head -30      # conexiones TCP activas
ss -tn state established | awk 'NR>1 {print $4}' | cut -d: -f1 | sort | uniq -c | sort -rn | head   # IPs con más conexiones
ss -tn state time-wait | wc -l           # sockets en TIME-WAIT
ss -tni dst 192.168.1.0/24 | head        # conexiones hacia una red, con métricas TCP
```
""")
add("Interfaces, direcciones, rutas y DNS", ["red", "dns", "config"], r"""
```bash
ip -br addr                              # interfaces y direcciones (resumen)
ip -br link                              # estado de enlace
ip route                                 # tabla de rutas; la línea 'default' es la puerta de enlace
ip route get 1.1.1.1                     # por dónde saldría el tráfico a una IP
ip neigh                                 # tabla ARP / vecinos
resolvectl status 2>/dev/null | head -30 # DNS de systemd-resolved
cat /etc/resolv.conf
```
""")
add("Comprobar conectividad y DNS paso a paso", ["red", "dns", "diagnostico"], r"""
```bash
ping -c 3 192.168.1.1                    # 1. ¿llega a la puerta de enlace?
ping -c 3 1.1.1.1                        # 2. ¿llega a Internet por IP?
getent hosts example.com                 # 3. ¿resuelve nombres con el resolvedor del sistema?
dig +short example.com @1.1.1.1          # 4. ¿resuelve con un servidor DNS concreto?
dig +short A midominio.lan @192.168.1.104   # 5. contra tu DNS interno
curl -sS -o /dev/null -w 'HTTP %{http_code} en %{time_total}s\n' https://example.com
traceroute -n 1.1.1.1 2>/dev/null || tracepath -n 1.1.1.1
```
""")
add("Tráfico de red por interfaz y errores", ["red", "rendimiento"], r"""
```bash
ip -s link show                          # paquetes, bytes, errores y descartes por interfaz
cat /proc/net/dev                        # contadores en bruto
sudo ethtool eth0 2>/dev/null | grep -E 'Speed|Duplex|Link detected'   # velocidad y dúplex (cambia eth0)
sudo iftop -n -t -s 5 2>/dev/null        # quién consume ancho de banda (paquete iftop)
nstat -az 2>/dev/null | grep -i -E 'retrans|drop|err' | head   # retransmisiones y errores TCP
```
""")
add("Firewall: nftables, iptables, ufw y reglas de Docker", ["red", "seguridad", "firewall"], r"""
```bash
sudo nft list ruleset 2>/dev/null | head -80      # reglas nftables
sudo iptables -S 2>/dev/null | head -60           # iptables (filter)
sudo iptables -t nat -S 2>/dev/null | head -40    # NAT, donde Docker publica puertos
sudo iptables -t raw -S 2>/dev/null               # tabla raw
sudo ufw status verbose 2>/dev/null
sudo ip6tables -S 2>/dev/null | head -30
```
Docker inserta sus reglas saltándose ufw: compruébalas siempre en `iptables -t nat`.
""")

# ------------------------------------------------------------------ nmap
add("nmap: descubrir equipos vivos en la red", ["nmap", "red", "inventario"], r"""
Solo contra redes y equipos propios o con autorización.

```bash
nmap -sn 192.168.1.0/24                  # ping scan: equipos que responden, sin escanear puertos
sudo nmap -sn -PR 192.168.1.0/24         # por ARP (más fiable en LAN, requiere root)
nmap -sn 192.168.1.0/24 -oG - | awk '/Up$/ {print $2}'   # solo las IPs vivas
sudo nmap -sn 192.168.1.0/24 --dns-servers 192.168.1.104 -R   # con nombres inversos de tu DNS
```
""")
add("nmap: escaneo de puertos TCP de un equipo", ["nmap", "puertos", "red"], r"""
```bash
nmap -p- --min-rate 2000 192.168.1.104          # los 65535 puertos TCP, rápido
nmap -F 192.168.1.104                           # los 100 puertos más comunes
nmap -p 22,80,443,3000 192.168.1.104            # puertos concretos
sudo nmap -sS -p- -T4 192.168.1.104             # SYN scan, el más habitual (requiere root)
nmap -p- --open 192.168.1.104 -oN puertos.txt   # solo abiertos y guardado en fichero
```
""")
add("nmap: versiones de servicios y sistema operativo", ["nmap", "puertos", "seguridad"], r"""
```bash
nmap -sV 192.168.1.104                          # versión de cada servicio detectado
nmap -sV --version-intensity 5 -p 22,80,443 192.168.1.104
sudo nmap -O 192.168.1.104                      # sistema operativo probable (requiere root)
sudo nmap -A -T4 192.168.1.104                  # versión + SO + scripts + traceroute
nmap -sV -p- --open 192.168.1.104 -oX auditoria.xml   # informe XML para guardar o comparar
```
""")
add("nmap: UDP, scripts NSE y comprobaciones de seguridad", ["nmap", "seguridad", "puertos"], r"""
```bash
sudo nmap -sU --top-ports 50 192.168.1.104      # UDP: lento, limita a los 50 más comunes
nmap --script ssl-cert,ssl-enum-ciphers -p 443 192.168.1.104     # certificado y cifrados TLS
nmap --script http-headers,http-title -p 80,443 192.168.1.104    # cabeceras y título web
nmap --script ssh2-enum-algos,ssh-auth-methods -p 22 192.168.1.104   # algoritmos y métodos de SSH
nmap --script vuln -p 22,80,443 192.168.1.104   # scripts de vulnerabilidades conocidas (intrusivo: solo en equipos propios)
nmap --script dns-recursion -p 53 -sU 192.168.1.104   # ¿DNS abierto a recursión?
```
""")
add("nmap: comparar dos escaneos y detectar cambios", ["nmap", "seguridad", "inventario"], r"""
Guarda una línea base y compárala después para ver puertos nuevos.

```bash
nmap -p- --open -oX base.xml 192.168.1.0/24            # línea base
nmap -p- --open -oX hoy.xml 192.168.1.0/24             # escaneo actual
ndiff base.xml hoy.xml                                 # diferencias (viene con nmap)
```
""")
add("Escanear solo desde dentro: puertos que escuchan en el propio equipo", ["puertos", "nmap", "diagnostico"], r"""
Compara lo que el servidor *dice* que escucha con lo que se ve desde fuera; deben coincidir.

```bash
sudo ss -tlnp | awk 'NR>1 {print $4}' | sed 's/.*://' | sort -un | tr '\n' ','   # puertos TCP que escucha
nmap -p- --open <IP_DEL_SERVIDOR>                      # lo que se ve desde otro equipo
nc -zv -w2 <IP_DEL_SERVIDOR> 22 80 443                 # prueba rápida de puertos sueltos (nc)
timeout 3 bash -c '</dev/tcp/192.168.1.104/443' && echo abierto || echo cerrado   # sin nc ni nmap
```
""")

# ------------------------------------------------------------------ disco
add("Espacio en disco y dónde se va", ["disco", "almacenamiento", "diagnostico"], r"""
```bash
df -hT -x tmpfs -x devtmpfs              # uso por sistema de ficheros, con tipo
df -i                                    # inodos (un disco puede estar 'lleno' sin ocupar espacio)
sudo du -xh / --max-depth=1 2>/dev/null | sort -rh | head -15       # carpetas más grandes de /
sudo du -xh /var --max-depth=2 2>/dev/null | sort -rh | head -15    # dentro de /var
sudo find / -xdev -type f -size +500M -exec ls -lh {} + 2>/dev/null | head   # ficheros de más de 500 MB
journalctl --disk-usage                  # espacio que ocupa el journal
```
""")
add("Salud y rendimiento de discos: SMART y E/S", ["disco", "almacenamiento", "rendimiento", "hardware"], r"""
```bash
sudo smartctl -H /dev/sda                # veredicto SMART (PASSED/FAILED); cambia sda
sudo smartctl -A /dev/sda | grep -i -E 'reallocated|pending|uncorrect|temperature|power_on'
sudo smartctl -a /dev/nvme0 2>/dev/null | head -30    # NVMe
iostat -xz 1 3                           # utilización y latencia por disco (paquete sysstat)
cat /proc/mdstat 2>/dev/null             # RAID por software
dmesg -T 2>/dev/null | grep -i -E 'i/o error|ata[0-9]|reset|blk_update' | tail   # errores de disco en el kernel
```
""")
add("Sistemas de ficheros, montajes y fstab", ["disco", "almacenamiento", "config"], r"""
```bash
findmnt --real                           # montajes reales en árbol
findmnt --verify 2>&1 | tail             # valida /etc/fstab
cat /etc/fstab
lsblk -f                                 # UUID, tipo y punto de montaje
blkid                                    # identificadores de dispositivos
mount | grep -E 'ro,|noexec|nosuid' | head    # montajes de solo lectura o con restricciones
```
""")
add("LVM y volúmenes lógicos (Proxmox / servidores con LVM)", ["disco", "almacenamiento"], r"""
```bash
sudo pvs; sudo vgs; sudo lvs -a          # volúmenes físicos, grupos y lógicos
sudo lvs -o lv_name,vg_name,lv_size,data_percent,metadata_percent   # ocupación de thin pools
sudo lvdisplay | grep -E 'LV Path|LV Size|LV Status'
sudo vgs -o vg_name,vg_size,vg_free      # espacio libre sin asignar
```
Un thin pool al 100 % de datos o metadatos deja los guests en solo lectura: vigílalo.
""")

# ------------------------------------------------------------------ logs
add("Logs: errores recientes del sistema con journalctl", ["logs", "systemd", "diagnostico"], r"""
```bash
journalctl -p err -b --no-pager | tail -50          # errores desde el último arranque
journalctl --since "-1h" -p warning --no-pager | tail -50
journalctl -u ssh -u nginx --since today --no-pager | tail -50   # varios servicios
journalctl -k --no-pager | tail -30                 # solo kernel
journalctl -f                                       # seguir en directo
journalctl --since "2026-12-13 20:00" --until "2026-12-13 21:00" --no-pager   # ventana concreta
```
""")
add("Logs: kernel, OOM, errores de hardware", ["logs", "kernel", "hardware"], r"""
```bash
dmesg -T --level=err,warn | tail -40
dmesg -T | grep -i -E 'oom|out of memory|killed process' | tail
dmesg -T | grep -i -E 'usb|error -71|reset' | tail -20     # incidencias USB
dmesg -T | grep -i -E 'segfault|general protection|call trace' | tail
last -x | head -15                                         # arranques, apagados y sesiones
```
""")
add("Logs: buscar en ficheros de /var/log", ["logs", "diagnostico"], r"""
```bash
ls -lhS /var/log | head -15                              # logs por tamaño
sudo tail -n 100 /var/log/syslog 2>/dev/null
sudo grep -i -E 'error|fail|denied' /var/log/syslog 2>/dev/null | tail -30
sudo zgrep -h 'Failed password' /var/log/auth.log* 2>/dev/null | wc -l    # intentos de SSH fallidos
sudo awk '{print $1}' /var/log/nginx/access.log | sort | uniq -c | sort -rn | head   # IPs con más peticiones
sudo awk '$9 ~ /^5/ {print $9, $7}' /var/log/nginx/access.log | sort | uniq -c | sort -rn | head   # errores 5xx
```
""")

# ------------------------------------------------------------------ seguridad, usuarios, ssh
add("Usuarios, grupos, sudo y sesiones abiertas", ["seguridad", "usuarios"], r"""
```bash
who -a; w                                # quién está conectado y qué hace
last -n 15                               # últimos accesos
lastb -n 10 2>/dev/null                  # últimos intentos fallidos (requiere root)
getent passwd | awk -F: '$3 >= 1000 && $3 < 60000 {print $1, $3, $6, $7}'   # usuarios humanos
awk -F: '$3 == 0 {print $1}' /etc/passwd # cuentas con UID 0 (solo debería haber root)
getent group sudo wheel 2>/dev/null      # quién puede usar sudo
sudo grep -v '^#' /etc/sudoers 2>/dev/null | grep -v '^$'; ls /etc/sudoers.d
```
""")
add("SSH: configuración efectiva y claves autorizadas", ["seguridad", "ssh", "config"], r"""
```bash
sudo sshd -T | grep -E '^(port|permitrootlogin|passwordauthentication|pubkeyauthentication|allowusers|allowgroups|x11forwarding|maxauthtries)'
ls /etc/ssh/sshd_config.d/ && cat /etc/ssh/sshd_config.d/*.conf   # drop-ins
sudo ss -tnp state established '( sport = :22 )'     # sesiones SSH activas
for h in /root /home/*; do f=$h/.ssh/authorized_keys; [ -f "$f" ] && { echo "== $f"; cut -c1-70 "$f"; }; done   # claves autorizadas
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub     # huella de la clave del servidor
```
""")
add("Autenticación: intentos fallidos y bloqueos", ["seguridad", "logs"], r"""
```bash
sudo journalctl -u ssh --since today --no-pager | grep -i -E 'failed|invalid|refused' | tail -20
sudo journalctl -u ssh --since "-24h" --no-pager | grep 'Failed password' | awk '{print $(NF-3)}' | sort | uniq -c | sort -rn | head   # IPs que fallan
sudo fail2ban-client status 2>/dev/null; sudo fail2ban-client status sshd 2>/dev/null
faillock --user $USER 2>/dev/null
```
""")
add("Permisos peligrosos: SUID, escribibles por todos y sin dueño", ["seguridad", "ficheros"], r"""
```bash
sudo find / -xdev -perm -4000 -type f 2>/dev/null          # binarios SUID
sudo find / -xdev -perm -2000 -type f 2>/dev/null          # binarios SGID
sudo find / -xdev -type f -perm -0002 2>/dev/null | head   # ficheros escribibles por cualquiera
sudo find / -xdev -type d -perm -0002 ! -perm -1000 2>/dev/null | head   # directorios públicos sin sticky bit
sudo find / -xdev \( -nouser -o -nogroup \) 2>/dev/null | head           # sin dueño
sudo find /etc -name '*.env' -o -name '*.key' -o -name '*.pem' 2>/dev/null | xargs -r ls -l   # secretos en /etc
```
""")
add("Certificados TLS: caducidad y cadena de un servicio", ["seguridad", "tls", "red"], r"""
```bash
echo | openssl s_client -connect 192.168.1.104:443 -servername web.lab.home.arpa 2>/dev/null | openssl x509 -noout -subject -issuer -dates -ext subjectAltName
echo | openssl s_client -connect example.com:443 2>/dev/null | openssl x509 -noout -enddate
openssl x509 -in /ruta/cert.pem -noout -text | grep -E 'Subject:|Not After|DNS:'
curl -vI https://web.lab.home.arpa 2>&1 | grep -E 'SSL|subject|expire|issuer'
```
""")

# ------------------------------------------------------------------ paquetes y configuración
add("Paquetes: versiones instaladas y actualizaciones pendientes", ["paquetes", "inventario", "seguridad"], r"""
```bash
apt list --upgradable 2>/dev/null        # actualizaciones pendientes (tras apt update)
apt-cache policy openssh-server          # versión instalada y candidata
dpkg -l | wc -l                          # número de paquetes instalados
dpkg -l | grep -E '^ii' | awk '{print $2, $3}' | grep -E 'nginx|openssh|openssl|docker|php|mariadb'
ls /var/run/reboot-required 2>/dev/null && cat /var/run/reboot-required.pkgs   # ¿hace falta reiniciar?
grep -r --include='*.list' --include='*.sources' -v '^#' /etc/apt/ 2>/dev/null | grep -E 'deb|URIs' | head   # repositorios
```
""")
add("Dónde está la configuración: ficheros que cambiaron", ["config", "inventario", "diagnostico"], r"""
```bash
sudo find /etc -type f -mtime -7 -printf '%TY-%Tm-%Td %TH:%TM  %p\n' 2>/dev/null | sort -r | head -30   # tocados esta semana
sudo find /etc -type f -newer /etc/hostname 2>/dev/null | head -30   # más nuevos que otro fichero
sudo debsums -c 2>/dev/null | head       # ficheros de paquetes modificados (paquete debsums)
sudo find /opt /srv -maxdepth 2 -name 'docker-compose*.yml' -o -maxdepth 2 -name '.env' 2>/dev/null
ls -la /etc/systemd/system/ | head -30   # unidades propias
```
""")
add("Configuración de nginx: sitios, sintaxis y volcado efectivo", ["config", "servicios", "web"], r"""
```bash
sudo nginx -t                            # valida la sintaxis
sudo nginx -T 2>/dev/null | grep -E '^\s*(server_name|listen|root|proxy_pass|include)' | sort -u   # resumen
ls -l /etc/nginx/sites-enabled/ /etc/nginx/conf.d/
sudo nginx -T 2>/dev/null | grep -E 'ssl_protocols|ssl_certificate |add_header'
curl -sI http://localhost | head -10     # cabeceras que ve el cliente
```
""")
add("Configuración de MariaDB/MySQL: estado y usuarios", ["config", "servicios", "base-de-datos"], r"""
```bash
sudo mariadb -e "SELECT VERSION(); SHOW DATABASES;"
sudo mariadb -e "SELECT user, host, plugin FROM mysql.user;"       # quién puede entrar y desde dónde
sudo mariadb -e "SHOW GLOBAL STATUS LIKE 'Threads_connected'; SHOW GLOBAL STATUS LIKE 'Uptime';"
sudo mariadb -e "SHOW VARIABLES LIKE 'bind_address'; SHOW VARIABLES LIKE 'max_connections';"
sudo mariadb -e "SELECT table_schema, ROUND(SUM(data_length+index_length)/1024/1024,1) AS MB FROM information_schema.tables GROUP BY 1 ORDER BY 2 DESC;"
```
""")
add("Configuración de PHP-FPM y OPcache", ["config", "servicios", "web"], r"""
```bash
php -v; php -m | tr '\n' ' '             # versión y módulos
php --ini                                # ficheros de configuración que carga
php -i | grep -E 'memory_limit|max_execution_time|upload_max_filesize|post_max_size|opcache.enable'
sudo php-fpm8.4 -t 2>&1 | tail -3        # valida la configuración (ajusta la versión)
sudo systemctl status php8.4-fpm --no-pager | head -12
sudo ss -xl | grep -i php                # sockets unix de FPM
```
""")
add("Hora, NTP y zona horaria", ["sistema", "config", "red"], r"""
```bash
timedatectl status                       # 'System clock synchronized: yes' debe aparecer
timedatectl timesync-status 2>/dev/null
chronyc tracking 2>/dev/null; chronyc sources -v 2>/dev/null | head
date; date -u; TZ=Europe/Madrid date
```
""")
add("Tailscale: estado, vecinos y rutas", ["red", "vpn", "servicios"], r"""
```bash
tailscale status                         # equipos del tailnet y su estado
tailscale ip -4                          # IP de Tailscale de esta máquina
tailscale netcheck 2>/dev/null | head -15   # conectividad, DERP y NAT
tailscale ping <equipo>                  # latencia y si va directo o por relay
tailscale debug prefs 2>/dev/null | grep -E 'CorpDNS|RouteAll|ShieldsUp|AdvertiseRoutes'
```
""")
add("Proxmox: estado del nodo, guests, almacenamiento y backups", ["proxmox", "servicios", "inventario"], r"""
```bash
pveversion -v | head -5                  # versión de Proxmox VE y kernel
pvesm status                             # almacenamientos y ocupación
qm list; pct list                        # VMs y contenedores
pvesh get /cluster/resources --type vm --output-format yaml | grep -E 'name|status|maxmem|mem:' | head -40
pvesh get /nodes/$(hostname)/tasks --limit 10 --output-format json-pretty | grep -E 'type|status|upid' | head -30   # últimas tareas
pct config <ID>; qm config <ID>          # configuración de un guest
cat /etc/pve/jobs.cfg                    # trabajos de backup (vzdump)
```
""")

# ------------------------------------------------------------------ runbooks
add("Runbook: auditoría rápida de un servidor desconocido (10 minutos)", ["runbook", "inventario", "seguridad", "diagnostico"], r"""
## Objetivo
Entender un servidor que no conoces: qué es, qué corre, qué expone y qué está mal. Solo lectura.

## 1. Identidad y estado
```bash
hostnamectl; uptime; free -h; df -hT -x tmpfs -x devtmpfs
```

## 2. Qué corre
```bash
systemctl --failed
systemctl list-units --type=service --state=running --no-pager
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}' 2>/dev/null
```

## 3. Qué expone
```bash
sudo ss -tulpn
sudo iptables -S 2>/dev/null | head -30; sudo nft list ruleset 2>/dev/null | head -30
```

## 4. Quién entra
```bash
who -a; last -n 10
sudo sshd -T | grep -E '^(port|permitrootlogin|passwordauthentication)'
```

## 5. Qué ha pasado
```bash
journalctl -p err -b --no-pager | tail -30
apt list --upgradable 2>/dev/null | head -20
```

## 6. Desde fuera (otro equipo)
```bash
nmap -sV -p- --open <IP_DEL_SERVIDOR>
```

## Cierre
- Anota lo que no esperabas: puertos abiertos a todos, servicios fallidos, `PermitRootLogin yes`, disco por encima del 85 %.
- Cada hallazgo se corrige en una ventana aparte, nunca durante la auditoría.
""", kind="runbook")
add("Runbook: el servidor va lento", ["runbook", "rendimiento", "diagnostico"], r"""
## Orden de sospechas
Cada paso descarta una causa; para en el primero que dé positivo.

## 1. ¿CPU saturada?
```bash
uptime; nproc; top -b -n1 | head -12
```
Si el load es mucho mayor que `nproc`, mira qué proceso lo causa (`ps aux --sort=-%cpu | head`).

## 2. ¿Falta memoria?
```bash
free -h; vmstat 1 5; dmesg -T | grep -i oom | tail
```
`si/so` distintos de cero en `vmstat` = está usando swap.

## 3. ¿Disco lento o lleno?
```bash
df -h; df -i; iostat -xz 1 3
```
`%util` cercano a 100 o `await` alto = cuello de botella de disco.

## 4. ¿Red?
```bash
ss -s; ip -s link; ping -c 3 192.168.1.1
```

## 5. ¿Un servicio concreto?
```bash
systemctl status <servicio> --no-pager; journalctl -u <servicio> --since "-30min" --no-pager | tail -40
```
""", kind="runbook")
add("Runbook: un servicio no arranca", ["runbook", "servicios", "diagnostico"], r"""
## 1. Ver el error real
```bash
systemctl status <servicio> --no-pager -l
journalctl -u <servicio> -n 80 --no-pager
```

## 2. Comprobar la configuración sin arrancar
```bash
nginx -t            # nginx
sshd -t             # ssh
php-fpm8.4 -t       # php-fpm
docker compose config -q   # compose
```

## 3. Causas frecuentes
```bash
ss -tlnp | grep ':<puerto>'      # ¿el puerto ya está ocupado por otro proceso?
df -h /var; df -i /var           # ¿disco o inodos llenos?
ls -ld /ruta/del/socket/o/datos  # ¿permisos o dueño?
systemctl list-dependencies <servicio>   # ¿falla una dependencia?
```

## 4. Tras corregir
```bash
systemctl reset-failed <servicio>
systemctl restart <servicio> && systemctl status <servicio> --no-pager
```
""", kind="runbook")
add("Runbook: comprobar la exposición de un equipo (red y puertos)", ["runbook", "seguridad", "nmap", "puertos"], r"""
## Idea
Contrasta lo que el equipo cree que escucha con lo que se ve desde otra máquina. Cualquier diferencia es un hallazgo.

## 1. Desde dentro
```bash
sudo ss -tulpn
```

## 2. Desde fuera
```bash
nmap -p- --open <IP>
sudo nmap -sU --top-ports 30 <IP>
```

## 3. Versiones y configuración
```bash
nmap -sV -p <puertos_abiertos> <IP>
nmap --script ssl-cert,ssl-enum-ciphers,http-headers -p 443 <IP>
```

## 4. Interpretar
- Abierto fuera pero no en `ss`: algo en medio (NAT, proxy, Docker).
- En `ss` con `0.0.0.0` pero cerrado fuera: lo bloquea un firewall (bien, pero anótalo).
- Servicio de administración (SSH, bases de datos, paneles) accesible desde donde no debe: cerrar.

## 5. Guardar la línea base
```bash
nmap -p- --open -oX base.xml <IP>     # y compararla después con: ndiff base.xml hoy.xml
```
""", kind="runbook")


def call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        raw = r.read()
        return json.loads(raw) if raw else None

def main():
    base = sys.argv[1].rstrip("/"); update = "--update" in sys.argv; dry = "--dry-run" in sys.argv
    titles = [t for t, *_ in S]; assert len(set(titles)) == len(titles), "títulos duplicados"
    existing = {s["title"]: s["id"] for s in call(base, "GET", "/api/ops/snippets?limit=500")["snippets"]}
    new = upd = skip = 0
    for title, kind, tags, body in S:
        payload = {"title": title, "kind": kind, "body": body, "tags": tags}
        if title in existing:
            if update and not dry: call(base, "PUT", f"/api/ops/snippets/{existing[title]}", payload); upd += 1
            else: skip += 1
        else:
            if not dry: call(base, "POST", "/api/ops/snippets", payload)
            new += 1
    print(f"snippets: {len(S)} definidos · {new} nuevos · {upd} actualizados · {skip} ya existían" + (" (dry-run)" if dry else ""))

if __name__ == "__main__":
    main()
