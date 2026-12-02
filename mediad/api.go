package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"strconv"
)

// pathID parses the {id} path value as int64, writing 404 on failure.
func pathID(w http.ResponseWriter, r *http.Request) (int64, bool) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil {
		http.NotFound(w, r)
		return 0, false
	}
	return id, true
}

func writeJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_ = json.NewEncoder(w).Encode(v)
}

// apiError reports an error as JSON. Missing catalog is a soft 503 so the app
// can show the "insert the stick" screen.
func (app *App) apiError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, errNoCatalog):
		w.WriteHeader(http.StatusServiceUnavailable)
		writeJSON(w, map[string]string{"error": "no_media"})
	case errors.Is(err, os.ErrNotExist):
		w.WriteHeader(http.StatusNotFound)
		writeJSON(w, map[string]string{"error": "not_found"})
	default:
		w.WriteHeader(http.StatusInternalServerError)
		writeJSON(w, map[string]string{"error": err.Error()})
	}
}

func (app *App) handleStatus(w http.ResponseWriter, r *http.Request) {
	st := app.store.Status()
	st.SiteName = app.cfg.SiteName
	st.WifiName = app.cfg.WifiName
	writeJSON(w, st)
}

func (app *App) handleMovies(w http.ResponseWriter, r *http.Request) {
	movies, err := app.store.Movies()
	if err != nil {
		app.apiError(w, err)
		return
	}
	if movies == nil {
		movies = []Movie{}
	}
	writeJSON(w, movies)
}

func (app *App) handleMovie(w http.ResponseWriter, r *http.Request) {
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	m, err := app.store.Movie(id)
	if err != nil {
		app.apiError(w, err)
		return
	}
	writeJSON(w, m)
}

func (app *App) handleSeriesList(w http.ResponseWriter, r *http.Request) {
	series, err := app.store.SeriesList()
	if err != nil {
		app.apiError(w, err)
		return
	}
	if series == nil {
		series = []Series{}
	}
	writeJSON(w, series)
}

func (app *App) handleSeries(w http.ResponseWriter, r *http.Request) {
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	se, err := app.store.Series(id)
	if err != nil {
		app.apiError(w, err)
		return
	}
	writeJSON(w, se)
}

func (app *App) handleSearch(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query().Get("q")
	res, err := app.store.Search(q)
	if err != nil {
		app.apiError(w, err)
		return
	}
	writeJSON(w, res)
}
