"""TMDB metadata + artwork client (stdlib + requests).

Only the calls the tool needs: search movie/tv, details (genres, runtime,
overview, rating), season/episode details, and image URL building. Degrades
gracefully: with no api_key or no network, resolve() leaves the guessed
title/year and the pipeline still produces a working catalog (no art).
"""
from __future__ import annotations

import time
from typing import Optional

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

from .model import MovieMatch, SeriesMatch

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p"
POSTER_SIZE = "w500"
BACKDROP_SIZE = "w780"
STILL_SIZE = "w300"


class TMDBError(Exception):
    pass


class TMDB:
    def __init__(self, api_key: str, lang: str = "it-IT", timeout: int = 15):
        self.api_key = (api_key or "").strip()
        self.lang = lang
        self.timeout = timeout
        self._sess = requests.Session() if requests else None

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self._sess)

    def _get(self, path: str, **params) -> dict:
        if not self.enabled:
            raise TMDBError("TMDB non configurato (manca API key o requests)")
        params.setdefault("language", self.lang)
        headers = {}
        key = self.api_key
        # Support both v3 API keys (query param) and v4 bearer tokens.
        if key.count(".") >= 2 and len(key) > 100:
            headers["Authorization"] = f"Bearer {key}"
        else:
            params["api_key"] = key
        for attempt in range(3):
            r = self._sess.get(f"{API}{path}", params=params, headers=headers, timeout=self.timeout)
            if r.status_code == 429:  # rate limited
                time.sleep(1 + attempt)
                continue
            if r.status_code == 401:
                raise TMDBError("TMDB: API key non valida (401)")
            r.raise_for_status()
            return r.json()
        raise TMDBError("TMDB: troppe richieste (429)")

    # ----- search -----

    def search_movie(self, title: str, year: Optional[int] = None) -> list[dict]:
        p = {"query": title}
        if year:
            p["year"] = year
        return self._get("/search/movie", **p).get("results", [])

    def search_tv(self, title: str, year: Optional[int] = None) -> list[dict]:
        p = {"query": title}
        if year:
            p["first_air_date_year"] = year
        return self._get("/search/tv", **p).get("results", [])

    # ----- details -----

    def movie_details(self, movie_id: int) -> dict:
        return self._get(f"/movie/{movie_id}")

    def tv_details(self, tv_id: int) -> dict:
        return self._get(f"/tv/{tv_id}")

    def season_details(self, tv_id: int, season_no: int) -> dict:
        return self._get(f"/tv/{tv_id}/season/{season_no}")

    # ----- image URLs -----

    @staticmethod
    def poster_url(path: str) -> str:
        return f"{IMG}/{POSTER_SIZE}{path}" if path else ""

    @staticmethod
    def backdrop_url(path: str) -> str:
        return f"{IMG}/{BACKDROP_SIZE}{path}" if path else ""

    @staticmethod
    def still_url(path: str) -> str:
        return f"{IMG}/{STILL_SIZE}{path}" if path else ""

    # ----- high-level resolve helpers -----

    def resolve_movie(self, m: MovieMatch) -> MovieMatch:
        """Fill m from the best TMDB match (first search result). No-op if disabled."""
        if not self.enabled:
            return m
        results = self.search_movie(m.title, m.year)
        if not results:
            return m
        self.apply_movie(m, results[0]["id"])
        return m

    def apply_movie(self, m: MovieMatch, tmdb_id: int) -> MovieMatch:
        d = self.movie_details(tmdb_id)
        m.tmdb_id = d["id"]
        m.title = d.get("title") or m.title
        rd = (d.get("release_date") or "")[:4]
        if rd.isdigit():
            m.year = int(rd)
        m.overview = d.get("overview") or ""
        m.runtime_min = int(d.get("runtime") or 0)
        m.rating = float(d.get("vote_average") or 0.0)
        m.genres = ", ".join(g["name"] for g in d.get("genres", []))
        m.poster_url = self.poster_url(d.get("poster_path") or "")
        m.backdrop_url = self.backdrop_url(d.get("backdrop_path") or "")
        return m

    def resolve_series(self, s: SeriesMatch) -> SeriesMatch:
        if not self.enabled:
            return s
        results = self.search_tv(s.title, s.year)
        if not results:
            return s
        self.apply_series(s, results[0]["id"])
        return s

    def apply_series(self, s: SeriesMatch, tmdb_id: int) -> SeriesMatch:
        d = self.tv_details(tmdb_id)
        s.tmdb_id = d["id"]
        s.title = d.get("name") or s.title
        fad = (d.get("first_air_date") or "")[:4]
        if fad.isdigit():
            s.year = int(fad)
        s.overview = d.get("overview") or ""
        s.rating = float(d.get("vote_average") or 0.0)
        s.genres = ", ".join(g["name"] for g in d.get("genres", []))
        s.poster_url = self.poster_url(d.get("poster_path") or "")
        s.backdrop_url = self.backdrop_url(d.get("backdrop_path") or "")

        # Per-season / per-episode metadata, only for seasons we actually have.
        wanted_seasons = sorted({e.season for e in s.episodes})
        ep_index = {(e.season, e.episode): e for e in s.episodes}
        for sn in wanted_seasons:
            try:
                sd = self.season_details(tmdb_id, sn)
            except Exception:
                continue
            s.season_meta[sn] = {
                "overview": sd.get("overview") or "",
                "poster_url": self.poster_url(sd.get("poster_path") or ""),
            }
            for ed in sd.get("episodes", []):
                key = (sn, int(ed.get("episode_number") or 0))
                em = ep_index.get(key)
                if em:
                    em.title = ed.get("name") or ""
                    em.overview = ed.get("overview") or ""
                    em.runtime_min = int(ed.get("runtime") or 0)
                    em.still_url = self.still_url(ed.get("still_path") or "")
        return s

    def download(self, url: str, dest_path: str) -> bool:
        """Download an image to dest_path. Returns True on success."""
        if not (url and self._sess):
            return False
        try:
            r = self._sess.get(url, timeout=self.timeout)
            r.raise_for_status()
            with open(dest_path, "wb") as f:
                f.write(r.content)
            return True
        except Exception:
            return False
