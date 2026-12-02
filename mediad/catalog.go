package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"
)

// ----- data models -----
//
// The on-disk JSON (catalog.json) uses the *_path fields. The computed URL
// fields (Poster/Backdrop/Still/StreamURL) are filled in after loading and
// are what the browser app consumes. File paths are only used server-side.

type Movie struct {
	ID           int64   `json:"id"`
	TMDBID       int64   `json:"tmdb_id"`
	Title        string  `json:"title"`
	Year         int     `json:"year"`
	Overview     string  `json:"overview"`
	Runtime      int     `json:"runtime_min"`
	Genres       string  `json:"genres"`
	Rating       float64 `json:"rating"`
	PosterPath   string  `json:"poster_path"`
	BackdropPath string  `json:"backdrop_path"`
	FilePath     string  `json:"file_path"`
	Duration     int     `json:"duration_s"`
	Width        int     `json:"width"`
	Height       int     `json:"height"`
	// computed
	Poster    string `json:"poster"`
	Backdrop  string `json:"backdrop"`
	StreamURL string `json:"stream_url"`
}

type Series struct {
	ID           int64    `json:"id"`
	TMDBID       int64    `json:"tmdb_id"`
	Title        string   `json:"title"`
	Year         int      `json:"year"`
	Overview     string   `json:"overview"`
	Genres       string   `json:"genres"`
	Rating       float64  `json:"rating"`
	PosterPath   string   `json:"poster_path"`
	BackdropPath string   `json:"backdrop_path"`
	Seasons      []Season `json:"seasons,omitempty"`
	// computed
	Poster   string `json:"poster"`
	Backdrop string `json:"backdrop"`
}

type Season struct {
	SeasonNo   int       `json:"season_no"`
	Overview   string    `json:"overview"`
	PosterPath string    `json:"poster_path"`
	Episodes   []Episode `json:"episodes"`
	// computed
	Poster string `json:"poster"`
}

type Episode struct {
	ID        int64  `json:"id"`
	SeasonNo  int    `json:"season_no"`
	EpisodeNo int    `json:"episode_no"`
	Title     string `json:"title"`
	Overview  string `json:"overview"`
	Runtime   int    `json:"runtime_min"`
	StillPath string `json:"still_path"`
	FilePath  string `json:"file_path"`
	Duration  int    `json:"duration_s"`
	// computed
	Still     string `json:"still"`
	StreamURL string `json:"stream_url"`
}

// Catalog is the whole on-disk index.
type Catalog struct {
	SchemaVersion int      `json:"schema_version"`
	GeneratedAt   string   `json:"generated_at"`
	Generator     string   `json:"generator"`
	Movies        []Movie  `json:"movies"`
	Series        []Series `json:"series"`

	byMovie   map[int64]*Movie
	byEpisode map[int64]*Episode
}

// ----- store: loads catalog.json from the (hot-pluggable) USB mount lazily -----

type Store struct {
	mediaDir string

	mu       sync.Mutex
	cat      *Catalog
	loadedAt time.Time // mtime of catalog.json when we loaded it
}

func NewStore(mediaDir string) *Store { return &Store{mediaDir: mediaDir} }

func (s *Store) catalogPath() string { return filepath.Join(s.mediaDir, "catalog.json") }

var (
	errNoCatalog  = errors.New("no catalog")
	errBadVersion = errors.New("unsupported schema version")
)

// get returns the current catalog, (re)loading it if the file appeared or
// changed, and errNoCatalog if the stick/catalog is absent.
func (s *Store) get() (*Catalog, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	fi, err := os.Stat(s.catalogPath())
	if err != nil {
		s.cat = nil
		return nil, errNoCatalog
	}
	if s.cat != nil && fi.ModTime().Equal(s.loadedAt) {
		return s.cat, nil
	}

	data, err := os.ReadFile(s.catalogPath())
	if err != nil {
		s.cat = nil
		return nil, errNoCatalog
	}
	var cat Catalog
	if err := json.Unmarshal(data, &cat); err != nil {
		return nil, fmt.Errorf("catalog.json non valido: %w", err)
	}
	if cat.SchemaVersion > SchemaVersion {
		return nil, fmt.Errorf("%w: %d (max %d)", errBadVersion, cat.SchemaVersion, SchemaVersion)
	}
	enrich(&cat)
	s.cat = &cat
	s.loadedAt = fi.ModTime()
	return s.cat, nil
}

// enrich fills computed URL fields and builds lookup maps.
func enrich(c *Catalog) {
	c.byMovie = make(map[int64]*Movie, len(c.Movies))
	c.byEpisode = make(map[int64]*Episode)
	for i := range c.Movies {
		m := &c.Movies[i]
		m.Poster = artURL(m.PosterPath)
		m.Backdrop = artURL(m.BackdropPath)
		m.StreamURL = fmt.Sprintf("/stream/movie/%d", m.ID)
		c.byMovie[m.ID] = m
	}
	for i := range c.Series {
		se := &c.Series[i]
		se.Poster = artURL(se.PosterPath)
		se.Backdrop = artURL(se.BackdropPath)
		for j := range se.Seasons {
			sn := &se.Seasons[j]
			sn.Poster = artURL(sn.PosterPath)
			for k := range sn.Episodes {
				e := &sn.Episodes[k]
				e.Still = artURL(e.StillPath)
				e.StreamURL = fmt.Sprintf("/stream/episode/%d", e.ID)
				c.byEpisode[e.ID] = e
			}
		}
	}
}

// artURL turns a stored root-relative art path (e.g. "art/movies/12/poster.jpg")
// into a URL the browser can fetch via the restricted static handler.
func artURL(rel string) string {
	if rel == "" {
		return ""
	}
	return "/m/" + rel
}

// ----- queries -----

type Status struct {
	HasMedia    bool   `json:"has_media"`
	MovieCount  int    `json:"movie_count"`
	SeriesCount int    `json:"series_count"`
	SiteName    string `json:"site_name"`
	WifiName    string `json:"wifi_name"`
	Error       string `json:"error,omitempty"`
}

func (s *Store) Status() Status {
	cat, err := s.get()
	if err != nil {
		st := Status{}
		if err != errNoCatalog {
			st.Error = err.Error()
		}
		return st
	}
	return Status{HasMedia: true, MovieCount: len(cat.Movies), SeriesCount: len(cat.Series)}
}

func (s *Store) Movies() ([]Movie, error) {
	cat, err := s.get()
	if err != nil {
		return nil, err
	}
	return cat.Movies, nil
}

func (s *Store) Movie(id int64) (*Movie, error) {
	cat, err := s.get()
	if err != nil {
		return nil, err
	}
	m, ok := cat.byMovie[id]
	if !ok {
		return nil, os.ErrNotExist
	}
	return m, nil
}

// SeriesList returns series without the (potentially large) seasons payload.
func (s *Store) SeriesList() ([]Series, error) {
	cat, err := s.get()
	if err != nil {
		return nil, err
	}
	out := make([]Series, len(cat.Series))
	for i, se := range cat.Series {
		se.Seasons = nil
		out[i] = se
	}
	return out, nil
}

func (s *Store) Series(id int64) (*Series, error) {
	cat, err := s.get()
	if err != nil {
		return nil, err
	}
	for i := range cat.Series {
		if cat.Series[i].ID == id {
			return &cat.Series[i], nil
		}
	}
	return nil, os.ErrNotExist
}

func (s *Store) Search(q string) (map[string]any, error) {
	cat, err := s.get()
	if err != nil {
		return nil, err
	}
	ql := normalize(q)
	fm := []Movie{}
	for _, m := range cat.Movies {
		if ql == "" || containsFold(m.Title, ql) {
			fm = append(fm, m)
		}
	}
	fs := []Series{}
	for _, se := range cat.Series {
		if ql == "" || containsFold(se.Title, ql) {
			se.Seasons = nil
			fs = append(fs, se)
		}
	}
	return map[string]any{"movies": fm, "series": fs}, nil
}

func (s *Store) fileForMovie(id int64) (string, error) {
	cat, err := s.get()
	if err != nil {
		return "", err
	}
	if m, ok := cat.byMovie[id]; ok {
		return m.FilePath, nil
	}
	return "", os.ErrNotExist
}

func (s *Store) fileForEpisode(id int64) (string, error) {
	cat, err := s.get()
	if err != nil {
		return "", err
	}
	if e, ok := cat.byEpisode[id]; ok {
		return e.FilePath, nil
	}
	return "", os.ErrNotExist
}
