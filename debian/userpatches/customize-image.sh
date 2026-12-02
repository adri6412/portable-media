#!/bin/bash
#
# customize-image.sh — Armbian image customization hook.
# Runs INSIDE the target rootfs (armhf) under qemu-user, near the end of the
# Debian build. Turns a plain Armbian minimal into the PocketCinema appliance:
# installs the AP/portal stack, drops in mediad + our configs, and wires the
# systemd services. Mirrors the Buildroot overlay (S40ap/S45usbmedia/S50mediad).
#
# Args passed by Armbian: $1=RELEASE $2=LINUXFAMILY $3=BOARD $4=BUILD_DESKTOP
set -euo pipefail

Main() {
	export DEBIAN_FRONTEND=noninteractive

	echo "== PocketCinema: installing AP/portal packages =="
	apt-get update
	apt-get install -y --no-install-recommends \
		hostapd dnsmasq nftables iw rfkill wireless-regdb \
		dosfstools exfatprogs util-linux openssh-server

	echo "== PocketCinema: deploying overlay (configs, services, mediad) =="
	# Armbian mounts userpatches/overlay at /tmp/overlay inside the chroot.
	cp -a /tmp/overlay/etc/. /etc/
	cp -a /tmp/overlay/usr/. /usr/
	chmod 0755 /usr/local/sbin/pocketcinema-netup \
		/usr/local/sbin/pocketcinema-usbmedia \
		/usr/local/sbin/pocketcinema-ready \
		/usr/bin/mediad
	mkdir -p /mnt/media

	echo "== PocketCinema: load XR819 wifi module at boot =="
	grep -qxF xradio_wlan /etc/modules 2>/dev/null || echo xradio_wlan >>/etc/modules

	echo "== PocketCinema: disabling conflicting stock services =="
	# We drive hostapd/dnsmasq via our own units; silence the stock ones and
	# systemd-resolved so :53 / wlan0 are ours on this closed network.
	systemctl disable hostapd.service 2>/dev/null || true
	systemctl mask hostapd.service 2>/dev/null || true
	systemctl disable dnsmasq.service 2>/dev/null || true
	systemctl mask dnsmasq.service 2>/dev/null || true
	systemctl disable systemd-resolved.service 2>/dev/null || true
	systemctl mask systemd-resolved.service 2>/dev/null || true
	# Armbian's wifi helpers would fight our static AP.
	systemctl disable NetworkManager.service 2>/dev/null || true
	systemctl mask wpa_supplicant.service 2>/dev/null || true

	echo "== PocketCinema: wired LAN service access (DHCP on eth0) + SSH =="
	# We disabled NetworkManager (it would fight the static wlan0 AP), which
	# also left eth0 without DHCP. systemd-networkd takes over just the wired
	# NIC (see /etc/systemd/network/10-eth0.network) so you can SSH in to
	# diagnose headless. wlan0 stays owned by pocketcinema-netup.
	systemctl enable systemd-networkd.service
	# Don't let "wait for network online" stall boot ~2 min when no LAN cable
	# is attached (the normal case: the appliance runs on WiFi).
	systemctl mask systemd-networkd-wait-online.service 2>/dev/null || true
	systemctl unmask ssh.service 2>/dev/null || true
	systemctl enable ssh.service 2>/dev/null || systemctl enable sshd.service 2>/dev/null || true

	echo "== PocketCinema: enabling appliance services =="
	systemctl enable pocketcinema-netup.service
	systemctl enable pocketcinema-hostapd.service
	systemctl enable pocketcinema-dnsmasq.service
	systemctl enable pocketcinema-usbmedia.service
	systemctl enable mediad.service
	systemctl enable pocketcinema-ready.service

	echo "== PocketCinema: headless appliance tweaks =="
	# Skip Armbian's interactive first-login wizard; set a known root password.
	rm -f /root/.not_logged_in_yet 2>/dev/null || true
	echo 'root:pocketcinema' | chpasswd
	echo REGDOMAIN=IT >/etc/default/crda 2>/dev/null || true

	echo "== PocketCinema: customization done =="
}

Main "$@"
