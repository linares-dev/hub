# Bandeja: «sin vincular» en la app anclada de iOS (2026-12-15)

**Síntoma:** al anclar la bandeja a la pantalla de inicio del iPhone, pasado un rato la app decía «sin vincular», pero el PC seguía mostrando el móvil como vinculado, y el móvil dejaba de tener acceso.

**Causa (confirmada por el usuario el 2026-12-15: tras vincular la app anclada con el código corto, sigue vinculada al cerrarla y reabrirla desde el icono; no hizo falta la cookie de respaldo):** el token del dispositivo vive en `localStorage`. En iOS la web anclada a inicio tiene un almacenamiento separado del de Safari. El QR se abre en Safari, que guarda el token; la app anclada arranca vacía, dice «Sin vincular» (sin llamar a la API) y en el servidor el dispositivo sigue activo. Dato que lo apoya: los 5 dispositivos «iPhone» del 14-dic solo se usaron segundos tras emparejarse y ninguno volvió a conectar; el servidor no caduca tokens, solo devuelve 401 si están revocados. Además Safari borra el `localStorage` de una web no visitada en 7 días.

**Arreglo:**
- Migración 015 + código corto de vinculación de 8 caracteres (`XXXX-XXXX`, alfabeto de 31 símbolos sin 0/O/1/I/L, 2 min, un solo uso, mismo límite de intentos que el QR); usar el corto invalida el QR del mismo emparejamiento y al revés. En BD solo hashes. También vale pegar el enlace entero.
- Página móvil: campo de código en «Sin vincular»; en modo standalone explica que la app anclada se vincula aparte y no ofrece el QR; en Safari avisa de que la app anclada se vincula aparte. Nombre del dispositivo «iPhone (app anclada)».
- PC: el modal muestra el código bajo el QR; «Dispositivos» marca «Sin uso desde hace N h» a partir de 12 h.

**Verificación:** 10 tests nuevos (forma y alfabeto, minúsculas/espacios/sin guion, un solo uso conjunto, caducidad, enlace pegado, bloqueo por fallos, solo hashes en BD, página móvil); suite completa **643 en verde**; e2e Playwright `tools/e2e_inbox_standalone.py` (14 comprobaciones, modo standalone emulado con `navigator.standalone` y UA de iPhone, sin errores de consola) y regresión del e2e antiguo (QR) en verde, ambos sobre una instancia desechable en el 202 (no se tocó la bandeja real). `/health` 200 (esquema 15), espejo del 102 al día. Commit `2bf1f9c`.

**Límites:** probado en Chromium emulando iOS y confirmado después a mano en el iPhone. Queda `/tmp/hubtest` (datos de la prueba, KB) en el 202: el borrado lo bloqueó el sistema de permisos.

**Para el usuario:** abre la app anclada, en el PC pulsa «Vincular móvil» y escribe el código de 8 caracteres. Los dispositivos ya vinculados se conservan.
