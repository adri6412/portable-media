#!/usr/bin/env bash
#
# build.sh — build the PocketCinema Orange Pi Zero image with Buildroot.
#
# It clones a pinned Buildroot, starts from the in-tree orangepi_zero_defconfig
# (so kernel / U-Boot / SD-image wiring are inherited), appends the PocketCinema
# fragment, and builds. Output: output/images/sdcard.img
#
# Env overrides: BUILDROOT_VERSION, BUILDROOT_DIR, O (output dir), JOBS
#
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
EXT="$HERE/br2-external"
BR_VERSION="${BUILDROOT_VERSION:-2025.02.x}"   # maintenance branch (latest point release)
BR_DIR="${BUILDROOT_DIR:-$HERE/buildroot}"
OUT="${O:-$HERE/output}"
JOBS="${JOBS:-$(nproc)}"

if [ ! -d "$BR_DIR" ]; then
	echo ">> Cloning Buildroot ($BR_VERSION) ..."
	git clone --depth 1 --branch "$BR_VERSION" \
		https://gitlab.com/buildroot.org/buildroot.git "$BR_DIR"
fi

mkdir -p "$OUT"

echo ">> Base defconfig: orangepi_zero_defconfig"
make -C "$BR_DIR" BR2_EXTERNAL="$EXT" O="$OUT" orangepi_zero_defconfig

echo ">> Merging PocketCinema fragment"
cat "$EXT/configs/opizero_media.fragment" >>"$OUT/.config"
make -C "$BR_DIR" BR2_EXTERNAL="$EXT" O="$OUT" olddefconfig

# On a reused (CI-cached) output tree, force our own package to rebuild so its
# source changes always take effect even though the rest of the tree is built
# incrementally. Skipped on a clean build (no $OUT/build yet).
if [ -d "$OUT/build" ]; then
	echo ">> Reused output tree: forcing mediad rebuild"
	make -C "$BR_DIR" BR2_EXTERNAL="$EXT" O="$OUT" mediad-dirclean || true
fi

echo ">> Building (first build downloads sources and compiles a toolchain; be patient) ..."
make -C "$BR_DIR" BR2_EXTERNAL="$EXT" O="$OUT" -j"$JOBS"

echo
echo ">> Done."
ls -lh "$OUT/images/sdcard.img" 2>/dev/null || ls -lh "$OUT/images/"
echo ">> Flash with:  sudo dd if=$OUT/images/sdcard.img of=/dev/sdX bs=1M status=progress conv=fsync"
