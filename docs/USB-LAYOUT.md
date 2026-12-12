# Contratto chiavetta USB — `MEDIA`

Questa è l'**interfaccia condivisa** fra il tool di ingestion (Windows) e il server
`mediad` (Orange Pi). Entrambi i lati devono rispettare esattamente questa struttura.

## Supporto fisico

- Chiavetta USB formattata **exFAT** (consigliato, nessun limite 4 GB per file) o **FAT32**.
- **Label del volume: `MEDIA`** (il Pi monta la partizione cercando questa label).
- `mediad` monta la chiavetta in **sola lettura**; solo il tool PC ci scrive.

## Struttura delle cartelle

Tutti i percorsi memorizzati nel catalogo sono **relativi alla radice della chiavetta**
(usano `/` come separatore, anche su Windows), così il mount point sul Pi è irrilevante.

```
/
├── catalog.json                       # indice completo (vedi schema sotto)
├── media/
│   ├── movies/
│   │   └── <movie_id>/
│   │       └── <slug>.mp4             # H.264 + AAC, faststart
│   └── series/
│       └── <series_id>/
│           └── s<NN>e<MM>.mp4         # es. s01e03.mp4
└── art/
    ├── movies/<movie_id>/poster.jpg   # e backdrop.jpg
    ├── series/<series_id>/poster.jpg  # e backdrop.jpg
    │   └── s<NN>/poster.jpg           # locandina stagione (opzionale)
    └── series/<series_id>/s<NN>e<MM>.jpg   # still episodio (opzionale)
```

Vincoli serviti da `mediad`:

- I percorsi **art** (`*_path`) devono stare sotto `art/`: `mediad` serve le immagini
  solo dal sottoalbero `art/` (handler `/m/…`). Qualsiasi path fuori da `art/` non viene mostrato.
- I percorsi **video** (`file_path`) stanno tipicamente sotto `media/`; `mediad` li apre
  in streaming con supporto **HTTP Range** (`<video>` HTML5 fa seek/play).
- Separatore sempre `/`. Niente `..` nei path (vengono rifiutati).

## `catalog.json`

Un unico file JSON UTF-8 nella radice. `mediad` lo ricarica automaticamente quando ne
cambia la data di modifica (hot-plug della chiavetta compreso). Struttura (le chiavi
`*_path` sono quelle **scritte dal tool**; i campi calcolati come `poster`/`stream_url`
NON vanno scritti — li aggiunge `mediad` a runtime):

```jsonc
{
  "schema_version": 1,                  // intero; mediad rifiuta versioni > quella che supporta
  "generated_at": "2026-12-02T10:30:00Z",
  "generator": "pocketcinema-ingest 1.0.0",

  "movies": [
    {
      "id": 27205,                      // intero univoco, chiave primaria (consigliato: tmdb_id)
      "tmdb_id": 27205,
      "title": "Inception",
      "year": 2010,
      "overview": "…",
      "runtime_min": 148,
      "genres": "Azione, Fantascienza",  // stringa libera (CSV leggibile)
      "rating": 8.4,                     // 0–10
      "poster_path": "art/movies/27205/poster.jpg",
      "backdrop_path": "art/movies/27205/backdrop.jpg",
      "file_path": "media/movies/27205/inception.mp4",
      "duration_s": 8880,                // durata reale del file (da ffprobe)
      "width": 1280,
      "height": 720
    }
  ],

  "series": [
    {
      "id": 1399,
      "tmdb_id": 1399,
      "title": "Game of Thrones",
      "year": 2011,
      "overview": "…",
      "genres": "Dramma, Fantasy",
      "rating": 8.4,
      "poster_path": "art/series/1399/poster.jpg",
      "backdrop_path": "art/series/1399/backdrop.jpg",
      "seasons": [
        {
          "season_no": 1,
          "overview": "…",
          "poster_path": "art/series/1399/s01/poster.jpg",
          "episodes": [
            {
              "id": 13990103,            // intero univoco tra TUTTI gli episodi (vedi sotto)
              "season_no": 1,
              "episode_no": 3,
              "title": "Lord Snow",
              "overview": "…",
              "runtime_min": 58,
              "still_path": "art/series/1399/s01e03.jpg",
              "file_path": "media/series/1399/s01e03.mp4",
              "duration_s": 3480
            }
          ]
        }
      ]
    }
  ]
}
```

### Regole sugli `id`

- `movies[].id` e `series[].id`: interi univoci **nel rispettivo elenco**. Consigliato
  usare il `tmdb_id` (stabile e già univoco) così la ri-esecuzione del tool aggiorna la
  stessa voce senza duplicarla.
- `episodes[].id`: intero univoco **tra tutti gli episodi di tutte le serie**. Schema
  consigliato, stabile e senza bisogno di un contatore persistente:
  `series_tmdb_id * 10000 + season_no * 100 + episode_no`
  (es. serie 1399, S01E03 → `1399*10000 + 1*100 + 3 = 13990103`).
- Campi stringa vuoti ammessi (`""`); campi assenti trattati come vuoti/zero.

### Idempotenza

La ri-esecuzione del tool **unisce** (merge) il `catalog.json` già presente sulla chiavetta
con quanto elaborato in quella esecuzione: le voci con lo stesso `id` vengono aggiornate,
le altre restano; per le serie gli episodi si sommano (chiave: `episodes[].id`). Così
aggiungere pochi file non cancella il resto della libreria. Prima di scrivere, il file
precedente viene salvato come `catalog.json.bak`. Usare `id` stabili (TMDB) evita duplicati.

## Versionamento

`schema_version` (attuale: **1**). `mediad` serve una versione `<=` di quella che
conosce; se trova una versione maggiore mostra un errore invece di interpretare male i
dati. Qualsiasi modifica incompatibile a questo contratto incrementa il numero su
entrambi i lati.
