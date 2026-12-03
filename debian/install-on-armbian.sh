#!/usr/bin/env bash
#
# install-on-armbian.sh — turn an ALREADY-INSTALLED Armbian/Debian system into
# the PocketCinema appliance, without reflashing. It is the live-system twin of
# userpatches/customize-image.sh: it installs the AP/portal stack, drops in the
# same overlay (configs + services + helper scripts) and mediad, and wires the
# systemd units.
#
# Run it ON THE BOARD, as root, from a checkout of this repo:
#     git clone https://github.com/adri6412/portable-media
#     cd portable-media/debian
#     sudo ./install-on-armbian.sh
#
# mediad is a compiled binary (not committed). It is obtained, in order:
#   1. --mediad <path>  (or env MEDIAD_BIN)         explicit prebuilt binary
#   2. userpatches/overlay/usr/bin/mediad           if already present
#   3. built from ../mediad with the system's Go    if `go` is installed
#   4. otherwise: the script stops and prints the cross-compile command
#
# WARNING: this repurposes the machine into a CLOSED Wi-Fi AP appliance:
# NetworkManager is disabled, wlan0 becomes a static 192.168.4.1 AP, DNS is
# hijacked for the captive portal, and SSH is opened to root with a password.
# Networking services are only ENABLED (not started) so your current SSH
# session is not dropped; everything takes effect on the next reboot.
#
set -euo pipefail

# --- locate repo (this script lives in <repo>/debian) --------------------
SELF="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$SELF/.." && pwd)"
OVERLAY="$SELF/userpatches/overlay"

ASSUME_YES=no
MEDIAD_BIN="${MEDIAD_BIN:-}"
SET_ROOT_PW=no
DO_REBOOT=no

usage() {
	cat <<EOF
Usage: sudo $0 [options]
  --mediad <path>   Use this prebuilt mediad binary instead of building it.
  --set-root-pw     Also set the root password to 'pocketcinema'.
  --reboot          Reboot automatically when done.
  -y, --yes         Do not ask for confirmation.
  -h, --help        Show this help.
EOF
}

while [ $# -gt 0 ]; do
	case "$1" in
		--mediad) MEDIAD_BIN="$2"; shift 2 ;;
		--set-root-pw) SET_ROOT_PW=yes; shift ;;
		--reboot) DO_REBOOT=yes; shift ;;
		-y|--yes) ASSUME_YES=yes; shift ;;
		-h|--help) usage; exit 0 ;;
		*) echo "Opzione sconosciuta: $1" >&2; usage; exit 2 ;;
	esac
done

# --- sanity checks -------------------------------------------------------
[ "$(id -u)" -eq 0 ] || { echo "Devi eseguirlo come root (usa sudo)." >&2; exit 1; }
command -v systemctl >/dev/null 2>&1 || { echo "Serve un sistema con systemd (Armbian/Debian)." >&2; exit 1; }
command -v apt-get   >/dev/null 2>&1 || { echo "Serve apt-get (Debian/Armbian)." >&2; exit 1; }

# If run as a standalone copy (no repo around it), fetch the repo from GitHub
# so the overlay files and mediad sources are available.
REPO_URL="https://github.com/adri6412/portable-media"
CLEANUP_TMP=""
if [ ! -d "$OVERLAY" ]; then
	echo "Overlay non trovato in locale: scarico il repo da $REPO_URL ..."
	TMP="$(mktemp -d)"
	CLEANUP_TMP="$TMP"
	if command -v git >/dev/null 2>&1; then
		git clone --depth 1 "$REPO_URL" "$TMP/portable-media" >/dev/null 2>&1 \
			|| { echo "git clone fallito (connessione a GitHub?)." >&2; exit 1; }
	elif command -v curl >/dev/null 2>&1; then
		curl -fsSL "$REPO_URL/archive/refs/heads/main.tar.gz" | tar -xz -C "$TMP"
		mv "$TMP"/portable-media-* "$TMP/portable-media" 2>/dev/null || true
	elif command -v wget >/dev/null 2>&1; then
		wget -qO- "$REPO_URL/archive/refs/heads/main.tar.gz" | tar -xz -C "$TMP"
		mv "$TMP"/portable-media-* "$TMP/portable-media" 2>/dev/null || true
	else
		echo "Serve git oppure curl/wget per scaricare il repo." >&2; exit 1
	fi
	REPO="$TMP/portable-media"
	SELF="$REPO/debian"
	OVERLAY="$SELF/userpatches/overlay"
fi
[ -d "$OVERLAY" ] || { echo "Overlay ancora non trovato in $OVERLAY (download fallito?)." >&2; exit 1; }
trap '[ -n "$CLEANUP_TMP" ] && rm -rf "$CLEANUP_TMP"' EXIT

ARCH="$(uname -m)"
case "$ARCH" in
	armv7l|armv6l|aarch64|arm64) : ;;
	*) echo "ATTENZIONE: architettura '$ARCH' non ARM. L'appliance e' pensata per Orange Pi Zero (armhf)." >&2 ;;
esac

echo
echo "=============================================================="
echo " PocketCinema — installazione su Armbian esistente"
echo "   repo:     $REPO"
echo "   overlay:  $OVERLAY"
echo "   NB: la macchina diventera' un AP Wi-Fi chiuso (wlan0 =>"
echo "       192.168.4.1), NetworkManager disabilitato, SSH root"
echo "       con password. Effetto al prossimo riavvio."
echo "=============================================================="
if [ "$ASSUME_YES" != yes ]; then
	printf "Procedo? [y/N] "
	read -r ans
	case "$ans" in y|Y|s|S) : ;; *) echo "Annullato."; exit 0 ;; esac
fi

export DEBIAN_FRONTEND=noninteractive

# --- 1. packages ---------------------------------------------------------
echo "== PocketCinema: installo i pacchetti dello stack AP/portale =="
apt-get update
apt-get install -y --no-install-recommends \
	hostapd dnsmasq nftables iw rfkill wireless-regdb \
	dosfstools exfatprogs util-linux openssh-server avahi-daemon

# --- 2. mediad binary ----------------------------------------------------
echo "== PocketCinema: preparo il binario mediad =="
install -d /usr/bin
if [ -n "$MEDIAD_BIN" ]; then
	echo "   uso il binario indicato: $MEDIAD_BIN"
	install -m 0755 "$MEDIAD_BIN" /usr/bin/mediad
elif [ -x "$OVERLAY/usr/bin/mediad" ]; then
	echo "   trovato gia' nell'overlay"
	install -m 0755 "$OVERLAY/usr/bin/mediad" /usr/bin/mediad
elif command -v go >/dev/null 2>&1; then
	echo "   compilo da sorgente con la Go di sistema (puo' richiedere RAM/swap)"
	( cd "$REPO/mediad" && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /usr/bin/mediad . )
	chmod 0755 /usr/bin/mediad
else
	cat >&2 <<EOF
ERRORE: nessun binario mediad e Go non e' installato su questa macchina.
Scegli una delle due:
  a) installa Go e rilancia:   sudo apt-get install -y golang && sudo $0
  b) compila mediad sul PC e passalo:
       cd mediad
       CGO_ENABLED=0 GOOS=linux GOARCH=arm GOARM=7 go build -trimpath -ldflags "-s -w" -o mediad .
       scp mediad root@<board>:/tmp/
     poi:  sudo $0 --mediad /tmp/mediad
EOF
	exit 1
fi
/usr/bin/mediad -version >/dev/null 2>&1 || true

# --- 3. deploy overlay ---------------------------------------------------
echo "== PocketCinema: copio l'overlay (configs, servizi, script) =="
cp -a "$OVERLAY/etc/." /etc/
[ -d "$OVERLAY/usr" ] && cp -a "$OVERLAY/usr/." /usr/
chmod 0755 /usr/local/sbin/pocketcinema-netup \
	/usr/local/sbin/pocketcinema-usbmedia \
	/usr/local/sbin/pocketcinema-ready \
	/usr/local/sbin/pocketcinema-diag \
	/usr/bin/mediad
install -d /mnt/media

echo "== PocketCinema: carico il modulo XR819 al boot =="
grep -qxF xradio_wlan /etc/modules 2>/dev/null || echo xradio_wlan >>/etc/modules

# --- 4. SSH + mDNS -------------------------------------------------------
echo "== PocketCinema: SSH (root+password) e mDNS =="
ssh-keygen -A 2>/dev/null || true
systemctl unmask ssh.service 2>/dev/null || true
systemctl disable ssh.socket 2>/dev/null || true
systemctl mask ssh.socket 2>/dev/null || true
systemctl enable ssh.service 2>/dev/null || systemctl enable sshd.service 2>/dev/null || true
systemctl enable avahi-daemon.service 2>/dev/null || true

# --- 5. disable conflicting stock services -------------------------------
echo "== PocketCinema: disabilito i servizi in conflitto =="
for u in hostapd.service dnsmasq.service systemd-resolved.service; do
	systemctl disable "$u" 2>/dev/null || true
	systemctl mask "$u" 2>/dev/null || true
done
# These fight the static AP; disabled but NOT stopped now (keeps your session).
systemctl disable NetworkManager.service 2>/dev/null || true
systemctl mask wpa_supplicant.service 2>/dev/null || true

# --- 6. wired LAN via networkd (service access) --------------------------
echo "== PocketCinema: eth0 in DHCP via systemd-networkd =="
systemctl enable systemd-networkd.service 2>/dev/null || true
systemctl mask systemd-networkd-wait-online.service 2>/dev/null || true

# --- 7. enable appliance services ----------------------------------------
echo "== PocketCinema: abilito i servizi dell'appliance =="
systemctl enable pocketcinema-netup.service
systemctl enable pocketcinema-hostapd.service
systemctl enable pocketcinema-dnsmasq.service
systemctl enable pocketcinema-usbmedia.service
systemctl enable mediad.service
systemctl enable pocketcinema-ready.service
systemctl enable pocketcinema-diag.service

# --- 8. identity + optional root password --------------------------------
echo "== PocketCinema: hostname pocketcinema =="
echo pocketcinema >/etc/hostname
printf '127.0.0.1\tlocalhost\n127.0.1.1\tpocketcinema\n' >/etc/hosts
echo REGDOMAIN=IT >/etc/default/crda 2>/dev/null || true
if [ "$SET_ROOT_PW" = yes ]; then
	echo "== PocketCinema: imposto la password di root =="
	echo 'root:pocketcinema' | chpasswd
fi

echo
echo "=============================================================="
echo " Fatto. Riavvia per attivare AP + portale:   sudo reboot"
echo " Dopo il riavvio:"
echo "   - LED verde in heartbeat = stack arrivato in fondo"
echo "   - via LAN:  ssh root@pocketcinema.local   (o l'IP dal router)"
echo "   - Wi-Fi 'PocketCinema' => http://192.168.4.1/"
echo "   - se qualcosa non va, leggi pocketcinema-diag.txt sulla chiavetta"
echo "=============================================================="
if [ "$DO_REBOOT" = yes ]; then
	echo "Riavvio..."
	reboot
fi
