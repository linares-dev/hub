# iPhone: avisos del Hub (ntfy), CA del lab y calendario

Requisito: la app **Tailscale** del iPhone conectada (también cuando esperas avisos: el iPhone recibe un aviso mínimo de ntfy.sh con el identificador del mensaje y la app de ntfy descarga el contenido de `ntfy.lab.home.arpa` por Tailscale).

## 1. Instalar la CA del lab
1. En **Safari** (no en otro navegador) abre `http://ca.lab.home.arpa` → «Esta web está intentando descargar un perfil de configuración» → **Permitir** → Cerrar.
2. **Ajustes** → arriba aparece «Perfil descargado» (o Ajustes > General > VPN y gestión de dispositivos) → tócalo → **Instalar** (pide el código) → Instalar → Instalar → Listo.
3. Comprueba la huella antes de fiarte: en el perfil, «Más detalles»/certificado, SHA-256 debe ser `43:DA:6A:4C:50:2E:34:B7:21:B5:0F:3A:17:EC:3C:94:29:F4:E3:C9:55:87:29:1B:99:BF:3A:EA:02:3B:52:04`.
4. **Activar la confianza total** (sin esto iOS no la usa para HTTPS): Ajustes > General > Información > **Ajustes de confianza de certificados** → activa «Homelab lab.home.arpa Root CA» → Continuar.
5. Prueba: en Safari abre `https://test.lab.home.arpa` → debe poner «OK: CA lab.home.arpa» sin avisos. (La CA solo puede firmar `*.lab.home.arpa` y las redes 192.168.1.0/24 y 100.64.0.0/10.)

## 2. ntfy
1. App Store → **ntfy** → abre y permite las notificaciones.
2. Ajustes de la app → **Default server** = `https://ntfy.lab.home.arpa` (exactamente igual que el `base-url` del servidor, sin barra final: si no coincide el push instantáneo no funciona).
3. Ajustes → **Users** → añadir: servidor `https://ntfy.lab.home.arpa`, usuario `movil`, contraseña de `/root/.hub-secrets/ntfy-movil.txt` del LXC 200 (puedes cambiarla con `docker exec -it ntfy ntfy user change-pass movil` en el 202).
4. «+» → topic **`hub-test`** → Subscribe. Más adelante: `hub-sistema`, `hub-meteo`, `hub-fcb`, `hub-radar`, `hub-bandeja` (el usuario `movil` solo puede leer `hub-*`).
5. Prueba desde el LXC 200: `/root/homelab/hub-infra/ntfy-prueba.sh` → debe sonar en el iPhone al momento. Si llega como «Nuevo mensaje» sin texto, el iPhone no alcanza el servidor (Tailscale desconectado, perfil sin confianza total o `Default server` distinto).
6. Si la app de ntfy rechazara el certificado (no se ha podido confirmar que la app de iOS acepte CA propias; usa el almacén del sistema): avisa y se valora (a) el certificado HTTPS de Tailscale (`*.ts.net`, de confianza pública; necesita activar HTTPS en el tailnet) o (b) ntfy.sh con topic secreto.

## 3. Calendario suscrito del Barça (disponible cuando esté la fase del Barça)
Ajustes > Calendario > Cuentas > Añadir cuenta > Otra > **Añadir calendario suscrito** → URL `https://drop.lab.home.arpa/fcb/calendar.ics?token=…` (el token lo genera el Hub en «Dispositivos», uno por dispositivo y revocable) → Siguiente → Guardar. Frecuencia: Ajustes > Calendario > Cuentas > Obtener datos nuevos > Calendarios suscritos (cada hora). Google Calendar no puede suscribirse (sus servidores no llegan al Hub).

## Bandeja: Safari frente a la app anclada a inicio
En iOS, una web **anclada a la pantalla de inicio guarda sus datos aparte de Safari**. Si vinculas el móvil escaneando el QR (se abre en Safari) y después anclas la página, la app anclada arranca «sin vincular» aunque el PC siga mostrando el dispositivo como vinculado.
1. Abre la app anclada: verás «Sin vincular» y un campo de código.
2. En el PC: Hub → Bandeja → «Vincular móvil». Debajo del QR aparece un código de 8 caracteres (`XXXX-XXXX`, caduca a los 2 minutos).
3. Escríbelo en la app anclada (da igual mayúsculas o guion) y pulsa «Vincular». Esa app queda vinculada con su propio token, como «iPhone (app anclada)».
4. Si en el PC ves «Sin uso desde hace…» en un dispositivo, el móvil ha perdido su vinculación: revócalo y vincúlalo de nuevo. Safari además borra los datos de una web que no visitas en 7 días.
