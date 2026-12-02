// Command mediad is the on-device media server + captive portal for the
// Orange Pi Zero PocketCinema. It serves a splash page, a single-page media
// app, a JSON API over the SQLite catalog on the USB stick, and streams video
// files with HTTP Range support. See docs/USB-LAYOUT.md for the data contract.
package main

import (
	"embed"
	"io/fs"
	"log"
	"net/http"
	"os"
	"strings"
	"time"
)

//go:embed web
var webFS embed.FS

// App holds shared state and handlers.
type App struct {
	cfg        Config
	store      *Store
	splashHTML []byte
	appHTML    []byte
}

func newApp(cfg Config) (*App, error) {
	splash, err := webFS.ReadFile("web/splash.html")
	if err != nil {
		return nil, err
	}
	appHTML, err := webFS.ReadFile("web/app.html")
	if err != nil {
		return nil, err
	}
	// Inject the configured site name into the templates (simple placeholder).
	splash = inject(splash, cfg)
	appHTML = inject(appHTML, cfg)
	return &App{
		cfg:        cfg,
		store:      NewStore(cfg.MediaDir),
		splashHTML: splash,
		appHTML:    appHTML,
	}, nil
}

func inject(b []byte, cfg Config) []byte {
	s := string(b)
	s = strings.ReplaceAll(s, "{{SITE_NAME}}", cfg.SiteName)
	s = strings.ReplaceAll(s, "{{WIFI_NAME}}", cfg.WifiName)
	return []byte(s)
}

func (app *App) routes() http.Handler {
	mux := http.NewServeMux()

	// Static assets (css/js) embedded in the binary.
	staticFS, _ := fs.Sub(webFS, "web/static")
	mux.Handle("GET /static/", http.StripPrefix("/static/", http.FileServer(http.FS(staticFS))))

	// Media app + API.
	mux.HandleFunc("GET /app", app.serveApp)
	mux.HandleFunc("GET /app/", app.serveApp)
	mux.HandleFunc("GET /api/status", app.handleStatus)
	mux.HandleFunc("GET /api/movies", app.handleMovies)
	mux.HandleFunc("GET /api/movies/{id}", app.handleMovie)
	mux.HandleFunc("GET /api/series", app.handleSeriesList)
	mux.HandleFunc("GET /api/series/{id}", app.handleSeries)
	mux.HandleFunc("GET /api/search", app.handleSearch)

	// Media delivery.
	mux.HandleFunc("GET /stream/movie/{id}", app.handleStreamMovie)
	mux.HandleFunc("GET /stream/episode/{id}", app.handleStreamEpisode)
	mux.HandleFunc("GET /m/{path...}", app.handleArt)

	// Catch-all: splash page + captive-portal detection sink.
	mux.HandleFunc("/", app.serveSplash)

	return logRequests(mux)
}

func main() {
	log.SetFlags(log.LstdFlags)
	cfg := loadConfig()
	app, err := newApp(cfg)
	if err != nil {
		log.Fatalf("mediad: init: %v", err)
	}

	srv := &http.Server{
		Addr:              cfg.Listen,
		Handler:           app.routes(),
		ReadHeaderTimeout: 10 * time.Second,
		// No write timeout: video streams can be long-lived.
	}
	log.Printf("mediad: listening on %s, media dir %s", cfg.Listen, cfg.MediaDir)
	if err := srv.ListenAndServe(); err != nil {
		log.Printf("mediad: server stopped: %v", err)
		os.Exit(1)
	}
}

// logRequests is a tiny access logger.
func logRequests(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		next.ServeHTTP(w, r)
		log.Printf("%s %s %s", r.RemoteAddr, r.Method, r.URL.Path)
	})
}
