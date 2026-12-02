################################################################################
#
# xradio — out-of-tree XR819 WiFi kernel module + firmware (Orange Pi Zero)
#
# NOTE: This is the single most fragile part of the build. The XR819 driver is
# not mainlined; this package pulls a community fork. You MUST pin a commit that
# compiles against the kernel version in the defconfig. Verify on real hardware.
# Robust alternative: a USB WiFi dongle (in-tree driver). See docs/SETUP.md.
#
################################################################################

# TODO(verify): pin to a commit that builds against your selected kernel.
XRADIO_VERSION = master
XRADIO_SITE = $(call github,fifteenhex,xradio,$(XRADIO_VERSION))
XRADIO_LICENSE = GPL-2.0
XRADIO_LICENSE_FILES = LICENSE

# Install the XR819 firmware shipped alongside the driver (if present in the
# repo's firmware/ directory) into /lib/firmware/xr819/.
define XRADIO_INSTALL_FIRMWARE
	if [ -d $(@D)/firmware ]; then \
		$(INSTALL) -d -m 0755 $(TARGET_DIR)/lib/firmware/xr819 ; \
		find $(@D)/firmware -maxdepth 1 -name '*.bin' -exec \
			$(INSTALL) -m 0644 {} $(TARGET_DIR)/lib/firmware/xr819/ \; ; \
	fi
endef
XRADIO_POST_INSTALL_TARGET_HOOKS += XRADIO_INSTALL_FIRMWARE

$(eval $(kernel-module))
$(eval $(generic-package))
