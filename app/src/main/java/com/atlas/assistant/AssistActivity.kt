package com.atlas.assistant

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.atlas.assistant.MainActivity.Companion.BG
import com.atlas.assistant.MainActivity.Companion.CYAN
import com.atlas.assistant.MainActivity.Companion.DANGER
import com.atlas.assistant.MainActivity.Companion.MUTED
import com.atlas.assistant.MainActivity.Companion.OK
import com.atlas.assistant.MainActivity.Companion.PANEL
import com.atlas.assistant.MainActivity.Companion.TEXT

/**
 * La petite fenêtre en bas de l'écran, par-dessus l'appli en cours (comme
 * l'Assistant Google), quand on appelle Atlas à la voix ou avec le bouton.
 */
class AssistActivity : Activity() {

    companion object {
        /** L'écran à ouvrir quand on appelle Atlas (petite fenêtre ou appli complète). */
        fun intent(ctx: Context): Intent {
            val compact = AtlasSession.prefs.compactAssist &&
                ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
            return Intent(ctx, if (compact) AssistActivity::class.java else MainActivity::class.java)
                .putExtra(MainActivity.EXTRA_LISTEN, true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        }
    }

    private lateinit var stateView: TextView
    private lateinit var heard: TextView
    private lateinit var answer: TextView
    private lateinit var extras: LinearLayout
    private lateinit var mic: android.widget.ImageButton
    private val main = Handler(Looper.getMainLooper())
    private var startCount = 0          // messages déjà là quand la fenêtre s'est ouverte
    private var touched = false         // l'utilisateur lit : on ne ferme pas tout seul
    private val autoClose = Runnable { if (!touched && AtlasSession.state == State.IDLE) finish() }
    private val refresh: () -> Unit = { runOnUiThread { render() } }

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Petite fenêtre désactivée dans les réglages, ou pas de micro : on ouvre l'appli complète
        if (!AtlasSession.prefs.compactAssist ||
            checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            startActivity(Intent(this, MainActivity::class.java).putExtra(MainActivity.EXTRA_LISTEN, true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP))
            finish(); return
        }
        if (Build.VERSION.SDK_INT >= 27) setShowWhenLocked(true)
        window.statusBarColor = Color.TRANSPARENT
        window.navigationBarColor = PANEL
        buildUi()
        startCount = AtlasSession.entries.size
        listen()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        startCount = AtlasSession.entries.size
        touched = false
        listen()
    }

    private fun listen() {
        if (AtlasSession.state == State.THINKING) return
        AtlasSession.startListening()
    }

    override fun onResume() {
        super.onResume()
        AtlasSession.listeners += refresh
        render()
    }

    override fun onPause() {
        super.onPause()
        AtlasSession.listeners -= refresh
        main.removeCallbacks(autoClose)
    }

    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        finish()   // touche Accueil : on range la fenêtre
    }

    private fun close() {
        if (AtlasSession.state == State.LISTENING || AtlasSession.state == State.SPEAKING) AtlasSession.stopAll()
        finish()
    }

    // ===================================================================== //

    private fun buildUi() {
        val root = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#66000000"))
            setOnClickListener { close() }       // toucher à côté = fermer
        }
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadii = floatArrayOf(dp(24).toFloat(), dp(24).toFloat(), dp(24).toFloat(), dp(24).toFloat(), 0f, 0f, 0f, 0f)
                setStroke(dp(1), Color.parseColor("#5538BDF8"))
            }
            setPadding(dp(18), dp(16), dp(18), dp(18))
            isClickable = true                    // un clic dans le panneau ne ferme pas
            setOnClickListener { touched = true }
        }

        // En-tête : logo + état + boutons
        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        head.addView(FrameLayout(this).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.WHITE) }
            addView(ImageView(context).apply { setImageResource(R.drawable.atlas_emblem) },
                FrameLayout.LayoutParams(dp(26), dp(26), Gravity.CENTER))
        }, LinearLayout.LayoutParams(dp(34), dp(34)))
        stateView = TextView(this).apply {
            setTextColor(CYAN); textSize = 14f; typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(10), 0, 0, 0)
        }
        head.addView(stateView, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        head.addView(small("Ouvrir") {
            startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            finish()
        })
        head.addView(android.widget.ImageButton(this).apply {
            setImageResource(R.drawable.ic_close); contentDescription = "Fermer"
            imageTintList = android.content.res.ColorStateList.valueOf(TEXT)
            background = GradientDrawable().apply { setColor(BG); cornerRadius = dp(10).toFloat(); setStroke(dp(1), Color.parseColor("#3338BDF8")) }
            setPadding(dp(8), dp(8), dp(8), dp(8)); scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
            layoutParams = LinearLayout.LayoutParams(dp(36), dp(36)).apply { setMargins(dp(6), 0, 0, 0) }
            setOnClickListener { close() }
        })
        panel.addView(head)

        heard = TextView(this).apply {
            setTextColor(MUTED); textSize = 15f; setPadding(dp(2), dp(12), dp(2), dp(4))
        }
        panel.addView(heard)

        val scroll = ScrollView(this)
        val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        answer = TextView(this).apply {
            setTextColor(TEXT); textSize = 17f; setPadding(dp(2), dp(4), dp(2), dp(6))
            setTextIsSelectable(true)
        }
        extras = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        body.addView(answer); body.addView(extras)
        scroll.addView(body)
        panel.addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        // Le panneau ne dépasse pas la moitié de l'écran
        scroll.layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT)
        scroll.viewTreeObserver.addOnGlobalLayoutListener {
            val max = (resources.displayMetrics.heightPixels * 0.45).toInt()
            if (scroll.height > max) scroll.layoutParams = scroll.layoutParams.apply { height = max }
        }

        mic = android.widget.ImageButton(this).apply {
            contentDescription = "Parler"; scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
            setPadding(dp(18), dp(18), dp(18), dp(18))
            setOnClickListener {
                touched = true
                if (AtlasSession.state == State.LISTENING || AtlasSession.state == State.SPEAKING) AtlasSession.stopAll()
                else if (AtlasSession.state == State.IDLE) { startCount = AtlasSession.entries.size; AtlasSession.startListening() }
            }
        }
        panel.addView(mic, LinearLayout.LayoutParams(dp(64), dp(64)).apply {
            gravity = Gravity.CENTER_HORIZONTAL; topMargin = dp(10)
        })

        root.addView(panel, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM))
        setContentView(root)
    }

    private fun small(label: String, onClick: () -> Unit) = Button(this).apply {
        text = label; isAllCaps = false; textSize = 13f; setTextColor(TEXT)
        background = GradientDrawable().apply { setColor(BG); cornerRadius = dp(10).toFloat(); setStroke(dp(1), Color.parseColor("#3338BDF8")) }
        setPadding(dp(12), 0, dp(12), 0)
        layoutParams = LinearLayout.LayoutParams(WRAP_CONTENT, dp(36)).apply { setMargins(dp(6), 0, 0, 0) }
        minWidth = 0; minimumWidth = 0
        setOnClickListener { onClick() }
    }

    private fun render() {
        val s = AtlasSession.state
        stateView.text = s.label
        mic.setImageResource(if (s == State.LISTENING || s == State.SPEAKING) R.drawable.ic_stop else R.drawable.ic_mic)
        mic.imageTintList = android.content.res.ColorStateList.valueOf(if (s == State.LISTENING) BG else CYAN)
        mic.background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL; setColor(if (s == State.LISTENING) OK else BG); setStroke(dp(2), CYAN)
        }

        val fresh = AtlasSession.entries.drop(startCount.coerceAtMost(AtlasSession.entries.size))
        val lastUser = fresh.lastOrNull { it.fromUser }
        val lastAtlas = fresh.lastOrNull { !it.fromUser }
        heard.text = when {
            s == State.LISTENING && AtlasSession.partialText.isNotBlank() -> "« ${AtlasSession.partialText} »"
            s == State.LISTENING -> "Je t'écoute…"
            lastUser != null -> "« ${lastUser.text} »"
            else -> ""
        }
        val showAnswer = lastAtlas != null && (lastUser == null || fresh.indexOf(lastAtlas) > fresh.indexOf(lastUser))
        answer.text = if (showAnswer) lastAtlas!!.text else if (s == State.THINKING) "…" else ""
        answer.setTextColor(if (showAnswer && lastAtlas!!.error) DANGER else TEXT)
        answer.visibility = if (answer.text.isNullOrBlank()) View.GONE else View.VISIBLE

        extras.removeAllViews()
        if (showAnswer) {
            val e = lastAtlas!!
            for (img in e.images) imageView(img)?.let { extras.addView(it) }
            if (e.confirmId != null && !e.answered) extras.addView(confirmRow(e))
        }

        // Réponse finie (et rien à confirmer) : la fenêtre se range toute seule après quelques secondes
        main.removeCallbacks(autoClose)
        val waitingConfirm = showAnswer && lastAtlas!!.confirmId != null && !lastAtlas.answered
        if (s == State.IDLE && showAnswer && !waitingConfirm) {
            main.postDelayed(autoClose, if (lastAtlas!!.images.isNotEmpty() || lastAtlas.text.length > 200) 15000 else 6000)
        }
        if (s == State.IDLE && lastUser == null && fresh.isEmpty()) main.postDelayed(autoClose, 2500)
    }

    private fun confirmRow(e: Entry) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        setPadding(0, dp(6), 0, 0)
        addView(Button(context).apply {
            text = "Autoriser"; setTextColor(BG)
            background = GradientDrawable().apply { setColor(OK); cornerRadius = dp(10).toFloat() }
            setOnClickListener { touched = true; AtlasSession.confirm(e, true) }
        }, LinearLayout.LayoutParams(0, dp(44), 1f).apply { setMargins(0, 0, dp(8), 0) })
        addView(Button(context).apply {
            text = "Refuser"; setTextColor(TEXT)
            background = GradientDrawable().apply { setColor(Color.parseColor("#334155")); cornerRadius = dp(10).toFloat() }
            setOnClickListener { touched = true; AtlasSession.confirm(e, false) }
        }, LinearLayout.LayoutParams(0, dp(44), 1f))
    }

    private fun imageView(where: String): View? {
        val bmp = runCatching {
            fun open() = if (where.startsWith("content://")) contentResolver.openInputStream(Uri.parse(where))
            else java.io.FileInputStream(where)
            val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            open()?.use { BitmapFactory.decodeStream(it, null, o) }
            var sample = 1
            while (o.outWidth / (sample * 2) >= 800) sample *= 2
            open()?.use { BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = sample }) }
        }.getOrNull() ?: return null
        return ImageView(this).apply {
            setImageBitmap(bmp); adjustViewBounds = true
            layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(6) }
            setOnClickListener {
                touched = true
                if (where.startsWith("content://")) runCatching {
                    startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(where), "image/*")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
                }
            }
        }
    }
}
