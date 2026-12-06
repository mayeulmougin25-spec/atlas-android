package com.atlas.assistant

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.text.SpannableString
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {

    companion object {
        const val EXTRA_LISTEN = "listen"
        val BG = Color.parseColor("#05080F")
        val PANEL = Color.parseColor("#0E192A")
        val CYAN = Color.parseColor("#38BDF8")
        val TEXT = Color.parseColor("#E2ECF7")
        val MUTED = Color.parseColor("#7B8BA1")
        val WARN = Color.parseColor("#FBBF24")
        val DANGER = Color.parseColor("#F87171")
        val OK = Color.parseColor("#34D399")
        val RED = Color.parseColor("#E11D2A")
    }

    private lateinit var log: LinearLayout
    private lateinit var scroll: ScrollView
    private lateinit var stateView: TextView
    private lateinit var input: EditText
    private lateinit var mic: Button
    private val refresh: () -> Unit = { runOnUiThread { render() } }

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    private fun rounded(color: Int, stroke: Int? = null, radius: Int = 16) = GradientDrawable().apply {
        setColor(color); cornerRadius = dp(radius).toFloat()
        stroke?.let { setStroke(dp(1), it) }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = BG
        window.navigationBarColor = BG
        buildUi()

        if (AtlasSession.prefs.apiKey.isBlank()) {
            startActivity(Intent(this, SettingsActivity::class.java))
        }
        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIntent(intent)
    }

    /** Ouvert par le bouton assistant ou le mot « Atlas » : on écoute tout de suite. */
    private fun handleIntent(i: Intent?) {
        val fromAssist = i?.action == Intent.ACTION_ASSIST || i?.action == Intent.ACTION_VOICE_COMMAND ||
            i?.getBooleanExtra(EXTRA_LISTEN, false) == true
        if (fromAssist) {
            if (Build.VERSION.SDK_INT >= 27) setShowWhenLocked(true)
            if (hasMic()) AtlasSession.startListening() else askMic()
        }
    }

    override fun onResume() {
        super.onResume()
        AtlasSession.listeners += refresh
        render()
        if (AtlasSession.prefs.wakeWordEnabled && hasMic()) WakeWordService.start(this)
    }

    override fun onPause() {
        super.onPause()
        AtlasSession.listeners -= refresh
    }

    private fun hasMic() = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
    private fun askMic() = requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1)

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, perms, results)
        if (code == 1 && hasMic()) AtlasSession.startListening()
    }

    // ===================================================================== //

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BG)
            fitsSystemWindows = true
        }

        // En-tête
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(18), dp(14), dp(10), dp(10))
        }
        // Emblème du logo dans un rond blanc
        val badge = FrameLayout(this).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.WHITE) }
            addView(ImageView(context).apply {
                setImageResource(R.drawable.atlas_emblem)
                scaleType = ImageView.ScaleType.FIT_CENTER
            }, FrameLayout.LayoutParams(dp(34), dp(34), Gravity.CENTER))
        }
        header.addView(badge, LinearLayout.LayoutParams(dp(42), dp(42)).apply { setMargins(0, 0, dp(12), 0) })
        val title = TextView(this).apply {
            text = SpannableString("ATLAS AI").apply {
                setSpan(ForegroundColorSpan(RED), 6, 8, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            setTextColor(CYAN); textSize = 19f
            letterSpacing = 0.3f; typeface = Typeface.DEFAULT_BOLD
        }
        stateView = TextView(this).apply {
            setTextColor(MUTED); textSize = 12f; setPadding(dp(14), 0, 0, 0)
        }
        val spacer = View(this)
        val reset = smallButton("↺") { AtlasSession.reset() }
        val settings = smallButton("⚙") { startActivity(Intent(this, SettingsActivity::class.java)) }
        header.addView(title); header.addView(stateView)
        header.addView(spacer, LinearLayout.LayoutParams(0, 1, 1f))
        header.addView(reset); header.addView(settings)
        root.addView(header)

        // Conversation
        scroll = ScrollView(this).apply { isFillViewport = true }
        log = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(12))
        }
        scroll.addView(log)
        root.addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))

        // Barre de saisie
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(10), dp(8), dp(10), dp(10))
        }
        mic = Button(this).apply {
            text = "🎙"; textSize = 20f; setTextColor(CYAN)
            background = rounded(PANEL, CYAN, 28)
            setOnClickListener {
                if (AtlasSession.state == State.LISTENING || AtlasSession.state == State.SPEAKING) AtlasSession.stopAll()
                else if (hasMic()) AtlasSession.startListening() else askMic()
            }
        }
        input = EditText(this).apply {
            hint = "Écris à Atlas…"; setHintTextColor(MUTED); setTextColor(TEXT)
            background = rounded(PANEL, Color.parseColor("#33A5DBF8"), 14)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            imeOptions = EditorInfo.IME_ACTION_SEND
            setOnEditorActionListener { _, _, _ -> submit(); true }
        }
        val send = Button(this).apply {
            text = "➤"; textSize = 18f; setTextColor(BG)
            background = rounded(CYAN, null, 28)
            setOnClickListener { submit() }
        }
        bar.addView(mic, LinearLayout.LayoutParams(dp(56), dp(56)))
        bar.addView(input, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { setMargins(dp(8), 0, dp(8), 0) })
        bar.addView(send, LinearLayout.LayoutParams(dp(56), dp(56)))
        root.addView(bar)

        setContentView(root)
    }

    private fun smallButton(label: String, onClick: () -> Unit) = Button(this).apply {
        text = label; textSize = 18f; setTextColor(TEXT)
        background = rounded(PANEL, Color.parseColor("#33A5DBF8"), 10)
        layoutParams = LinearLayout.LayoutParams(dp(46), dp(42)).apply { setMargins(dp(6), 0, 0, 0) }
        setOnClickListener { onClick() }
    }

    private fun submit() {
        val t = input.text.toString()
        input.setText("")
        AtlasSession.send(t)
    }

    private fun render() {
        val s = AtlasSession.state
        stateView.text = if (s == State.LISTENING && AtlasSession.partialText.isNotBlank())
            "« ${AtlasSession.partialText} »" else s.label
        mic.background = rounded(if (s == State.LISTENING) OK else PANEL, CYAN, 28)
        mic.text = if (s == State.LISTENING || s == State.SPEAKING) "■" else "🎙"

        log.removeAllViews()
        if (AtlasSession.entries.isEmpty()) {
            log.addView(logoCard())
            log.addView(bubble("Atlas en ligne. Appuie sur le micro ou dis « Atlas ».", false, PANEL))
        }
        for (e in AtlasSession.entries) {
            val color = when {
                e.fromUser -> Color.parseColor("#1A38BDF8")
                else -> PANEL
            }
            val b = bubble(e.text, e.fromUser, color, if (e.error) DANGER else null)
            log.addView(b)
            if (e.actions.isNotEmpty()) {
                log.addView(TextView(this).apply {
                    text = "⚙ " + e.actions.joinToString(" · ")
                    setTextColor(MUTED); textSize = 11f; setPadding(dp(14), dp(2), dp(14), dp(6))
                })
            }
            if (e.confirmId != null && !e.answered) log.addView(confirmRow(e))
        }
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
    }

    /** Le logo complet, sur une carte blanche, affiché quand la conversation est vide. */
    private fun logoCard(): View = LinearLayout(this).apply {
        gravity = Gravity.CENTER_HORIZONTAL
        setPadding(0, dp(24), 0, dp(16))
        addView(ImageView(context).apply {
            setImageResource(R.drawable.atlas_logo_full)
            adjustViewBounds = true
            background = rounded(Color.WHITE, null, 22)
            setPadding(dp(18), dp(16), dp(18), dp(16))
        }, LinearLayout.LayoutParams(dp(200), WRAP_CONTENT))
    }

    private fun bubble(text: String, mine: Boolean, color: Int, stroke: Int? = null): View {
        val tv = TextView(this).apply {
            this.text = text; setTextColor(TEXT); textSize = 15f
            setPadding(dp(14), dp(10), dp(14), dp(10))
            background = rounded(color, stroke ?: Color.parseColor(if (mine) "#5938BDF8" else "#3338BDF8"))
            maxWidth = (resources.displayMetrics.widthPixels * 0.82).toInt()
        }
        return LinearLayout(this).apply {
            gravity = if (mine) Gravity.END else Gravity.START
            setPadding(0, dp(6), 0, dp(2))
            addView(tv)
        }
    }

    private fun confirmRow(e: Entry) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        setPadding(dp(4), dp(4), 0, dp(8))
        addView(Button(context).apply {
            text = "Autoriser"; setTextColor(BG); background = rounded(OK, null, 10)
            setOnClickListener { AtlasSession.confirm(e, true) }
        }, LinearLayout.LayoutParams(WRAP_CONTENT, dp(42)).apply { setMargins(0, 0, dp(10), 0) })
        addView(Button(context).apply {
            text = "Refuser"; setTextColor(TEXT); background = rounded(Color.parseColor("#334155"), null, 10)
            setOnClickListener { AtlasSession.confirm(e, false) }
        }, LinearLayout.LayoutParams(WRAP_CONTENT, dp(42)))
    }
}
