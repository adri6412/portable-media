package app.pocketcinema

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout

class MainActivity : Activity() {
    private lateinit var root: FrameLayout
    private lateinit var web: WebView
    private lateinit var server: AppServer

    private var customView: View? = null
    private var customCallback: WebChromeClient.CustomViewCallback? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        server = AppServer(this)

        root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#0B0E17")) }
        web = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0B0E17"))
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                mediaPlaybackRequiresUserGesture = false
                allowFileAccess = false
                allowContentAccess = false
                cacheMode = WebSettings.LOAD_NO_CACHE
            }
            addJavascriptInterface(Bridge(), "PCNative")
            webViewClient = object : WebViewClient() {
                override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                    server.handle(request)

                // La app è offline: nessuna navigazione fuori dal nostro host finto.
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                    request.url.host != AppServer.HOST
            }
            webChromeClient = object : WebChromeClient() {
                override fun onShowCustomView(view: View, callback: WebChromeClient.CustomViewCallback) {
                    if (customView != null) { callback.onCustomViewHidden(); return }
                    customView = view
                    customCallback = callback
                    web.visibility = View.GONE
                    root.addView(view, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                    setImmersiveMode(true)
                }

                override fun onHideCustomView() {
                    val v = customView ?: return
                    root.removeView(v)
                    customView = null
                    web.visibility = View.VISIBLE
                    customCallback?.onCustomViewHidden()
                    customCallback = null
                    setImmersiveMode(false)
                }
            }
        }
        root.addView(web, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        setContentView(root)

        web.loadUrl(AppServer.BASE)
    }

    /** Esposto alla UI web come `window.PCNative` (solo pagine del nostro host). */
    private inner class Bridge {
        @JavascriptInterface
        fun pickDrive() = runOnUiThread { openPicker() }

        @JavascriptInterface
        fun rebuild() = runOnUiThread { startRebuild() }
    }

    private fun startRebuild() {
        if (server.drive.treeUri() == null) {
            AlertDialog.Builder(this).setMessage("Seleziona prima la chiavetta.").setPositiveButton("OK", null).show()
            return
        }
        val dlg = AlertDialog.Builder(this).setTitle("Ricostruisco il catalogo")
            .setMessage("Leggo i file sulla chiavetta…").setCancelable(false).show()
        Thread {
            val msg = try {
                server.drive.rebuild { p -> runOnUiThread { dlg.setMessage(p) } }
            } catch (e: Exception) {
                e.message ?: "Errore sconosciuto"
            }
            runOnUiThread {
                dlg.dismiss()
                AlertDialog.Builder(this).setMessage(msg).setPositiveButton("OK", null).show()
                web.loadUrl(AppServer.BASE)
            }
        }.start()
    }

    private fun openPicker() {
        val i = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).addFlags(
            Intent.FLAG_GRANT_WRITE_URI_PERMISSION or
                Intent.FLAG_GRANT_READ_URI_PERMISSION or
                Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION or
                Intent.FLAG_GRANT_PREFIX_URI_PERMISSION
        )
        @Suppress("DEPRECATION")
        startActivityForResult(i, REQ_TREE)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_TREE || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        try {
            contentResolver.takePersistableUriPermission(
                uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        } catch (_: Exception) {
            try { contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            catch (_: Exception) { /* permesso solo per questa sessione */ }
        }
        server.drive.setTree(uri)
        web.loadUrl(AppServer.BASE)
    }

    override fun onResume() {
        super.onResume()
        web.onResume()
        // Chiavetta inserita mentre l'app era in background → ricarica.
        if (server.noMedia) web.loadUrl(AppServer.BASE)
    }

    override fun onPause() {
        web.onPause()
        super.onPause()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (customView != null) { web.webChromeClient?.onHideCustomView(); return }
        web.evaluateJavascript(
            "(function(){var p=document.getElementById('player');" +
                "if(p&&!p.classList.contains('hidden')){closePlayer();return 1}" +
                "var s=document.getElementById('sheet');" +
                "if(s&&!s.classList.contains('hidden')){closeSheet();return 1}return 0})()"
        ) { r -> if (r != "1") finish() }
    }

    override fun onDestroy() {
        root.removeAllViews()
        web.destroy()
        super.onDestroy()
    }

    @Suppress("DEPRECATION")
    private fun setImmersiveMode(on: Boolean) {
        window.decorView.systemUiVisibility = if (on)
            View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
        else View.SYSTEM_UI_FLAG_VISIBLE
    }

    companion object { private const val REQ_TREE = 42 }
}
