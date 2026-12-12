package app.pocketcinema

import android.content.Context
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileInputStream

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

    companion object { const val SCHEMA_VERSION = 1 }
}
