package app.pocketcinema

import android.content.Context
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.FileInputStream
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.channels.FileChannel

/**
 * Sostituisce `mediad`: la WebView carica https://pocketcinema.local/ e ogni richiesta
 * viene intercettata e servita da qui (stessi endpoint di mediad: /api/*, /stream/*, /m/*,
 * /static/*), leggendo i file direttamente dalla chiavetta. Nessuna rete, nessun socket.
 */
class AppServer(private val ctx: Context) {
    val drive = Drive(ctx)

    /** true se l'ultimo /api/status non ha trovato una chiavetta valida → ricarica al ritorno in app. */
    @Volatile var noMedia = true
        private set

    fun handle(req: WebResourceRequest): WebResourceResponse? {
        val u = req.url
        if (u.host != HOST) return null
        return try {
            route(req, u)
        } catch (e: Exception) {
            json(500, mapOf("error" to (e.message ?: "errore")))
        }
    }

    private fun route(req: WebResourceRequest, u: Uri): WebResourceResponse {
        val path = u.path ?: "/"
        when {
            path.startsWith("/api/") -> return api(path)
            path.startsWith("/stream/movie/") -> {
                val rel = path.removePrefix("/stream/movie/").toLongOrNull()?.let { drive.movieFile(it) }
                return rel?.let { file(req, it) } ?: notFound()
            }
            path.startsWith("/stream/episode/") -> {
                val rel = path.removePrefix("/stream/episode/").toLongOrNull()?.let { drive.episodeFile(it) }
                return rel?.let { file(req, it) } ?: notFound()
            }
            path.startsWith("/m/") -> {
                val rel = path.removePrefix("/m/")
                if (rel.split('/').any { it == ".." }) return notFound()
                if (!(rel == "art" || rel.startsWith("art/"))) return notFound(403, "Forbidden")
                return file(req, rel, cache = true)
            }
            path.startsWith("/static/") -> return asset(path.removePrefix("/"))
            else -> return asset("app.html")
        }
    }

    // ---------- /api ----------

    private fun api(path: String): WebResourceResponse {
        if (path == "/api/status") {
            val cat = drive.catalog(check = true)
            noMedia = cat == null
            val st = JSONObject()
                .put("has_media", cat != null)
                .put("movie_count", cat?.optJSONArray("movies")?.length() ?: 0)
                .put("series_count", cat?.optJSONArray("series")?.length() ?: 0)
                .put("site_name", SITE_NAME)
                .put("wifi_name", "")
            drive.error?.let { st.put("error", it) }
            return json(200, st)
        }
        if (drive.catalog(false) == null) return json(503, mapOf("error" to "no_media"))

        val seg = path.removePrefix("/api/").split('/')
        val id = seg.getOrNull(1)?.toLongOrNull()
        return when {
            path == "/api/movies" -> json(200, drive.movies() ?: JSONArray())
            path == "/api/series" -> json(200, drive.seriesList() ?: JSONArray())
            seg[0] == "movies" && id != null -> drive.movie(id)?.let { json(200, it) } ?: json(404, mapOf("error" to "not_found"))
            seg[0] == "series" && id != null -> drive.series(id)?.let { json(200, it) } ?: json(404, mapOf("error" to "not_found"))
            else -> json(404, mapOf("error" to "not_found"))
        }
    }

    private fun json(status: Int, body: Any): WebResourceResponse {
        val text = when (body) {
            is Map<*, *> -> JSONObject(body).toString()
            else -> body.toString()
        }
        return WebResourceResponse(
            "application/json", "utf-8", status, reason(status),
            mapOf("Cache-Control" to "no-store"),
            ByteArrayInputStream(text.toByteArray(Charsets.UTF_8))
        )
    }

    // ---------- assets (UI condivisa con il sito web) ----------

    private fun asset(name: String): WebResourceResponse {
        if (name.contains("..")) return notFound()
        val bytes = try { ctx.assets.open(name).use { it.readBytes() } } catch (_: Exception) { return notFound() }
        val mime = mimeOf(name)
        val data = if (mime == "text/html" || mime == "application/javascript")
            bytes.toString(Charsets.UTF_8).replace("{{SITE_NAME}}", SITE_NAME).toByteArray(Charsets.UTF_8)
        else bytes
        return WebResourceResponse(mime, "utf-8", 200, "OK", mapOf("Cache-Control" to "no-store"), ByteArrayInputStream(data))
    }

    // ---------- file dalla chiavetta, con HTTP Range ----------

    private fun file(req: WebResourceRequest, rel: String, cache: Boolean = false): WebResourceResponse {
        val pfd = drive.openFd(rel) ?: return notFound()
        var size = pfd.statSize
        if (size < 0) size = try { FileInputStream(pfd.fileDescriptor).channel.size() } catch (_: Exception) { -1 }
        if (size < 0) { pfd.close(); return notFound() }

        var start = 0L
        var end = size - 1
        var partial = false
        val range = req.requestHeaders.entries.firstOrNull { it.key.equals("Range", true) }?.value
        if (range != null && range.startsWith("bytes=")) {
            val spec = range.removePrefix("bytes=").substringBefore(',').trim()
            val a = spec.substringBefore('-').trim()
            val b = spec.substringAfter('-', "").trim()
            if (a.isEmpty()) {                       // bytes=-N  → ultimi N byte
                b.toLongOrNull()?.let { n -> start = maxOf(0L, size - n); partial = true }
            } else {
                a.toLongOrNull()?.let { s ->
                    start = s
                    end = b.toLongOrNull()?.let { minOf(it, size - 1) } ?: (size - 1)
                    partial = true
                }
            }
            if (partial && (start > end || start >= size)) {
                pfd.close()
                return WebResourceResponse("text/plain", "utf-8", 416, "Range Not Satisfiable",
                    mapOf("Content-Range" to "bytes */$size"), ByteArrayInputStream(ByteArray(0)))
            }
        }

        val length = end - start + 1
        val stream = RangeStream(pfd, start, length)
        val headers = HashMap<String, String>()
        headers["Accept-Ranges"] = "bytes"
        headers["Content-Length"] = length.toString()
        headers["Cache-Control"] = if (cache) "public, max-age=86400" else "no-store"
        if (partial) headers["Content-Range"] = "bytes $start-$end/$size"
        return WebResourceResponse(
            mimeOf(rel), null,
            if (partial) 206 else 200, if (partial) "Partial Content" else "OK",
            headers, stream
        )
    }

    /** Legge `remaining` byte a partire da `start` dal file della chiavetta; chiude il pfd alla fine. */
    private class RangeStream(private val pfd: ParcelFileDescriptor, start: Long, private var remaining: Long) : InputStream() {
        private val ch: FileChannel = FileInputStream(pfd.fileDescriptor).channel.also { it.position(start) }

        override fun read(): Int {
            val one = ByteArray(1)
            return if (read(one, 0, 1) <= 0) -1 else one[0].toInt() and 0xff
        }

        override fun read(b: ByteArray, off: Int, len: Int): Int {
            if (remaining <= 0) return -1
            val n = minOf(len.toLong(), remaining).toInt()
            val r = ch.read(ByteBuffer.wrap(b, off, n))
            if (r < 0) return -1
            remaining -= r
            return r
        }

        override fun available(): Int = minOf(remaining, Int.MAX_VALUE.toLong()).toInt()

        override fun close() {
            try { ch.close() } catch (_: Exception) {}
            try { pfd.close() } catch (_: Exception) {}
        }
    }

    // ---------- util ----------

    private fun notFound(code: Int = 404, reason: String = "Not Found") =
        WebResourceResponse("text/plain", "utf-8", code, reason, emptyMap(), ByteArrayInputStream(reason.toByteArray()))

    private fun reason(code: Int) = when (code) {
        200 -> "OK"; 404 -> "Not Found"; 503 -> "Service Unavailable"; else -> "Error"
    }

    private fun mimeOf(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
        "html" -> "text/html"
        "js" -> "application/javascript"
        "css" -> "text/css"
        "json" -> "application/json"
        "jpg", "jpeg" -> "image/jpeg"
        "png" -> "image/png"
        "webp" -> "image/webp"
        "svg" -> "image/svg+xml"
        "mp4", "m4v" -> "video/mp4"
        "mkv" -> "video/x-matroska"
        "webm" -> "video/webm"
        else -> "application/octet-stream"
    }

    companion object {
        const val HOST = "pocketcinema.local"
        const val BASE = "https://$HOST/"
        const val SITE_NAME = "PocketCinema"
    }
}
