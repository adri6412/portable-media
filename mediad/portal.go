package main

import (
	"net/http"
)

// serveSplash renders the captive-portal splash page. It is also the catch-all
// for unknown hosts/paths: because dnsmasq resolves every domain to the Pi and
// nftables redirects :80 here, the OS captive-portal probes (Android
// /generate_204, Apple /hotspot-detect.html, Windows /connecttest.txt, ...) all
// land here and receive this page, which makes the "sign in" popup appear and
// show the splash. The page's button then navigates to /app.
func (app *App) serveSplash(w http.ResponseWriter, r *http.Request) {
	// Only GET/HEAD make sense for the portal; everything else 404s.
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	if r.Method == http.MethodHead {
		return
	}
	w.Write(app.splashHTML)
}

// serveApp renders the single-page media application.
func (app *App) serveApp(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Write(app.appHTML)
}
