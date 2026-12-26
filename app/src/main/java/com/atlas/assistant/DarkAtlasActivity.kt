package com.atlas.assistant

import android.annotation.SuppressLint
import android.app.Activity
import android.app.DownloadManager
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.webkit.ConsoleMessage
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.TextView
import android.widget.Toast
import java.net.HttpURLConnection
import java.net.URL

/**
 * Dark Atlas sur le téléphone : affiche la page d'Atlas du PC en mode Dark Atlas
 * (navigation privée, modèles locaux du PC). Rien n'est gardé sur le téléphone :
 * pas d'historique, cache et stockage effacés en quittant, et la conversation
 * est oubliée par le PC.
 * Nécessite que le téléphone joigne le PC (même Wi-Fi) et qu'il soit lié en administrateur.
 */
class DarkAtlasActivity : Activity() {

    private lateinit var web: WebView
    private var session: String? = null
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private lateinit var status: TextView
    private val ui = Handler(Looper.getMainLooper())
    private val errors = mutableListOf<String>()
    private var ready = false
    private var checks = 0

    /** Ouvert depuis « Entraîner Atlas » : panneau d'entraînement du PC (pas Dark Atlas). */
    private val train by lazy { intent.getBooleanExtra(EXTRA_TRAIN, false) }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.parseColor("#0a0306")
        val prefs = Prefs(this)
        if (prefs.pcUrl.isBlank()) return message("Atlas n'est pas relié au PC. Indique l'adresse du PC dans les Réglages.")

        web = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0a0306"))
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            settings.saveFormData = false
            webViewClient = object : WebViewClient() {
                // Les liens externes s'ouvrent dans le navigateur ; la page d'Atlas reste ici.
                override fun shouldOverrideUrlLoading(view: WebView, url: String): Boolean {
                    if (url.startsWith(prefs.pcUrl)) return false
                    runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
                    return true
                }
                override fun onReceivedError(view: WebView, code: Int, desc: String?, url: String?) {
                    message("Impossible de joindre Atlas sur le PC ($desc).\n\nAdresse utilisée : ${prefs.pcUrl}\n\nVérifie que le PC est allumé, qu'Atlas tourne et que le téléphone est sur le même Wi-Fi (ou Tailscale).")
                }
                override fun onReceivedHttpError(view: WebView, req: WebResourceRequest, resp: WebResourceResponse) {
                    errors += "HTTP ${resp.statusCode} : ${req.url.path}"
                }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onConsoleMessage(m: ConsoleMessage): Boolean {
                    if (m.messageLevel() == ConsoleMessage.MessageLevel.ERROR)
                        errors += "JS ligne ${m.lineNumber()} : ${m.message()}"
                    return true
                }
                // Bouton « joindre un fichier » de la page.
                override fun onShowFileChooser(view: WebView, cb: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                    fileCallback?.onReceiveValue(null)
                    fileCallback = cb
                    return runCatching { startActivityForResult(params.createIntent(), PICK); true }
                        .getOrElse { fileCallback = null; false }
                }
            }
            // Téléchargements (images créées…) : enregistrés dans Téléchargements du téléphone.
            setDownloadListener { url, _, disposition, mime, _ ->
                runCatching {
                    val name = URLUtil.guessFileName(url, disposition, mime)
                    val req = DownloadManager.Request(Uri.parse(url))
                        .setTitle(name)
                        .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                        .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
                    session?.let { req.addRequestHeader("X-Atlas-Session", it) }
                    (getSystemService(DOWNLOAD_SERVICE) as DownloadManager).enqueue(req)
                    Toast.makeText(this@DarkAtlasActivity, "Téléchargement : $name", Toast.LENGTH_SHORT).show()
                }
            }
        }
        status = TextView(this).apply {
            text = "Connexion à Atlas sur le PC…\n${prefs.pcUrl}"
            setTextColor(Color.parseColor("#fda4af")); textSize = 15f
            gravity = Gravity.CENTER; setPadding(48, 48, 48, 48)
            setBackgroundColor(Color.parseColor("#0a0306"))
        }
        setContentView(FrameLayout(this).apply {
            addView(web, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
            addView(status, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        })

        // La liaison peut demander un appel réseau : hors du fil principal.
        Thread {
            val token = PhoneTools(applicationContext, prefs).pcSessionOrNull()
            runOnUiThread {
                if (isFinishing) return@runOnUiThread
                if (token.isNullOrBlank()) {
                    message("Ce téléphone n'est pas lié au PC en administrateur. Dark Atlas est réservé au compte administrateur.")
                } else {
                    session = token
                    web.loadUrl(prefs.pcUrl + "/#session=" + Uri.encode(token) + if (train) "&train=1" else "&dark=1")
                    ui.postDelayed({ watch() }, 1000)
                }
            }
        }.start()
    }

    /** Vérifie que la page d'Atlas a bien démarré en Dark Atlas ; sinon, explique ce qui bloque. */
    private fun watch() {
        if (ready || isFinishing || isDestroyed) return
        web.evaluateJavascript(
            "(function(){try{if(typeof DARK==='undefined')return 'nojs';if(DARK)return 'dark';" +
            "var m=document.getElementById('dk-modal');if(m&&m.style.display==='flex')return 'dark';" +
            "var l=document.getElementById('login');if(l&&getComputedStyle(l).display!=='none')return 'login';" +
            "return 'wait'}catch(e){return 'err '+e}})()"
        ) { raw ->
            val state = raw?.trim('"') ?: "null"
            when {
                state == "dark" -> { ready = true; status.visibility = android.view.View.GONE }
                state == "login" -> {
                    ready = true
                    Prefs(this).pcSession = ""   // jeton refusé : il sera redemandé avec le code de liaison
                    message("Le PC a refusé la connexion de ce téléphone.\n\nDans les Réglages d'Atlas, entre à nouveau le code de liaison affiché par Atlas sur le PC, puis rouvre Dark Atlas.")
                }
                ++checks >= 25 -> {
                    ready = true
                    val why = when {
                        state == "nojs" -> "La page d'Atlas n'a pas pu démarrer sur ce téléphone (mets à jour « Android System WebView » et Chrome dans le Play Store)."
                        state == "wait" -> "La page s'est ouverte mais Dark Atlas ne s'est pas lancé. Vérifie qu'Atlas sur le PC est à jour (v1.0.62 ou plus) : redémarre Atlas sur le PC."
                        state == "null" -> "La page d'Atlas ne se charge pas depuis le téléphone."
                        else -> "État : $state"
                    }
                    message(why + "\n\nAdresse : ${Prefs(this).pcUrl}" +
                        if (errors.isEmpty()) "" else "\n\nDétails :\n" + errors.takeLast(4).joinToString("\n"))
                }
                else -> ui.postDelayed({ watch() }, 750)
            }
        }
    }

    private fun message(text: String) {
        if (::web.isInitialized) web.stopLoading()
        setContentView(TextView(this).apply {
            this.text = text; setTextColor(Color.parseColor("#fda4af")); textSize = 16f
            gravity = Gravity.CENTER; setPadding(48, 48, 48, 48)
            setBackgroundColor(Color.parseColor("#0a0306"))
            layoutParams = android.view.ViewGroup.LayoutParams(MATCH_PARENT, MATCH_PARENT)
        })
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == PICK) {
            fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
            fileCallback = null
        } else super.onActivityResult(requestCode, resultCode, data)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (::web.isInitialized && web.canGoBack()) web.goBack() else super.onBackPressed()
    }

    override fun onDestroy() {
        ui.removeCallbacksAndMessages(null)
        // Navigation privée : le PC oublie la conversation, le téléphone efface tout.
        val url = Prefs(this).pcUrl
        session?.takeIf { !train }?.let { token ->
            Thread {
                runCatching {
                    val c = URL("$url/api/dark/forget").openConnection() as HttpURLConnection
                    c.requestMethod = "POST"; c.connectTimeout = 4000; c.readTimeout = 8000
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json")
                    c.setRequestProperty("X-Atlas-Session", token)
                    c.outputStream.use { it.write("{}".toByteArray()) }
                    c.responseCode; c.disconnect()
                }
            }.start()
        }
        if (::web.isInitialized) {
            web.clearHistory(); web.clearCache(true); web.clearFormData()
            web.destroy()
        }
        WebStorage.getInstance().deleteAllData()
        CookieManager.getInstance().removeAllCookies(null)
        super.onDestroy()
    }

    companion object {
        private const val PICK = 41
        const val EXTRA_TRAIN = "train"
    }
}
