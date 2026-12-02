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

# Standard library only: no module downloads, no cgo. We drive `go build`
# directly (generic-package) instead of golang-package, whose GOPATH/import-path
# computation mis-handles a local SITE with an absolute path and ends up asking
# go to build a bogus package like "home/home/runner/." -> build failure.
MEDIAD_DEPENDENCIES = host-go

# H2+ is a Cortex-A7 (ARMv7). CGO off -> fully static binary, no cross toolchain
# needed. GOROOT matches where host-go installs the toolchain.
define MEDIAD_BUILD_CMDS
	cd $(@D) && \
	GO111MODULE=on GOPROXY=off GOTOOLCHAIN=local \
	GOROOT="$(HOST_DIR)/lib/go" \
	GOPATH="$(@D)/_gopath" \
	GOCACHE="$(@D)/_gocache" \
	CGO_ENABLED=0 GOOS=linux GOARCH=arm GOARM=7 \
	PATH="$(HOST_DIR)/bin:$(BR_PATH)" \
	$(HOST_DIR)/bin/go build -trimpath -ldflags "-s -w" -o $(@D)/bin/mediad .
endef

define MEDIAD_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/bin/mediad $(TARGET_DIR)/usr/bin/mediad
endef

$(eval $(generic-package))
