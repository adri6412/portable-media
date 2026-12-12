"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  for (const k of kids) n.append(k);
  return n;
};
const api = async (path) => {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error(r.status + " " + path);
  return r.json();
};

let MOVIES = [];
let SERIES = [];

async function boot() {
  try {
    const status = await api("/api/status");
    if (!status.has_media && status.error) return showNotice("⚠️", "Problema con il catalogo", status.error, true);
    if (!status.has_media) return showNotice("💾", "Nessuna chiavetta", NATIVE
      ? "Collega la chiavetta USB (OTG), poi tocca il pulsante e selezionala."
      : "Inserisci la chiavetta USB con i tuoi film e serie, poi ricarica.", true);
    if (status.error) return showNotice("⚠️", "Problema con il catalogo", status.error);

    [MOVIES, SERIES] = await Promise.all([api("/api/movies"), api("/api/series")]);
    render();
  } catch (e) {
    showNotice("⚠️", "Errore", String(e.message || e));
  }
}

// Nell'app Android (APK) la WebView espone `PCNative` per scegliere la chiavetta.
const NATIVE = typeof window.PCNative !== "undefined";
const pickButton = () => {
  const b = el("button", { className: "play-btn", textContent: "Seleziona chiavetta" });
  b.onclick = () => window.PCNative.pickDrive();
  return b;
};

function showNotice(ico, title, msg, offerPick = false) {
  const box = el("div", { className: "notice" },
    el("div", { className: "ico", textContent: ico }),
    el("h2", { textContent: title }),
    el("p", { textContent: msg }),
  );
  if (NATIVE && offerPick) {
    box.append(pickButton());
    const rb = el("button", { className: "play-btn", textContent: "Ricostruisci catalogo" });
    rb.style.marginLeft = "8px";
    rb.onclick = () => window.PCNative.rebuild();
    box.append(rb);
  }
  $("#main").replaceChildren(box);
}

function render(filter = "") {
  const f = filter.trim().toLowerCase();
  const movies = f ? MOVIES.filter((m) => m.title.toLowerCase().includes(f)) : MOVIES;
  const series = f ? SERIES.filter((s) => s.title.toLowerCase().includes(f)) : SERIES;

  const main = $("#main");
  main.replaceChildren();

  if (!movies.length && !series.length) {
    showNotice("🔎", "Nessun risultato", f ? "Prova un altro termine." : "Il catalogo è vuoto.");
    return;
  }
  if (movies.length) main.append(section("Film", movies.map((m) => posterCard(m, "movie"))));
  if (series.length) main.append(section("Serie TV", series.map((s) => posterCard(s, "series"))));
  if (NATIVE && !f) {
    const link = (text, fn) => {
      const a = el("a", { href: "#", textContent: text });
      a.style.cssText = "color:var(--muted);margin:0 12px";
      a.onclick = (e) => { e.preventDefault(); fn(); };
      return a;
    };
    main.append(el("p", { className: "center" },
      link("Cambia chiavetta", () => window.PCNative.pickDrive()),
      link("Ricostruisci catalogo", () => window.PCNative.rebuild())));
  }
}

function section(title, cards) {
  const grid = el("div", { className: "grid" });
  cards.forEach((c) => grid.append(c));
  return el("section", {},
    el("h2", { className: "section-title", textContent: title }), grid);
}

function posterCard(item, kind) {
  const card = el("div", { className: "poster" });
  if (item.poster) {
    const img = el("img", { loading: "lazy", alt: item.title });
    img.src = item.poster;
    img.onerror = () => card.replaceChildren(fallback(item.title), caption(item));
    card.append(img);
  } else {
    card.append(fallback(item.title));
  }
  card.append(caption(item));
  card.onclick = () => (kind === "movie" ? openMovie(item) : openSeries(item));
  return card;
}

const fallback = (title) => el("div", { className: "fallback", textContent: title });
const caption = (item) => el("div", { className: "cap",
  textContent: item.year ? `${item.title} (${item.year})` : item.title });

/* ---------- detail sheet ---------- */

function openSheet(buildBody) {
  const body = $("#sheet-body");
  body.replaceChildren();
  buildBody(body);
  $("#sheet").classList.remove("hidden");
}
function closeSheet() { $("#sheet").classList.add("hidden"); }

function hero(item) {
  const h = el("div", { className: "detail-hero" });
  if (item.backdrop) h.style.backgroundImage = `url("${item.backdrop}")`;
  else if (item.poster) h.style.backgroundImage = `url("${item.poster}")`;
  return h;
}
function metaLine(parts) {
  return el("div", { className: "detail-meta",
    textContent: parts.filter(Boolean).join("  •  ") });
}

function openMovie(m) {
  openSheet((body) => {
    body.append(
      hero(m),
      el("h3", { className: "detail-title", textContent: m.title }),
      metaLine([m.year, m.runtime_min ? m.runtime_min + " min" : "",
        m.genres, m.rating ? "★ " + m.rating.toFixed(1) : ""]),
      el("p", { className: "detail-overview", textContent: m.overview || "" }),
      playButton(() => play(m.stream_url, m.title)),
    );
  });
}

async function openSeries(s) {
  openSheet((body) => body.append(el("p", { className: "muted", textContent: "Caricamento…" })));
  let full;
  try { full = await api("/api/series/" + s.id); }
  catch (e) { return openSheet((b) => b.append(el("p", { textContent: "Errore: " + e.message }))); }

  openSheet((body) => {
    body.append(
      hero(full),
      el("h3", { className: "detail-title", textContent: full.title }),
      metaLine([full.year, full.genres, full.rating ? "★ " + full.rating.toFixed(1) : ""]),
      el("p", { className: "detail-overview", textContent: full.overview || "" }),
    );
    (full.seasons || []).forEach((season) => {
      body.append(el("h4", { className: "season-title",
        textContent: season.season_no === 0 ? "Speciali" : "Stagione " + season.season_no }));
      (season.episodes || []).forEach((ep) => body.append(episodeRow(full, ep)));
    });
  });
}

function episodeRow(series, ep) {
  const row = el("div", { className: "ep" });
  const still = el("img", { className: "ep-still", loading: "lazy", alt: "" });
  if (ep.still) still.src = ep.still;
  else if (series.backdrop) still.src = series.backdrop;
  still.onerror = () => { still.style.visibility = "hidden"; };
  const label = `${ep.episode_no}. ${ep.title || "Episodio " + ep.episode_no}`;
  row.append(still, el("div", { className: "ep-info" },
    el("h4", { textContent: label }),
    el("p", { textContent: ep.overview || "" })));
  row.onclick = () => play(ep.stream_url, `${series.title} — S${ep.season_no}E${ep.episode_no}`);
  return row;
}

function playButton(onClick) {
  const b = el("button", { className: "play-btn" }, "▶ Riproduci");
  b.onclick = onClick;
  return b;
}

/* ---------- player ---------- */

function play(url, title) {
  const v = $("#video");
  v.src = url;
  document.title = title || "{{SITE_NAME}}";
  $("#player").classList.remove("hidden");
  v.play().catch(() => {/* autoplay may be blocked; user taps play */});
}
function closePlayer() {
  const v = $("#video");
  v.pause(); v.removeAttribute("src"); v.load();
  $("#player").classList.add("hidden");
}

/* ---------- events ---------- */

$("#search").addEventListener("input", (e) => render(e.target.value));
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-close-sheet]")) closeSheet();
  if (e.target.closest("[data-close-player]")) closePlayer();
  if (e.target.id === "sheet") closeSheet();        // tap backdrop
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closePlayer(); closeSheet(); }
});

boot();
