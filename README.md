# PocketCinema — Orange Pi Zero media server portatile

Sistema in due parti per **Orange Pi Zero 512 MB** (SoC Allwinner H2+, WiFi onboard XR819):

- **OS** ([`br2-external/`](br2-external/) + [`mediad/`](mediad/)): distro Buildroot che fa da
  **hotspot WiFi con captive portal** e serve una **web app di Film/Serie TV**, leggendo i
  contenuti da una **chiavetta USB**. Server scritto in Go (stdlib), streaming con HTTP Range.
- **Tool PC** ([`ingest/`](ingest/)): app **Windows con GUI** (Python + PySide6) che indicizza i
  video dal PC, scarica i metadati da TMDB, **normalizza a H.264/AAC MP4** e prepara la chiavetta.

Le due parti dialogano tramite il contratto [`docs/USB-LAYOUT.md`](docs/USB-LAYOUT.md).

```
[ Tool Windows (ingest/) ] --scrive--> [ chiavetta USB "MEDIA" ] --legge--> [ Orange Pi (OS + mediad) ]
```

## Compilare l'immagine

- **In cloud (consigliato)**: il workflow [GitHub Actions](.github/workflows/build-image.yml)
  (`Build PocketCinema image`) costruisce `sdcard.img` sui runner e lo pubblica come *artifact*.
  Avvialo da **Actions → Build PocketCinema image → Run workflow**.
- **In locale (host Linux)**: `./build.sh` → `output/images/sdcard.img`. Serve una toolchain host
  di base; la prima build è lunga (costruisce la toolchain da zero).

## Documentazione

- [docs/SETUP.md](docs/SETUP.md) — setup completo end-to-end
- [docs/FLASH.md](docs/FLASH.md) — scrivere l'immagine sulla microSD
- [docs/ANDROID.md](docs/ANDROID.md) — app Android che legge dalla chiavetta (APK)
- [docs/USB-LAYOUT.md](docs/USB-LAYOUT.md) — contratto della chiavetta (`catalog.json`)
- [ingest/README.md](ingest/README.md) — tool di ingestion Windows

## Note

- **No transcoding on-device**: l'H2+ non transcodifica a runtime → i video devono essere già
  H.264/AAC MP4 (lo garantisce il tool PC).
- **WiFi XR819**: driver out-of-tree, instabile in AP. Il pacchetto `xradio` è **disattivo di
  default** (l'immagine compila/avvia sempre); piano B documentato: dongle USB RTL8188EUS.
