# PocketCinema — variante Debian (Armbian)

Immagine **alternativa** a quella Buildroot: stessa funzione (hotspot WiFi +
captive portal + mediad che serve Film/Serie dalla chiavetta USB), ma su base
**Debian bookworm** costruita con il framework **Armbian** per l'Orange Pi Zero.

Perché Armbian: fornisce già u-boot/kernel/DTB **mainline** corretti per
l'Allwinner H2+ e una `.img` avviabile. Noi aggiungiamo solo il nostro stack.

## Come si costruisce

In cloud, workflow [`build-debian.yml`](../.github/workflows/build-debian.yml)
(**Actions → Build PocketCinema Debian image → Run workflow**). Passi:

1. compila `mediad` statico armhf (`CGO_ENABLED=0 GOARCH=arm GOARM=7`);
2. clona `armbian/build`, inietta i nostri `userpatches/`;
3. build Armbian *minimal* per `orangepizero` / `bookworm`;
4. pubblica l'immagine come artifact `pocketcinema-debian-img`.

## Cosa fa `customize-image.sh`

Gira nel rootfs armhf (sotto qemu) a fine build e:

- installa `hostapd dnsmasq nftables iw rfkill wireless-regdb exfatprogs`;
- copia l'overlay (`etc/`, `usr/`) con configs, `mediad`, script e unit systemd;
- carica il modulo `xradio_wlan` al boot;
- maschera i servizi che darebbero fastidio (stock `hostapd`/`dnsmasq`,
  `systemd-resolved`, `NetworkManager`, `wpa_supplicant`);
- abilita i servizi PocketCinema;
- disattiva il wizard di primo avvio Armbian e imposta `root:pocketcinema`.

## Installare su un'Armbian già esistente (senza riflashare)

Se hai già un'Armbian installata sulla board, `install-on-armbian.sh` la
trasforma nell'appliance PocketCinema senza ricreare l'immagine. Esegui **sulla
board, come root**, da un checkout del repo:

```sh
git clone https://github.com/adri6412/portable-media
cd portable-media/debian
sudo ./install-on-armbian.sh
```

Fa le stesse cose di `customize-image.sh` (pacchetti, overlay, servizi, SSH,
avahi, hostname). `mediad` viene: preso da `--mediad <path>` se indicato, oppure
compilato con la Go di sistema, oppure — se Go manca — lo script ti stampa il
comando per cross-compilarlo sul PC e passarlo. Per sicurezza i servizi di rete
vengono **solo abilitati** (non avviati), così non perdi la sessione SSH: tutto
si attiva al **riavvio**. Opzioni: `--mediad`, `--set-root-pw`, `--reboot`, `-y`.

⚠️ Converte la macchina in un **AP Wi-Fi chiuso** (NetworkManager disattivato,
wlan0 statico, DNS dirottato per il portale, SSH root con password).

## Servizi (systemd) — equivalenti degli init.d Buildroot

| unit | fa | init.d Buildroot |
|------|----|------------------|
| `pocketcinema-netup.service` | wlan0 `192.168.4.1/24` + `nft` | parte di `S40ap` |
| `pocketcinema-hostapd.service` | hostapd (AP) | parte di `S40ap` |
| `pocketcinema-dnsmasq.service` | DHCP + DNS captive | parte di `S40ap` |
| `pocketcinema-usbmedia.service` | monta label `MEDIA` → `/mnt/media` | `S45usbmedia` |
| `mediad.service` | server + portale su :80 | `S50mediad` |

Le config (`hostapd.conf`, `dnsmasq.conf`, `nftables.conf`, `mediad.conf`) sono
le **stesse** della build Buildroot.

## Note

- **Repo Armbian saltato**: la build usa `SKIP_ARMBIAN_REPO=yes` perché
  `apt.armbian.com` è inaffidabile da CI (502/403) e bloccava l'`apt-get update`
  nel chroot. Non serve: tutti i pacchetti che installiamo stanno in Debian.
- **WiFi XR819**: stesso rischio della build Buildroot (driver instabile in AP).
  L'immagine si costruisce e avvia comunque; piano B = dongle USB RTL8188EUS.
- Immagine più grossa e più lenta al boot di quella Buildroot: è il prezzo di
  avere Debian completo (systemd, apt) al posto di BusyBox.
