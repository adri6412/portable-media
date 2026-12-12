package app.pocketcinema

import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.SecureRandom
import java.util.concurrent.Executors

/**
 * Mini server HTTP su 127.0.0.1 che espone [AppServer] alla WebView.
 *
 * Perché non `shouldInterceptRequest`: sui media la WebView non passa l'header Range, quindi
 * il video riceveva sempre 200 intero e non si poteva fare seek. Qui le richieste sono HTTP
 * vere e Range/206 funzionano. Accesso protetto da un token casuale (cookie), così le altre
 * app del telefono non possono leggere la libreria.
 */
class LocalServer(private val app: AppServer) {
    private val token: String = ByteArray(16).also { SecureRandom().nextBytes(it) }
        .joinToString("") { "%02x".format(it) }
    private val ss = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
    private val pool = Executors.newCachedThreadPool()

    /** URL iniziale da caricare nella WebView (imposta il cookie di accesso). */
    val base: String get() = "http://127.0.0.1:${ss.localPort}/?t=$token"

    init {
        Thread({
            while (!ss.isClosed) {
                try {
                    val s = ss.accept()
                    pool.execute { serve(s) }
                } catch (_: IOException) { break }
            }
        }, "pc-local-server").apply { isDaemon = true }.start()
    }

    fun close() {
        try { ss.close() } catch (_: Exception) {}
        pool.shutdownNow()
    }

    private fun readLine(i: InputStream): String? {
        val b = ByteArrayOutputStream()
        while (true) {
            val c = i.read()
            if (c < 0) return if (b.size() == 0) null else b.toString("ISO-8859-1")
            if (c == '\n'.code) return b.toString("ISO-8859-1").trimEnd('\r')
            b.write(c)
            if (b.size() > 16 * 1024) return null
        }
    }

    private fun serve(s: Socket) {
        try {
            s.soTimeout = 30_000
            val input = BufferedInputStream(s.getInputStream())
            val out = s.getOutputStream()
            val reqLine = readLine(input) ?: return
            val parts = reqLine.split(' ')
            if (parts.size < 2) return
            val method = parts[0]
            val target = parts[1]
            val headers = HashMap<String, String>()
            while (true) {
                val l = readLine(input) ?: break
                if (l.isEmpty()) break
                val i = l.indexOf(':')
                if (i > 0) headers[l.substring(0, i).trim().lowercase()] = l.substring(i + 1).trim()
            }
            s.soTimeout = 0

            val path = target.substringBefore('?')
            val query = target.substringAfter('?', "")
            val viaQuery = query.split('&').any { it == "t=$token" }
            val viaCookie = headers["cookie"]?.split(';')?.any { it.trim() == "pc=$token" } == true
            if (method != "GET" && method != "HEAD") { simple(out, 405, "Method Not Allowed"); return }
            if (!viaQuery && !viaCookie) { simple(out, 403, "Forbidden"); return }

            val resp = app.handlePath(path, headers["range"])
            val data = resp.data
            try {
                val sb = StringBuilder()
                sb.append("HTTP/1.1 ").append(resp.statusCode).append(' ')
                    .append(resp.reasonPhrase.ifEmpty { "OK" }).append("\r\n")
                val ct = resp.mimeType + (resp.encoding?.let { "; charset=$it" } ?: "")
                sb.append("Content-Type: ").append(ct).append("\r\n")
                resp.responseHeaders?.forEach { (k, v) -> sb.append(k).append(": ").append(v).append("\r\n") }
                if (viaQuery) sb.append("Set-Cookie: pc=$token; Path=/; HttpOnly\r\n")
                sb.append("Connection: close\r\n\r\n")
                out.write(sb.toString().toByteArray(Charsets.ISO_8859_1))
                if (method == "GET" && data != null) copy(data, out)
                out.flush()
            } finally {
                try { data?.close() } catch (_: Exception) {}
            }
        } catch (_: IOException) {
            // client chiuso (seek, chiusura player): normale
        } catch (_: Exception) {
        } finally {
            try { s.close() } catch (_: Exception) {}
        }
    }

    private fun copy(i: InputStream, o: OutputStream) {
        val buf = ByteArray(128 * 1024)
        while (true) {
            val n = i.read(buf)
            if (n < 0) break
            o.write(buf, 0, n)
        }
    }

    private fun simple(o: OutputStream, code: Int, msg: String) {
        o.write("HTTP/1.1 $code $msg\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray())
        o.flush()
    }
}
