package app.pocketcinema

import android.content.Context
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileInputStream
import java.io.IOException

/**
 * Accesso alla chiavetta (cartella scelta dall'utente via Storage Access Framework)
 * e catalogo `catalog.json` (contratto: docs/USB-LAYOUT.md), arricchito con gli
 * stessi campi calcolati che aggiunge `mediad` (poster, backdrop, still, stream_url).
 */
class Drive(private val ctx: Context) {
    private val prefs = ctx.getSharedPreferences("drive", Context.MODE_PRIVATE)

    private var cat: JSONObject? = null
    private var stamp: String? = null
    private val movieFiles = HashMap<Long, String>()
    private val episodeFiles = HashMap<Long, String>()
    private var seriesSlim = JSONArray()

    /** Messaggio d'errore dell'ultimo caricamento (catalogo non valido), null se ok/assente. */
    @Volatile var error: String? = null
        private set

    fun treeUri(): Uri? = prefs.getString("tree", null)?.let { Uri.parse(it) }

    @Synchronized
    fun setTree(uri: Uri) {
        prefs.edit().putString("tree", uri.toString()).apply()
        cat = null; stamp = null
    }

    // ---------- file access ----------

    /** URI documento del file `rel` (percorso relativo con "/") sotto la cartella scelta. */
    private fun docUri(rel: String): Uri? {
        val tree = treeUri() ?: return null
        val parts = rel.replace('\\', '/').split('/').filter { it.isNotEmpty() }
        if (parts.any { it == ".." || it == "." }) return null
        val root = DocumentsContract.getTreeDocumentId(tree)
        val sep = if (root.endsWith(":") || root.endsWith("/")) "" else "/"
        return DocumentsContract.buildDocumentUriUsingTree(tree, root + sep + parts.joinToString("/"))
    }

    /** Fallback lento: scende la gerarchia cartella per cartella. */
    private fun walk(rel: String): Uri? {
        val tree = treeUri() ?: return null
        val parts = rel.replace('\\', '/').split('/').filter { it.isNotEmpty() }
        if (parts.any { it == ".." || it == "." }) return null
        var docId = DocumentsContract.getTreeDocumentId(tree)
        for (name in parts) {
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, docId)
            var found: String? = null
            ctx.contentResolver.query(
                children,
                arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME),
                null, null, null
            )?.use { c ->
                while (c.moveToNext()) {
                    if (c.getString(1) == name) { found = c.getString(0); break }
                }
            }
            docId = found ?: return null
        }
        return DocumentsContract.buildDocumentUriUsingTree(tree, docId)
    }

    fun openFd(rel: String): ParcelFileDescriptor? {
        val direct = docUri(rel) ?: return null
        try {
            return ctx.contentResolver.openFileDescriptor(direct, "r")
        } catch (_: Exception) { /* provider con id non prevedibili: fallback */ }
        val walked = walk(rel) ?: return null
        return try { ctx.contentResolver.openFileDescriptor(walked, "r") } catch (_: Exception) { null }
    }

    private fun lastModified(rel: String): Long {
        val uri = docUri(rel) ?: return 0
        return try {
            ctx.contentResolver.query(
                uri, arrayOf(DocumentsContract.Document.COLUMN_LAST_MODIFIED), null, null, null
            )?.use { if (it.moveToFirst()) it.getLong(0) else 0L } ?: 0L
        } catch (_: Exception) { 0L }
    }

    // ---------- catalog ----------

    /**
     * Restituisce il catalogo corrente. Con [check] ricontrolla la chiavetta
     * (hot-plug / catalogo aggiornato); altrimenti usa la copia in memoria.
     */
    @Synchronized
    fun catalog(check: Boolean): JSONObject? {
        if (!check && cat != null) return cat
        error = null
        if (treeUri() == null) { cat = null; return null }

        val pfd = openFd("catalog.json")
        if (pfd == null) { cat = null; stamp = null; return null }
        pfd.use {
            val st = "${lastModified("catalog.json")}:${it.statSize}"
            if (cat != null && st == stamp) return cat
            try {
                val text = FileInputStream(it.fileDescriptor).readBytes().toString(Charsets.UTF_8)
                val c = JSONObject(text.removePrefix("﻿"))
                if (c.optInt("schema_version", 1) > SCHEMA_VERSION) {
                    error = "Versione catalogo non supportata: ${c.optInt("schema_version")} (max $SCHEMA_VERSION)"
                    cat = null; return null
                }
                enrich(c)
                cat = c; stamp = st
            } catch (e: Exception) {
                error = "catalog.json non valido: ${e.message}"
                cat = null
            }
        }
        return cat
    }

    private fun str(o: JSONObject, k: String) = if (o.isNull(k)) "" else o.optString(k, "")
    private fun art(rel: String) = if (rel.isEmpty()) "" else "/m/$rel"

    private fun enrich(c: JSONObject) {
        movieFiles.clear(); episodeFiles.clear()
        val movies = c.optJSONArray("movies") ?: JSONArray().also { c.put("movies", it) }
        val series = c.optJSONArray("series") ?: JSONArray().also { c.put("series", it) }

        for (i in 0 until movies.length()) {
            val m = movies.getJSONObject(i)
            val id = m.optLong("id")
            m.put("poster", art(str(m, "poster_path")))
            m.put("backdrop", art(str(m, "backdrop_path")))
            m.put("stream_url", "/stream/movie/$id")
            movieFiles[id] = str(m, "file_path")
        }
        val slim = JSONArray()
        for (i in 0 until series.length()) {
            val s = series.getJSONObject(i)
            s.put("poster", art(str(s, "poster_path")))
            s.put("backdrop", art(str(s, "backdrop_path")))
            val seasons = s.optJSONArray("seasons")
            if (seasons != null) for (j in 0 until seasons.length()) {
                val sn = seasons.getJSONObject(j)
                sn.put("poster", art(str(sn, "poster_path")))
                val eps = sn.optJSONArray("episodes") ?: continue
                for (k in 0 until eps.length()) {
                    val e = eps.getJSONObject(k)
                    val id = e.optLong("id")
                    e.put("still", art(str(e, "still_path")))
                    e.put("stream_url", "/stream/episode/$id")
                    episodeFiles[id] = str(e, "file_path")
                }
            }
            // elenco serie senza il payload delle stagioni (come /api/series di mediad)
            val copy = JSONObject()
            for (key in s.keys()) if (key != "seasons") copy.put(key, s.get(key))
            slim.put(copy)
        }
        seriesSlim = slim
    }

    fun movies(): JSONArray? = catalog(false)?.getJSONArray("movies")
    fun seriesList(): JSONArray? { catalog(false) ?: return null; return seriesSlim }

    fun movie(id: Long): JSONObject? {
        val arr = movies() ?: return null
        for (i in 0 until arr.length()) if (arr.getJSONObject(i).optLong("id") == id) return arr.getJSONObject(i)
        return null
    }

    fun series(id: Long): JSONObject? {
        val arr = catalog(false)?.getJSONArray("series") ?: return null
        for (i in 0 until arr.length()) if (arr.getJSONObject(i).optLong("id") == id) return arr.getJSONObject(i)
        return null
    }

    fun movieFile(id: Long): String? { catalog(false); return movieFiles[id]?.takeIf { it.isNotEmpty() } }
    fun episodeFile(id: Long): String? { catalog(false); return episodeFiles[id]?.takeIf { it.isNotEmpty() } }

    // ---------- ricostruzione catalogo dai file presenti sulla chiavetta ----------

    private class Child(val id: String, val name: String, val dir: Boolean)

    private fun children(docId: String): List<Child> {
        val tree = treeUri() ?: return emptyList()
        val uri = DocumentsContract.buildChildDocumentsUriUsingTree(tree, docId)
        val out = ArrayList<Child>()
        ctx.contentResolver.query(
            uri,
            arrayOf(
                DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE
            ), null, null, null
        )?.use { c ->
            while (c.moveToNext()) {
                out.add(Child(c.getString(0), c.getString(1) ?: "", c.getString(2) == DocumentsContract.Document.MIME_TYPE_DIR))
            }
        }
        return out.sortedBy { it.name }
    }

    private fun subdir(docId: String, name: String): String? =
        children(docId).firstOrNull { it.dir && it.name == name }?.id

    private fun probe(docId: String): Triple<Int, Int, Int> {   // durata s, larghezza, altezza
        val tree = treeUri() ?: return Triple(0, 0, 0)
        val r = MediaMetadataRetriever()
        return try {
            ctx.contentResolver.openFileDescriptor(DocumentsContract.buildDocumentUriUsingTree(tree, docId), "r")?.use {
                r.setDataSource(it.fileDescriptor)
            }
            fun num(k: Int) = r.extractMetadata(k)?.toLongOrNull() ?: 0L
            Triple(
                (num(MediaMetadataRetriever.METADATA_KEY_DURATION) / 1000).toInt(),
                num(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH).toInt(),
                num(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT).toInt()
            )
        } catch (_: Exception) { Triple(0, 0, 0) } finally { try { r.release() } catch (_: Exception) {} }
    }

    private fun exists(rel: String): Boolean = try {
        openFd(rel)?.use { true } ?: false
    } catch (_: Exception) { false }

    private fun writeRoot(name: String, text: String) {
        val tree = treeUri() ?: throw IOException("nessuna chiavetta")
        val rootId = DocumentsContract.getTreeDocumentId(tree)
        val found = children(rootId).firstOrNull { !it.dir && it.name == name }
        val uri = if (found != null) DocumentsContract.buildDocumentUriUsingTree(tree, found.id)
        else DocumentsContract.createDocument(
            ctx.contentResolver, DocumentsContract.buildDocumentUriUsingTree(tree, rootId),
            "application/octet-stream", name
        ) ?: throw IOException("impossibile creare $name")
        (ctx.contentResolver.openOutputStream(uri, "wt") ?: throw IOException("scrittura non permessa"))
            .use { it.write(text.toByteArray(Charsets.UTF_8)) }
    }

    private fun prettyTitle(fileName: String) =
        fileName.substringBeforeLast('.').replace('-', ' ').replace('_', ' ').trim()
            .split(' ').filter { it.isNotEmpty() }
            .joinToString(" ") { w -> w.replaceFirstChar { c -> c.uppercase() } }

    /**
     * Rilegge i file mp4 in media/movies/<id> e media/series/<id> (sNNeMM.mp4) e aggiunge a
     * catalog.json i file che non vi compaiono (le voci esistenti restano intatte;
     * il vecchio file viene salvato come catalog.json.bak). Restituisce un riepilogo.
     */
    fun rebuild(progress: (String) -> Unit): String {
        val tree = treeUri() ?: throw IOException("Seleziona prima la chiavetta.")
        val rootId = DocumentsContract.getTreeDocumentId(tree)

        // Catalogo esistente GREZZO (senza campi calcolati) oppure scheletro nuovo.
        var oldText: String? = null
        val root = try {
            openFd("catalog.json")?.use {
                oldText = FileInputStream(it.fileDescriptor).readBytes().toString(Charsets.UTF_8).removePrefix("\uFEFF")
                JSONObject(oldText!!)
            }
        } catch (_: Exception) { null } ?: JSONObject()
        if (!root.has("schema_version")) root.put("schema_version", SCHEMA_VERSION)
        val movies = root.optJSONArray("movies") ?: JSONArray().also { root.put("movies", it) }
        val series = root.optJSONArray("series") ?: JSONArray().also { root.put("series", it) }

        val known = HashSet<String>()
        for (i in 0 until movies.length()) known.add(movies.getJSONObject(i).optString("file_path"))
        for (i in 0 until series.length()) {
            val seasons = series.getJSONObject(i).optJSONArray("seasons") ?: continue
            for (j in 0 until seasons.length()) {
                val eps = seasons.getJSONObject(j).optJSONArray("episodes") ?: continue
                for (k in 0 until eps.length()) known.add(eps.getJSONObject(k).optString("file_path"))
            }
        }

        val mediaId = subdir(rootId, "media") ?: throw IOException("Cartella 'media' non trovata: scegli la radice della chiavetta.")
        var addedMovies = 0; var addedEps = 0; var skipped = 0

        // ----- film -----
        subdir(mediaId, "movies")?.let { moviesId ->
            for (d in children(moviesId)) {
                val mid = d.name.toLongOrNull() ?: continue
                if (!d.dir) continue
                val f = children(d.id).firstOrNull { !it.dir && it.name.endsWith(".mp4", true) } ?: continue
                val rel = "media/movies/$mid/${f.name}"
                if (rel in known) { skipped++; continue }
                progress("Film: ${prettyTitle(f.name)}")
                val (dur, w, h) = probe(f.id)
                val poster = "art/movies/$mid/poster.jpg".takeIf { exists(it) } ?: ""
                val backdrop = "art/movies/$mid/backdrop.jpg".takeIf { exists(it) } ?: ""
                movies.put(JSONObject()
                    .put("id", mid).put("tmdb_id", if (mid < 1_000_000_000L) mid else 0L)
                    .put("title", prettyTitle(f.name)).put("year", 0).put("overview", "")
                    .put("runtime_min", dur / 60).put("genres", "").put("rating", 0.0)
                    .put("poster_path", poster).put("backdrop_path", backdrop)
                    .put("file_path", rel).put("duration_s", dur).put("width", w).put("height", h))
                addedMovies++
            }
        }

        // ----- serie -----
        val epRe = Regex("^s(\\d{1,3})e(\\d{1,3})\\.mp4$", RegexOption.IGNORE_CASE)
        subdir(mediaId, "series")?.let { seriesId ->
            for (d in children(seriesId)) {
                val sid = d.name.toLongOrNull() ?: continue
                if (!d.dir) continue
                val fresh = children(d.id).mapNotNull { f ->
                    val m = epRe.matchEntire(f.name) ?: return@mapNotNull null
                    val rel = "media/series/$sid/${f.name}"
                    if (rel in known) { skipped++; null } else Triple(m.groupValues[1].toInt(), m.groupValues[2].toInt(), f to rel)
                }
                if (fresh.isEmpty()) continue

                var s: JSONObject? = null
                for (i in 0 until series.length()) if (series.getJSONObject(i).optLong("id") == sid) s = series.getJSONObject(i)
                if (s == null) {
                    s = JSONObject()
                        .put("id", sid).put("tmdb_id", if (sid < 1_000_000_000L) sid else 0L)
                        .put("title", "Serie $sid").put("year", 0).put("overview", "").put("genres", "").put("rating", 0.0)
                        .put("poster_path", "art/series/$sid/poster.jpg".takeIf { exists(it) } ?: "")
                        .put("backdrop_path", "art/series/$sid/backdrop.jpg".takeIf { exists(it) } ?: "")
                        .put("seasons", JSONArray())
                    series.put(s)
                }
                progress("Serie: ${s.optString("title")} (+${fresh.size})")
                val seasons = s.optJSONArray("seasons") ?: JSONArray().also { s.put("seasons", it) }
                for ((sn, en, pair) in fresh) {
                    val (f, rel) = pair
                    var season: JSONObject? = null
                    for (i in 0 until seasons.length()) if (seasons.getJSONObject(i).optInt("season_no") == sn) season = seasons.getJSONObject(i)
                    if (season == null) {
                        season = JSONObject().put("season_no", sn).put("overview", "").put("poster_path", "")
                            .put("episodes", JSONArray())
                        seasons.put(season)
                    }
                    val (dur, _, _) = probe(f.id)
                    season.getJSONArray("episodes").put(JSONObject()
                        .put("id", sid * 10000 + sn * 100 + en).put("season_no", sn).put("episode_no", en)
                        .put("title", "").put("overview", "").put("runtime_min", dur / 60)
                        .put("still_path", "art/series/$sid/s%02de%02d.jpg".format(sn, en).takeIf { exists(it) } ?: "")
                        .put("file_path", rel).put("duration_s", dur))
                    addedEps++
                }
                // ordina stagioni ed episodi
                val sortedSeasons = (0 until seasons.length()).map { seasons.getJSONObject(it) }.sortedBy { it.optInt("season_no") }
                val newSeasons = JSONArray()
                for (sn in sortedSeasons) {
                    val eps = sn.getJSONArray("episodes")
                    val sortedEps = (0 until eps.length()).map { eps.getJSONObject(it) }.sortedBy { it.optInt("episode_no") }
                    sn.put("episodes", JSONArray(sortedEps))
                    newSeasons.put(sn)
                }
                s.put("seasons", newSeasons)
            }
        }

        if (addedMovies + addedEps == 0) {
            return "Nessun file nuovo: il catalogo era già completo (${skipped} file già presenti)."
        }
        val fmt = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", java.util.Locale.US)
        fmt.timeZone = java.util.TimeZone.getTimeZone("UTC")
        root.put("generated_at", fmt.format(java.util.Date()))
        root.put("generator", "pocketcinema-android 1.0.0")
        progress("Scrivo catalog.json…")
        try {
            oldText?.let { writeRoot("catalog.json.bak", it) }
            writeRoot("catalog.json", root.toString(2))
        } catch (e: Exception) {
            throw IOException("Non riesco a scrivere sulla chiavetta (${e.message}). Tocca \"Cambia chiavetta\" e " +
                "concedi anche la modifica dei file.")
        }
        synchronized(this) { cat = null; stamp = null }
        return "Aggiunti $addedMovies film e $addedEps episodi (già presenti: $skipped)."
    }

    companion object { const val SCHEMA_VERSION = 1 }
}
