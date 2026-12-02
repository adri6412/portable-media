# Scrivere l'immagine sulla microSD

L'immagine `output/images/sdcard.img` contiene già partizioni, bootloader (U-Boot),
kernel e rootfs: va scritta **grezza** sulla microSD (non copiata come file).

Serve una microSD da **≥ 1 GB** (i contenuti stanno sulla chiavetta USB, non qui).

## Windows

- **Balena Etcher** (consigliato, semplice): apri `sdcard.img`, scegli la microSD, *Flash*.
- oppure **Raspberry Pi Imager** → "Use custom image".

## Linux

Individua il device della microSD (**attenzione a non sbagliare disco**):

```bash
lsblk    # es. /dev/sdX o /dev/mmcblk0
sudo dd if=output/images/sdcard.img of=/dev/sdX bs=4M status=progress conv=fsync
sync
```

> Usa il **disco** (`/dev/sdX`, `/dev/mmcblk0`), non una partizione (`/dev/sdX1`).
> `dd` sovrascrive tutto il contenuto del device indicato: verifica due volte con `lsblk`.

## macOS

```bash
diskutil list                      # trova /dev/diskN della microSD
diskutil unmountDisk /dev/diskN
sudo dd if=output/images/sdcard.img of=/dev/rdiskN bs=4m
sync
```

## Dopo la scrittura

1. Estrai la microSD e inseriscila nell'Orange Pi Zero.
2. Inserisci la chiavetta **MEDIA** nella porta USB-A.
3. Alimenta via micro-USB. Prosegui con "Primo avvio" in [`SETUP.md`](SETUP.md).

## Aggiornare l'OS in seguito

Ricompila (`./build.sh`) e riscrivi la microSD con la nuova `sdcard.img`. I contenuti
sono sulla chiavetta USB, quindi **non si perde nulla** riflashando la scheda.
