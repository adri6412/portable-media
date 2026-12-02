package main

import (
	"bufio"
	"os"
	"strings"
)

// Config holds the runtime configuration for mediad.
type Config struct {
	Listen   string // address:port to listen on (e.g. ":80")
	MediaDir string // mount point of the USB stick (root of the contract layout)
	SiteName string // shown on the splash page and in the app header
	WifiName string // SSID shown on the splash page (informational)
}

// SchemaVersion is the maximum USB-contract schema version this build understands.
const SchemaVersion = 1

func defaultConfig() Config {
	return Config{
		Listen:   ":80",
		MediaDir: "/mnt/media",
		SiteName: "PocketCinema",
		WifiName: "PocketCinema",
	}
}

// loadConfig builds the configuration from defaults, an optional key=value file,
// then environment variables (env wins). The file path is given by MEDIAD_CONFIG
// or defaults to /etc/mediad/mediad.conf.
func loadConfig() Config {
	cfg := defaultConfig()

	path := os.Getenv("MEDIAD_CONFIG")
	if path == "" {
		path = "/etc/mediad/mediad.conf"
	}
	if kv, err := readKV(path); err == nil {
		applyKV(&cfg, kv)
	}

	// Environment overrides.
	applyKV(&cfg, map[string]string{
		"LISTEN":    os.Getenv("MEDIAD_LISTEN"),
		"MEDIA_DIR": os.Getenv("MEDIAD_MEDIA_DIR"),
		"SITE_NAME": os.Getenv("MEDIAD_SITE_NAME"),
		"WIFI_NAME": os.Getenv("MEDIAD_WIFI_NAME"),
	})
	return cfg
}

func applyKV(cfg *Config, kv map[string]string) {
	if v := kv["LISTEN"]; v != "" {
		cfg.Listen = v
	}
	if v := kv["MEDIA_DIR"]; v != "" {
		cfg.MediaDir = v
	}
	if v := kv["SITE_NAME"]; v != "" {
		cfg.SiteName = v
	}
	if v := kv["WIFI_NAME"]; v != "" {
		cfg.WifiName = v
	}
}

func readKV(path string) (map[string]string, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()

	kv := make(map[string]string)
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, val, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		val = strings.TrimSpace(val)
		val = strings.Trim(val, `"'`)
		kv[strings.TrimSpace(key)] = val
	}
	return kv, sc.Err()
}
