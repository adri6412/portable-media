################################################################################
#
# mediad — PocketCinema on-device media server + captive portal
#
################################################################################

MEDIAD_VERSION = 1.0.0
# Local source: the Go module lives in <repo>/mediad, next to br2-external/.
MEDIAD_SITE = $(BR2_EXTERNAL_OPIZERO_PATH)/../mediad
MEDIAD_SITE_METHOD = local
MEDIAD_LICENSE = MIT

# Standard library only: no module downloads needed, so the build works fully
# offline regardless of the module flags Buildroot passes.

# Build the main package at the module root -> binary named "mediad".
MEDIAD_BUILD_TARGETS = .
MEDIAD_INSTALL_BINS = mediad

$(eval $(golang-package))
