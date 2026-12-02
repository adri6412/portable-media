package main

import (
	"net/http"
	"path"
	"path/filepath"
	"strings"
)

// normalize lowercases and trims a search term.
func normalize(s string) string { return strings.ToLower(strings.TrimSpace(s)) }

// containsFold reports whether title contains the already-lowercased needle.
func containsFold(title, needleLower string) bool {
	return strings.Contains(strings.ToLower(title), needleLower)
}

// safeJoin joins a root with an untrusted relative path from the catalog,
// guaranteeing the result stays within root. Returns ("", false) on escape.
func safeJoin(root, rel string) (string, bool) {
	// Normalise to forward slashes (catalog stores them that way) then clean.
	clean := path.Clean("/" + strings.ReplaceAll(rel, `\`, "/"))
	full := filepath.Join(root, filepath.FromSlash(clean))
	rootAbs := filepath.Clean(root) + string(filepath.Separator)
	if !strings.HasPrefix(filepath.Clean(full)+string(filepath.Separator), rootAbs) {
		return "", false
	}
	return full, true
}

// serveMediaFile streams a catalog-relative file with HTTP Range support.
// http.ServeFile handles Range requests (206 Partial Content), Content-Type and
// conditional requests, which is exactly what the <video> element needs.
func (app *App) serveMediaFile(w http.ResponseWriter, r *http.Request, rel string) {
	full, ok := safeJoin(app.cfg.MediaDir, rel)
	if !ok {
		http.Error(w, "forbidden", http.StatusForbidden)
		return
	}
	http.ServeFile(w, r, full)
}

// handleStreamMovie serves /stream/movie/{id}.
func (app *App) handleStreamMovie(w http.ResponseWriter, r *http.Request) {
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	rel, err := app.store.fileForMovie(id)
	if err != nil || rel == "" {
		http.NotFound(w, r)
		return
	}
	app.serveMediaFile(w, r, rel)
}

// handleStreamEpisode serves /stream/episode/{id}.
func (app *App) handleStreamEpisode(w http.ResponseWriter, r *http.Request) {
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	rel, err := app.store.fileForEpisode(id)
	if err != nil || rel == "" {
		http.NotFound(w, r)
		return
	}
	app.serveMediaFile(w, r, rel)
}

// handleArt serves /m/{path...} from <mediaDir>/<path>, restricted to the art/ subtree.
func (app *App) handleArt(w http.ResponseWriter, r *http.Request) {
	rel := r.PathValue("path")
	clean := strings.TrimPrefix(path.Clean("/"+strings.ReplaceAll(rel, `\`, "/")), "/")
	if clean != "art" && !strings.HasPrefix(clean, "art/") {
		http.Error(w, "forbidden", http.StatusForbidden)
		return
	}
	full, ok := safeJoin(app.cfg.MediaDir, clean)
	if !ok {
		http.Error(w, "forbidden", http.StatusForbidden)
		return
	}
	w.Header().Set("Cache-Control", "public, max-age=86400")
	http.ServeFile(w, r, full)
}
