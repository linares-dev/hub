# Publicación del repo del Hub (2026-12-15)

**Estado:** repo local con 25 commits en el LXC 202 (`/opt/homelab-hub`), remoto `origin` = `ssh://git@ssh.github.com:443/linares-dev/hub.git` (privado, creado por el usuario). Sin primer push hasta que exista el repo y la deploy key.

## Qué se ha preparado
- **gitleaks 8.30.1** en `/usr/local/bin` del 202, descargado de la release oficial con el sha256 de `checksums.txt` verificado (`OK`).
- **Deploy key propia** `/root/.hub-deploy/id_ed25519` (ed25519, sin frase, 600, directorio 700), solo para este repo, con permiso de escritura. Sale por `ssh.github.com:443` (el firewall del 202 ya permite el 443). `known_hosts` propio con la huella ed25519 de GitHub, comprobada contra la publicada por `api.github.com/meta`.
- **`.gitleaksignore`** con las huellas exactas de los 4 hallazgos del historial (3 claves públicas de Google Maps embebidas en el HTML de CIDO que se guardó como fixture y 1 token de pruebas inventado en `tests/conftest.py`). Ninguna regla por ruta: otro secreto en esos mismos ficheros seguiría saltando.
- **Hook `pre-push`** como el de homelab-admin: gitleaks sobre el historial y sobre el árbol; bloquea el push si encuentra algo.
- `.gitignore` revisado: cubre `.env`, `.env.*` (menos `.env.example`), `data/`, `tmp/`, `logs/`, `*.db*`, `*.sqlite*`, `*.pdf`, `*.mp3`, `*.pem`, `*.key`. Ningún fichero versionado coincide con esos patrones.

## Revisión de las capturas (`docs/screenshots/`, también en el historial)
Se extrajeron los 104 PNG distintos de todo el historial y se decodificaron los QR con OpenCV.
- **QR:** solo hay uno, en `bandeja-pc-qr-1440x900.png`. Decodifica a `https://drop.lab.home.arpa/inbox/m/#pair=<código de 33 caracteres>`. Ese código **ya no vale**: caduca a los 2 minutos, es de un solo uso y la comprobación en la BD viva (por hash, sin imprimirlo) dice que ya no existe (purgado). Códigos de emparejamiento vigentes ahora: 0.
- **Tokens de dispositivo y del `.ics`:** no se dibujan en ninguna pantalla (solo se muestran al crearlos); las capturas revisadas enseñan nombre, fechas y estado, no el token. No hay nada que revocar por culpa de las capturas.
- **Datos personales:** `radar-perfil-desktop.png` y `radar-perfil-mobile.png` (solo en el commit `802732b`) muestran el perfil del Radar por categorías (banda de edad, estado civil, inscrito en el SOC, GS DAW presencial, titulación). Es lo único con datos del usuario.
- **Datos de infraestructura (poca sensibilidad):** `ajustes-*` muestra `http://192.168.1.202:8090` y `bandeja-pc-datos-*` una IP de cliente de la LAN. El resto de capturas son datos de ejemplo inventados (módulos 1–6) o datos públicos (Barça, meteo, convocatorias, CTFtime).
