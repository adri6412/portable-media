# App Android (APK)

Stessa UI del sito servito da `mediad` (`mediad/web/`), ma **legge direttamente dalla
chiavetta** collegata al telefono/tablet via OTG — senza Orange Pi né WiFi.

Come funziona: una `WebView` carica `app.html`/`app.js`/`style.css` presi da `mediad/web`
(nessuna copia da mantenere), e intercetta le richieste `/api/*`, `/stream/*`, `/m/*`
rispondendo dalla chiavetta (`catalog.json` + file, con HTTP Range per il seek).
Codice in [`android/`](../android/).

## Compilare

Actions → **Build Android APK** → Run workflow → scarica l'artifact `PocketCinema-apk`
(`app-debug.apk`). Oppure in locale: `cd android && gradle assembleDebug` (JDK 17 + Android SDK).

## Usare

1. Installa l'APK (abilita "origini sconosciute").
2. Collega la chiavetta `MEDIA` (adattatore OTG) e apri l'app.
3. Tocca **Seleziona chiavetta** → scegli la chiavetta e la sua radice → **Usa questa cartella**.
   La scelta viene ricordata; se la chiavetta manca l'app lo dice e si ricarica al rientro.

Note: serve exFAT/FAT32 come da [USB-LAYOUT.md](USB-LAYOUT.md); i video devono essere
H.264/AAC MP4 (garantito dal tool PC). L'APK è firmato con chiave di debug: per aggiornare
un'installazione esistente da un build diverso occorre prima disinstallare.
