# PocketCinema — Tool di ingestion (Windows)

Prepara la chiavetta USB per il media server Orange Pi Zero: indicizza Film e
Serie TV dalle cartelle del PC, scarica metadati e locandine da **TMDB**,
**normalizza i video a H.264/AAC MP4** (l'Orange Pi non transcodifica a runtime)
e scrive tutto sulla chiavetta secondo il contratto [`../docs/USB-LAYOUT.md`](../docs/USB-LAYOUT.md).

## Requisiti

- **Python 3.10+** (per eseguire dai sorgenti) — oppure l'`.exe` già pacchettizzato.
- **ffmpeg** e **ffprobe**: bundle nell'exe, oppure su PATH, oppure cartella scelta nella GUI.
  Scaricabili da <https://www.gyan.dev/ffmpeg/builds/> (build "essentials").
- **TMDB API key** (gratuita): <https://www.themoviedb.org/settings/api> — v3 (api_key)
  o v4 (bearer token). Opzionale: senza, il tool funziona ma senza metadati/locandine.

## Installazione (dai sorgenti)

```bat
cd ingest
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Uso (GUI)

1. **Impostazioni**: incolla la TMDB API key, scegli lingua e, se serve, la cartella di ffmpeg.
   Regola il profilo video (default **720p, ~2.2 Mbps**, adatto al WiFi debole dell'Orange Pi).
2. **Sorgenti**: aggiungi le cartelle dei Film e delle Serie TV.
3. **1 · Scansiona**: elenca i titoli riconosciuti (puoi correggere Titolo/Anno/TMDB ID a doppio clic).
4. **2 · Cerca metadati TMDB**: riempie trama, generi, voto e locandine.
5. **Destinazione**: scegli la radice della chiavetta USB (etichettala **`MEDIA`**, exFAT consigliato).
6. **3 · Scrivi su chiavetta**: normalizza i video (copy se già compatibili, altrimenti transcode),
   scarica le immagini e genera `catalog.json`. Rieseguibile: aggiorna senza duplicare.

Collega poi la chiavetta all'Orange Pi, connettiti al WiFi **PocketCinema** e apri l'app.

### Robustezza e annullamento

- **`catalog.json` è sempre scritto** con tutto ciò che è stato completato, anche se un file fallisce,
  una serie dà errore o premi **Annulla**: il catalog parziale è valido e l'Orange Pi mostra i titoli
  già copiati. Rilanciando la scrittura si completa il resto senza duplicare.
- **Annulla** ferma subito ffmpeg e interrompe la copia in corso (il file `.part` incompleto viene
  rimosso): non devi più aspettare la fine del file corrente.
- Errori di scrittura sulla chiavetta (spazio esaurito, stick rimosso) non fanno crashare il tool:
  il file problematico finisce negli errori del riepilogo e gli altri proseguono.

## Uso senza GUI (CLI / scripting)

Non richiede PySide6 — utile per automazioni o test:

```bat
python main.py cli --movies "D:\Film" --series "D:\Serie" --dest E:\ --key LA_TUA_TMDB_KEY
```

Opzioni: `--language it-IT`, `--ffmpeg-dir <cartella>`, `--force` (riprocessa anche i file già presenti),
`--mode copy` (non converte mai — vedi sotto).

## Creare l'`.exe`

```bat
pip install pyinstaller
:: (facoltativo) copia ffmpeg.exe e ffprobe.exe in ingest\ffmpeg\ per includerli
pyinstaller build_exe.spec
:: risultato: dist\PocketCinemaIngest.exe
```

## Come decide copy vs transcode

`ffprobe` analizza ogni file. Fa **copy/remux** (veloce, senza perdita) se il video è
già **H.264** (profilo ≤ High, livello ≤ 4.1, `yuv420p`), l'audio è **AAC** e l'altezza
non supera il target; altrimenti **transcodifica** a H.264/AAC ridimensionando all'altezza
massima impostata. In entrambi i casi l'uscita è MP4 con `+faststart`.

### Modalità video

- **Auto** (default): il comportamento qui sopra — copia se già compatibile, altrimenti converte.
- **Copy** (GUI: tendina "Modalità video" → *Copy — non converte mai*; CLI: `--mode copy`):
  fa **sempre** solo copy/remux, su **qualsiasi** file, senza mai ri-codificare. È più veloce e
  senza perdita, ma **non controlla il codec**: un file che non è già H.264/AAC (es. HEVC/H.265,
  AV1, VP9, audio non-AAC) finisce comunque sulla chiavetta e sull'Orange Pi **non si riprodurrà**
  (il chip non transcodifica a runtime). Usala solo se sai che le sorgenti sono già compatibili.
  In questa modalità i parametri di transcodifica (altezza, bitrate, CRF, encoder) sono ignorati.

## Struttura del codice

| modulo | responsabilità |
|---|---|
| `scanner.py` | scansione cartelle + parsing nomi (guessit, con fallback regex) |
| `group.py` | raggruppa i file in Film / Serie (+ episodi) |
| `tmdb.py` | metadati e artwork da TMDB |
| `ffmpeg.py` | analisi `ffprobe` + decisione copy/transcode + `ffmpeg` |
| `catalog.py` | costruisce e scrive `catalog.json` (contratto) |
| `pipeline.py` | orchestrazione: normalizza + scarica art + scrive catalogo |
| `config.py` | impostazioni persistenti |
| `ui.py` / `workers.py` | GUI PySide6 + thread di lavoro |
| `main.py` | entry point (GUI di default, `cli` per headless) |

I moduli core non importano PySide6: sono usabili e testabili senza GUI.

## Ricostruisci catalogo

Il pulsante **Ricostruisci catalogo** (accanto a "Scrivi su chiavetta") rilegge
`media/movies/<id>/*.mp4` e `media/series/<id>/sNNeMM.mp4` già presenti sulla chiavetta e
aggiunge a `catalog.json` i file che non vi compaiono. Le voci già presenti non vengono toccate
(e il vecchio file è salvato come `catalog.json.bak`). Con la chiave TMDB e cartelle con id TMDB
reale scarica titoli, trame e locandine; altrimenti il titolo dei film è ricavato dal nome del
file e le serie si chiamano "Serie <id>".
