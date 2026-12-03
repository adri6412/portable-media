#!/bin/sh
#
# post-build.sh — runs after the rootfs is assembled, before image creation.
# Buildroot passes TARGET_DIR as the first argument.
#
set -e
TARGET_DIR="$1"

# Make sure our init scripts are executable (git/overlay copy may drop +x).
for s in S40ap S45usbmedia S50mediad S99ready; do
	[ -f "$TARGET_DIR/etc/init.d/$s" ] && chmod 0755 "$TARGET_DIR/etc/init.d/$s"
done

# Our helper scripts likewise.
[ -f "$TARGET_DIR/usr/local/sbin/pocketcinema-diag" ] && \
	chmod 0755 "$TARGET_DIR/usr/local/sbin/pocketcinema-diag"

# Mount point for the USB media stick.
mkdir -p "$TARGET_DIR/mnt/media"
