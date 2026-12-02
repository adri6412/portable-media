# PocketCinema — Setup completo

Sistema in due parti per **Orange Pi Zero 512 MB** (SoC Allwinner H2+, WiFi onboard XR819):

- **OS** (`br2-external/` + `mediad/`): media server portatile che fa da hotspot WiFi con
  captive portal e serve una web app di Film/Serie TV, leggendo i contenuti da una chiavetta USB.
- **Tool PC** (`ingest/`): app Windows con GUI che indicizza i video dal PC, scarica i
  metadati e prepara la chiavetta.

Contratto condiviso fra le due parti: [`USB-LAYOUT.md`](USB-LAYOUT.md).

```
[ Tool Windows (ingest/) ] --scrive--> [ chiavetta USB "MEDIA" ] --legge--> [ Orange Pi (OS + mediad) ]
```

## 1. Preparare la chiavetta (PC)

Vedi [`../ingest/README.md`](../ingest/README.md). In breve: formatta una chiavetta
**exFAT** con etichetta **`MEDIA`**, avvia il tool, scansiona le cartelle, cerca i
metadati TMDB, scrivi. Il tool produce `catalog.json`, `media/` e `art/` sulla chiavetta.

## 2. Costruire l'immagine dell'OS (Linux)

Richiede un host Linux con toolchain di base (`build-essential`, `git`, `wget`, `cpio`,
`unzip`, `rsync`, `bc`, `file`, `python3`). Poi:

```bash
cd /percorso/orangepi
./build.sh
```

Lo script clona Buildroot a versione fissa, parte dal `orangepi_zero_defconfig` in-tree,
vi appende il frammento PocketCinema e compila. La prima build scarica i sorgenti e
costruisce la toolchain: **mettere in conto parecchio tempo**. Output:
`output/images/sdcard.img`.

> **Nota sul WiFi XR819**: il driver non è mainline ed è il punto più fragile. Il pacchetto
> `xradio` è previsto ma **disattivato di default**, così l'immagine compila e avvia sempre.
> Vedi "Rischi" in fondo e il piano B (dongle USB) nel piano di progetto.

## 3. Scrivere l'immagine sulla microSD

Vedi [`FLASH.md`](FLASH.md).

## 4. Primo avvio

1. Inserisci la microSD nell'Orange Pi e la chiavetta **MEDIA** nella porta USB-A.
2. Alimenta via micro-USB. Dopo ~30–60 s compare la rete WiFi **`PocketCinema`** (aperta).
3. Connettiti: sul telefono/PC dovrebbe aprirsi da solo il **captive portal** (splash) →
   pulsante **Entra** → app. In mancanza del popup, apri un browser su `http://192.168.4.1/`.
4. Scegli un film o un episodio: parte lo streaming nel browser (direct play, con seek).

## Configurazione

- Nome rete / sito: `br2-external/board/opizero/overlay/etc/hostapd/hostapd.conf` (`ssid`) e
  `etc/mediad/mediad.conf` (`SITE_NAME`, `WIFI_NAME`).
- IP/DHCP del portale: `etc/dnsmasq.conf` e `etc/init.d/S40ap` (default `192.168.4.1/24`).
- Mount della chiavetta: `etc/init.d/S45usbmedia` (cerca la label `MEDIA`, monta ro su `/mnt/media`).
- Il server: `etc/init.d/S50mediad` → `/usr/bin/mediad`.

## Verifica senza hardware (sul PC)

`mediad` è puro Go stdlib e gira anche su PC puntandolo a una cartella-chiavetta:

```bash
cd mediad
go run .            # default: media dir /mnt/media, porta :80
# oppure
MEDIAD_MEDIA_DIR=/percorso/chiavetta MEDIAD_LISTEN=:8080 go run .
```

Apri `http://localhost:8080/` (splash), `/app` (griglia), e prova lo streaming
(`curl -I -H 'Range: bytes=0-' .../stream/movie/<id>` → `206 Partial Content`).

## Rischi noti

- **XR819 in modalità AP** è instabile su molti kernel. Se l'hotspot cade o va in panic,
  il rimedio robusto è un **dongle WiFi USB** (es. RTL8188EUS): cambia solo `S40ap`
  (interfaccia `wlan1`) e il firmware/driver nel defconfig — ma occupa la porta USB
  (serve un hub o l'OTG per la chiavetta).
- **Niente transcoding a runtime**: tutto ciò che si riproduce deve già essere H.264/AAC MP4
  — lo garantisce il tool PC. File non conformi sulla chiavetta non verrebbero riprodotti.
- **Bitrate**: default basso per reggere il WiFi; alzabile nel tool dopo i test sul campo.
