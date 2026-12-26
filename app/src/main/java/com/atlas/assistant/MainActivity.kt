package com.atlas.assistant

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.widget.Toast
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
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
    private lateinit var modelChip: TextView
    private lateinit var input: EditText
    private lateinit var mic: android.widget.ImageButton
    private lateinit var pendingBar: LinearLayout
    private lateinit var pendingScroll: android.widget.HorizontalScrollView
    private lateinit var drawer: LinearLayout
    private lateinit var drawerList: LinearLayout
    private lateinit var scrim: View
    private var drawerOpen = false
    private var shownSync = -1
    /** Photos et fichiers prêts à partir avec le prochain message. */
    private val pending = mutableListOf<Picked>()
    private var cameraUri: Uri? = null
    private val refresh: () -> Unit = { runOnUiThread { render() } }
    private var renderedKey = ""
    private val thumbs = HashMap<String, Bitmap?>()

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
        // Si Android a fermé Atlas pendant la photo, on retrouve où elle devait aller
        savedInstanceState?.getString("camera")?.let { cameraUri = Uri.parse(it) }

        if (AtlasSession.prefs.apiKey.isBlank()) {
            startActivity(Intent(this, SettingsActivity::class.java))
        }
        handleIntent(intent)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        cameraUri?.let { outState.putString("camera", it.toString()) }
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
        // Ouvert depuis un widget de l'écran d'accueil
        when (i?.getStringExtra(AtlasWidgets.EXTRA_ACTION)) {
            "ecrire" -> input.postDelayed({
                input.requestFocus()
                (getSystemService(INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager)
                    .showSoftInput(input, android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT)
            }, 300)
            "conversation" -> i.getStringExtra(AtlasWidgets.EXTRA_CONVERSATION)?.let { id ->
                if (id != AtlasSession.currentId && AtlasSession.history.exists(id)) AtlasSession.open(id)
            }
        }
        i?.removeExtra(AtlasWidgets.EXTRA_ACTION)
    }

    override fun onResume() {
        super.onResume()
        AtlasSession.listeners += refresh
        render()
        if (AtlasSession.prefs.wakeWordEnabled && hasMic()) WakeWordService.start(this)
        AppUpdater.checkQuietly(this)
        AtlasSession.syncNow()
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
        // Tout l'écran : la conversation, et par-dessus le panneau des conversations (☰)
        val frame = FrameLayout(this).apply { setBackgroundColor(BG); fitsSystemWindows = true }
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        frame.addView(root, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))

        // En-tête : ☰  ATLAS AI (+ état)  ✎
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(6), dp(8), dp(6), dp(6))
        }
        header.addView(iconButton(R.drawable.ic_menu, "Conversations") { openDrawer(true) })
        val title = TextView(this).apply {
            text = SpannableString("ATLAS AI").apply {
                setSpan(ForegroundColorSpan(RED), 6, 8, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            setTextColor(CYAN); textSize = 16f; maxLines = 1
            letterSpacing = 0.18f; typeface = Typeface.DEFAULT_BOLD
        }
        stateView = TextView(this).apply {
            setTextColor(MUTED); textSize = 12f; maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }
        val titles = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(6), 0, 0, 0)
            addView(title); addView(stateView)
        }
        header.addView(titles, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        // Choix du modèle d'IA (comme sur le PC)
        modelChip = TextView(this).apply {
            setTextColor(CYAN); textSize = 12.5f; maxLines = 1
            setPadding(dp(10), dp(5), dp(10), dp(5))
            background = rounded(Color.parseColor("#1A38BDF8"), Color.parseColor("#5538BDF8"), 14)
            contentDescription = "Choisir le modèle d'IA"
            setOnClickListener { chooseModel() }
        }
        updateModelChip()
        header.addView(modelChip, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { setMargins(0, 0, dp(2), 0) })
        header.addView(iconButton(R.drawable.ic_live, "Atlas Live (caméra)") { openLive() })
        header.addView(iconButton(R.drawable.ic_edit, "Nouvelle conversation") { newConversation() })
        root.addView(header)

        // Conversation
        scroll = ScrollView(this).apply { isFillViewport = true }
        log = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(4), dp(16), dp(12))
        }
        scroll.addView(log)
        root.addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))

        // Pièces jointes en attente
        pendingBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(14), dp(4), dp(14), 0)
        }
        pendingScroll = android.widget.HorizontalScrollView(this).apply {
            addView(pendingBar); visibility = View.GONE; isHorizontalScrollBarEnabled = false
        }
        root.addView(pendingScroll, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))

        // Boîte de saisie arrondie : le texte en haut, les boutons en dessous
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PANEL, Color.parseColor("#3838BDF8"), 26)
            setPadding(dp(6), dp(4), dp(6), dp(6))
        }
        input = EditText(this).apply {
            hint = "Écris à Atlas…"; setHintTextColor(MUTED); setTextColor(TEXT); textSize = 16f
            background = null
            setPadding(dp(12), dp(10), dp(12), dp(4))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            maxLines = 6
        }
        box.addView(input, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        val tools = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        tools.addView(iconButton(R.drawable.ic_plus, "Joindre une photo ou un fichier") { chooseAttachment() })
        tools.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        mic = iconButton(R.drawable.ic_mic, "Parler") {}.apply {
            setOnClickListener {
                if (AtlasSession.state == State.LISTENING || AtlasSession.state == State.SPEAKING) AtlasSession.stopAll()
                else if (hasMic()) AtlasSession.startListening() else askMic()
            }
        }
        tools.addView(mic, LinearLayout.LayoutParams(dp(42), dp(42)).apply { setMargins(0, 0, dp(6), 0) })
        val send = android.widget.ImageButton(this).apply {
            setImageResource(R.drawable.ic_send); imageTintList = android.content.res.ColorStateList.valueOf(BG)
            contentDescription = "Envoyer"
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(CYAN) }
            setPadding(dp(9), dp(9), dp(9), dp(9)); scaleType = ImageView.ScaleType.FIT_CENTER
            setOnClickListener { submit() }
        }
        tools.addView(send, LinearLayout.LayoutParams(dp(40), dp(40)))
        box.addView(tools, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        root.addView(box, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { setMargins(dp(10), dp(4), dp(10), dp(10)) })

        // Panneau des conversations (s'ouvre avec ☰, comme Claude / ChatGPT)
        scrim = View(this).apply {
            setBackgroundColor(Color.parseColor("#99000000")); visibility = View.GONE
            setOnClickListener { openDrawer(false) }
        }
        frame.addView(scrim, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        drawer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BG)
            visibility = View.GONE
            isClickable = true
        }
        val width = minOf(dp(310), (resources.displayMetrics.widthPixels * 0.84).toInt())
        frame.addView(drawer, FrameLayout.LayoutParams(width, MATCH_PARENT, Gravity.START))
        buildDrawer()

        setContentView(frame)
    }

    /** Bouton rond avec une icône au trait (res/drawable/ic_*.xml). */
    private fun iconButton(icon: Int, description: String, onClick: () -> Unit) = android.widget.ImageButton(this).apply {
        setImageResource(icon); contentDescription = description
        imageTintList = android.content.res.ColorStateList.valueOf(TEXT)
        background = null; scaleType = ImageView.ScaleType.FIT_CENTER
        setPadding(dp(11), dp(11), dp(11), dp(11))
        layoutParams = LinearLayout.LayoutParams(dp(46), dp(46))
        setOnClickListener { onClick() }
    }

    private fun emblem(size: Int) = FrameLayout(this).apply {
        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.WHITE) }
        addView(ImageView(context).apply {
            setImageResource(R.drawable.atlas_emblem)
            scaleType = ImageView.ScaleType.FIT_CENTER
        }, FrameLayout.LayoutParams((size * 0.82).toInt(), (size * 0.82).toInt(), Gravity.CENTER))
    }

    private fun openLive() {
        AtlasSession.stopAll()
        startActivity(Intent(this, LiveActivity::class.java))
    }

    private fun newConversation() {
        if (AtlasSession.state == State.THINKING) {
            Toast.makeText(this, "Attends qu'Atlas ait fini de répondre.", Toast.LENGTH_SHORT).show(); return
        }
        AtlasSession.reset(); openDrawer(false)
    }

    // ===================================================================== //
    //  Panneau des conversations
    // ===================================================================== //
    private fun buildDrawer() {
        drawer.removeAllViews()
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(16), dp(8), dp(8))
        }
        top.addView(emblem(dp(36)), LinearLayout.LayoutParams(dp(36), dp(36)).apply { setMargins(0, 0, dp(12), 0) })
        top.addView(TextView(this).apply {
            text = SpannableString("ATLAS AI").apply { setSpan(ForegroundColorSpan(RED), 6, 8, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE) }
            setTextColor(CYAN); textSize = 16f; letterSpacing = 0.2f; typeface = Typeface.DEFAULT_BOLD
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        drawer.addView(top)

        drawer.addView(drawerItem(R.drawable.ic_plus, "Nouvelle conversation", highlight = true) { newConversation() })
        drawer.addView(drawerItem(R.drawable.ic_folder, "Projets") {
            openDrawer(false); startActivity(Intent(this, ProjectsActivity::class.java).putExtra("kind", "chat"))
        })
        drawer.addView(drawerItem(R.drawable.ic_code, "Atlas Code") {
            openDrawer(false); startActivity(Intent(this, ProjectsActivity::class.java).putExtra("kind", "code"))
        })
        drawer.addView(drawerItem(R.drawable.ic_moon, "Dark Atlas") {
            openDrawer(false); startActivity(Intent(this, DarkAtlasActivity::class.java))
        })
        drawer.addView(drawerItem(R.drawable.ic_spark, "Entraîner Atlas") {
            openDrawer(false)
            startActivity(Intent(this, DarkAtlasActivity::class.java).putExtra(DarkAtlasActivity.EXTRA_TRAIN, true))
        })
        drawer.addView(TextView(this).apply {
            text = "Récents"; setTextColor(MUTED); textSize = 12f; setPadding(dp(20), dp(10), 0, dp(2))
        })

        drawerList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(8), 0, dp(8), dp(8)) }
        drawer.addView(ScrollView(this).apply { addView(drawerList) }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))

        drawer.addView(View(this).apply { setBackgroundColor(Color.parseColor("#3838BDF8")) }, LinearLayout.LayoutParams(MATCH_PARENT, dp(1)))
        drawer.addView(drawerItem(R.drawable.ic_monitor, "Atlas sur le PC") { openDrawer(false); showPcPower() })
        val eco = when (AtlasSession.prefs.batteryMode) {
            "on" -> "Activée"
            "auto" -> "Auto"
            else -> "Désactivée"
        }
        drawer.addView(drawerItem(R.drawable.ic_battery, "Économie de batterie · $eco") {
            openDrawer(false); chooseBatteryMode()
        })
        drawer.addView(drawerItem(R.drawable.ic_chart, "Dépenses API · ${Spend.usd(AtlasSession.spend.get().usd)}") {
            openDrawer(false); showSpend()
        })
        val name = AtlasSession.prefs.userName.ifBlank { "Mon profil" }
        drawer.addView(drawerItem(R.drawable.ic_settings, "$name · Réglages") {
            openDrawer(false); startActivity(Intent(this, SettingsActivity::class.java))
        })
    }

    private fun drawerItem(icon: Int, label: String, highlight: Boolean = false, onClick: () -> Unit) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
        setPadding(dp(16), dp(12), dp(16), dp(12))
        addView(ImageView(context).apply {
            setImageResource(icon)
            imageTintList = android.content.res.ColorStateList.valueOf(if (highlight) CYAN else TEXT)
            setPadding(dp(4), dp(4), dp(4), dp(4))
            if (highlight) background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.parseColor("#2938BDF8")) }
        }, LinearLayout.LayoutParams(dp(28), dp(28)).apply { setMargins(0, 0, dp(14), 0) })
        addView(TextView(context).apply { text = label; setTextColor(TEXT); textSize = 15f; maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END })
        setOnClickListener { onClick() }
    }

    private fun dayGroup(t: Long): String {
        val day = 86_400_000L
        val cal = java.util.Calendar.getInstance().apply {
            set(java.util.Calendar.HOUR_OF_DAY, 0); set(java.util.Calendar.MINUTE, 0)
            set(java.util.Calendar.SECOND, 0); set(java.util.Calendar.MILLISECOND, 0)
        }
        val today = cal.timeInMillis
        return when {
            t >= today -> "Aujourd'hui"
            t >= today - day -> "Hier"
            t >= today - 6 * day -> "Cette semaine"
            t >= today - 30 * day -> "Ce mois-ci"
            else -> "Plus ancien"
        }
    }

    /** Dépenses de l'API Claude : le téléphone seul, puis le total commun avec le PC s'il répond. */
    private fun showSpend() {
        val tel = AtlasSession.spend.get()
        val prev = AtlasSession.spend.previous()
        fun lines(by: Map<String, Double>) = by.entries.sortedByDescending { it.value }
            .joinToString("\n") { "  • ${it.key} : ${Spend.usd(it.value)}" }.ifEmpty { "  Aucune réponse de Claude." }
        val base = "Sur ce téléphone ce mois-ci : ${Spend.usd(tel.usd)} (${tel.messages} messages)\n" +
            lines(tel.byModel) + "\n\nMois précédent : ${Spend.usd(prev.usd)}"
        val note = "\n\nEstimation d'après les jetons de chaque réponse et le prix public des modèles. " +
            "Le montant exact est sur console.anthropic.com. Qwen et Mistral (PC) sont gratuits."
        val dialog = AlertDialog.Builder(this)
            .setTitle("Dépenses API Claude")
            .setMessage(base + "\n\nTotal avec le PC : chargement…" + note)
            .setPositiveButton("Fermer", null)
            .show()
        Thread {
            val total = runCatching {
                val p = AtlasSession.prefs
                val session = AtlasSession.phoneTools.pcSessionOrNull() ?: return@runCatching null
                AtlasSession.syncNow()
                val c = java.net.URL(p.pcUrl + "/api/depenses").openConnection() as java.net.HttpURLConnection
                c.connectTimeout = 2500; c.readTimeout = 8000
                c.setRequestProperty("X-Atlas-Session", session)
                if (c.responseCode != 200) return@runCatching null
                val m = org.json.JSONObject(c.inputStream.bufferedReader().readText()).getJSONObject("ce_mois")
                val pc = m.getJSONObject("pc")
                "Sur le PC : ${Spend.usd(pc.optDouble("usd"))} (${pc.optInt("messages")} messages)\n" +
                    "Total PC + téléphone : ${Spend.usd(pc.optDouble("usd") + tel.usd)}"
            }.getOrNull()
            runOnUiThread {
                if (dialog.isShowing) dialog.setMessage(base + "\n\n" +
                    (total ?: "Total avec le PC : PC injoignable pour le moment.") + note)
            }
        }.start()
    }

    private fun chooseBatteryMode() {
        val ids = listOf("off", "auto", "on")
        val names = listOf("Désactivée", "Automatique", "Toujours activée")
        val about = listOf(
            "Atlas fonctionne normalement.",
            "S'active quand l'économiseur d'Android est allumé ou sous ${Battery.LOW} % de batterie (hors charge).",
            "Atlas économise la batterie en permanence.",
        )
        val labels = ids.indices.map { i ->
            SpannableString(names[i] + "\n" + about[i]).apply {
                val start = names[i].length + 1
                setSpan(ForegroundColorSpan(MUTED), start, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                setSpan(android.text.style.RelativeSizeSpan(0.82f), start, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
        }.toTypedArray<CharSequence>()
        AlertDialog.Builder(this)
            .setTitle("Économie de batterie")
            .setMessage(null)
            .setSingleChoiceItems(labels, ids.indexOf(AtlasSession.prefs.batteryMode).coerceAtLeast(0)) { d, which ->
                AtlasSession.prefs.batteryMode = ids[which]
                d.dismiss()
                applyBatteryMode()
            }
            .setNegativeButton("Fermer", null)
            .show()
    }

    /** Coupe ou relance l'écoute du mot « Atlas » selon le mode d'économie. */
    private fun applyBatteryMode() {
        val saving = Battery.saving(this)
        if (saving) WakeWordService.stop(this)
        else if (AtlasSession.prefs.wakeWordEnabled && hasMic()) WakeWordService.start(this)
        Toast.makeText(this, if (saving)
            "Économie de batterie active : pas d'écoute permanente du mot « Atlas », pas d'animation. Le micro reste disponible avec le bouton."
            else "Économie de batterie inactive : Atlas fonctionne normalement.", Toast.LENGTH_LONG).show()
        render()
    }

    private fun updateModelChip() {
        val short = when (AtlasSession.prefs.aiModel) {
            "opus" -> "Opus"; "haiku" -> "Haiku"; "local" -> "Qwen"; "mistral" -> "Mistral"; "fable" -> "Fable"; else -> "Auto"
        }
        modelChip.text = "$short ▾"
    }

    private fun chooseModel() {
        val ids = AtlasSession.MODELS.keys.toList()
        val about = mapOf(
            "auto" to "Gratuit sur le PC quand il est connecté, sinon Claude Haiku (le Claude de base).",
            "opus" to "Plus intelligent, mais environ 40× plus cher que Haiku.",
            "haiku" to "Le Claude de base : rapide et très peu cher. Toujours Claude, sans passer par le PC.",
            "local" to "Gratuit, sur le PC (il doit être allumé).",
            "mistral" to "Gratuit, sur le PC (il doit être allumé).",
            "fable" to "Le plus puissant, mais 2× plus cher qu'Opus. Jamais choisi automatiquement.",
        )
        val labels = ids.map { id ->
            SpannableString(AtlasSession.MODELS[id] + "\n" + about[id]).apply {
                val start = AtlasSession.MODELS[id]!!.length + 1
                setSpan(ForegroundColorSpan(MUTED), start, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                setSpan(android.text.style.RelativeSizeSpan(0.82f), start, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
        }.toTypedArray<CharSequence>()
        AlertDialog.Builder(this)
            .setTitle("Modèle d'IA")
            .setSingleChoiceItems(labels, ids.indexOf(AtlasSession.prefs.aiModel).coerceAtLeast(0)) { d, which ->
                AtlasSession.prefs.aiModel = ids[which]
                updateModelChip()
                d.dismiss()
                if (ids[which] == "fable")
                    Toast.makeText(this, "Fable est cher : reviens sur Auto ou Haiku quand tu n'en as plus besoin.", Toast.LENGTH_LONG).show()
                else if (ids[which] == "local" || ids[which] == "mistral")
                    Toast.makeText(this, "Les SMS, appels, alarmes et pièces jointes restent gérés par Claude.", Toast.LENGTH_LONG).show()
            }
            .setNegativeButton("Fermer", null)
            .show()
    }

    private fun renameDialog(c: Conversation) {
        val field = EditText(this).apply {
            setText(c.title); setSelectAllOnFocus(true); setSingleLine()
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            filters = arrayOf(android.text.InputFilter.LengthFilter(80))
        }
        val box = FrameLayout(this).apply { setPadding(dp(20), dp(8), dp(20), 0); addView(field) }
        AlertDialog.Builder(this)
            .setTitle("Renommer la conversation")
            .setView(box)
            .setPositiveButton("Renommer") { _, _ ->
                val t = field.text.toString().trim()
                if (t.isNotEmpty()) { AtlasSession.renameConversation(c.id, t); fillDrawerList() }
            }
            .setNegativeButton("Annuler", null)
            .show()
            .window?.setSoftInputMode(android.view.WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE)
        field.requestFocus()
    }

    private fun fillDrawerList() {
        drawerList.removeAllViews()
        val list = AtlasSession.history.list()
        if (list.isEmpty()) drawerList.addView(TextView(this).apply {
            text = "Tes conversations apparaîtront ici."; setTextColor(MUTED); textSize = 13f
            setPadding(dp(10), dp(16), dp(10), dp(8))
        })
        var group = ""
        for (c in list) {
            val g = dayGroup(c.updated)
            if (g != group) {
                group = g
                drawerList.addView(TextView(this).apply {
                    text = g; setTextColor(MUTED); textSize = 12f
                    setPadding(dp(10), dp(16), dp(10), dp(4))
                })
            }
            val active = c.id == AtlasSession.currentId
            drawerList.addView(TextView(this).apply {
                text = c.title.ifBlank { "Conversation" }; setTextColor(TEXT); textSize = 15f
                maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
                setPadding(dp(10), dp(10), dp(10), dp(10))
                if (active) background = rounded(Color.parseColor("#2938BDF8"), null, 10)
                setOnClickListener {
                    if (AtlasSession.state == State.THINKING) {
                        Toast.makeText(this@MainActivity, "Attends qu'Atlas ait fini de répondre.", Toast.LENGTH_SHORT).show()
                    } else { AtlasSession.open(c.id); openDrawer(false) }
                }
                setOnLongClickListener {
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle(c.title.take(40).ifBlank { "Conversation" })
                        .setItems(arrayOf("Renommer", "Supprimer")) { _, which ->
                            if (which == 0) renameDialog(c) else
                                AlertDialog.Builder(this@MainActivity)
                                    .setMessage("Supprimer « ${c.title.take(40)} » ?")
                                    .setPositiveButton("Supprimer") { _, _ -> AtlasSession.deleteConversation(c.id); fillDrawerList() }
                                    .setNegativeButton("Annuler", null).show()
                        }
                        .show()
                    true
                }
            }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
    }

    private fun openDrawer(open: Boolean) {
        if (open == drawerOpen) return
        drawerOpen = open
        if (open) {
            AtlasSession.syncNow()
            shownSync = AtlasSession.syncVersion
            buildDrawer(); fillDrawerList()
            (getSystemService(INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager)
                .hideSoftInputFromWindow(input.windowToken, 0)
            drawer.visibility = View.VISIBLE; scrim.visibility = View.VISIBLE
            drawer.translationX = -drawer.width.toFloat().coerceAtLeast(dp(300).toFloat())
            drawer.animate().translationX(0f).setDuration(200).start()
            scrim.alpha = 0f; scrim.animate().alpha(1f).setDuration(200).start()
        } else {
            drawer.animate().translationX(-drawer.width.toFloat()).setDuration(180)
                .withEndAction { drawer.visibility = View.GONE }.start()
            scrim.animate().alpha(0f).setDuration(180).withEndAction { scrim.visibility = View.GONE }.start()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (drawerOpen) openDrawer(false) else super.onBackPressed()
    }

    private fun submit() {
        val t = input.text.toString()
        if (t.isBlank() && pending.isEmpty()) return
        if (AtlasSession.send(t, files = pending.toList())) {
            input.setText("")
            pending.clear(); showPending()
        } else {
            Toast.makeText(this, "Attends qu'Atlas ait fini de répondre.", Toast.LENGTH_SHORT).show()
        }
    }

    // ===================================================================== //
    //  Photos et fichiers
    // ===================================================================== //
    private val REQ_CAMERA = 10
    private val REQ_PHOTOS = 11
    private val REQ_FILES = 12

    private fun chooseAttachment() {
        AlertDialog.Builder(this)
            .setTitle("Envoyer à Atlas")
            .setItems(arrayOf("Prendre une photo", "Photos de la galerie", "Fichier (PDF, Word, texte…)")) { _, which ->
                when (which) {
                    0 -> takePhoto()
                    1 -> pick(if (Build.VERSION.SDK_INT >= 33)
                        Intent(android.provider.MediaStore.ACTION_PICK_IMAGES)
                            .putExtra(android.provider.MediaStore.EXTRA_PICK_IMAGES_MAX, 10)
                    else Intent(Intent.ACTION_GET_CONTENT).setType("image/*")
                        .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true), REQ_PHOTOS)
                    else -> pick(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true), REQ_FILES)
                }
            }
            .show()
    }

    private fun pick(i: Intent, code: Int) {
        try { startActivityForResult(i, code) } catch (_: Exception) {
            Toast.makeText(this, "Aucune appli pour choisir un fichier.", Toast.LENGTH_SHORT).show()
        }
    }

    /** La photo est prise par l'appli Appareil photo et rangée dans la Galerie (album Atlas). */
    private fun takePhoto() {
        val i = Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE)
        if (Build.VERSION.SDK_INT >= 29) {
            val values = android.content.ContentValues().apply {
                put(android.provider.MediaStore.Images.Media.DISPLAY_NAME, "atlas_${System.currentTimeMillis()}.jpg")
                put(android.provider.MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
                put(android.provider.MediaStore.Images.Media.RELATIVE_PATH, "Pictures/Atlas")
            }
            cameraUri = runCatching {
                contentResolver.insert(android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
            }.getOrNull()
            cameraUri?.let {
                i.putExtra(android.provider.MediaStore.EXTRA_OUTPUT, it)
                i.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
        }
        try { startActivityForResult(i, REQ_CAMERA) } catch (_: Exception) {
            cameraUri?.let { u -> runCatching { contentResolver.delete(u, null, null) } }
            cameraUri = null
            Toast.makeText(this, "Appareil photo introuvable.", Toast.LENGTH_SHORT).show()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode !in listOf(REQ_CAMERA, REQ_PHOTOS, REQ_FILES)) return
        val uris = mutableListOf<Uri>()
        if (requestCode == REQ_CAMERA) {
            val u = cameraUri
            cameraUri = null
            if (resultCode != RESULT_OK) {
                u?.let { runCatching { contentResolver.delete(it, null, null) } }
                return
            }
            if (u != null) uris += u
            else (data?.extras?.get("data") as? Bitmap)?.let { thumb ->   // ancien Android : petite image
                val f = java.io.File(filesDir, "envois/photo_${System.currentTimeMillis()}.jpg")
                f.parentFile?.mkdirs()
                f.outputStream().use { thumb.compress(Bitmap.CompressFormat.JPEG, 90, it) }
                pending += Picked(f.name, f.absolutePath, "image/jpeg"); showPending(); return
            }
        } else {
            if (resultCode != RESULT_OK || data == null) return
            data.clipData?.let { c -> for (k in 0 until c.itemCount) uris += c.getItemAt(k).uri }
            if (uris.isEmpty()) data.data?.let { uris += it }
        }
        if (uris.isEmpty()) return
        Toast.makeText(this, "Préparation…", Toast.LENGTH_SHORT).show()
        Thread {
            val got = uris.take(10).mapNotNull { Attachments.copyIn(this, it) }
            runOnUiThread {
                if (got.size < uris.size) Toast.makeText(this, "Un fichier n'a pas pu être ajouté (plus de 25 Mo ?).", Toast.LENGTH_LONG).show()
                pending += got; showPending()
                input.requestFocus()
            }
        }.start()
    }

    private fun showPending() {
        pendingBar.removeAllViews()
        pendingScroll.visibility = if (pending.isEmpty()) View.GONE else View.VISIBLE
        for (p in pending.toList()) {
            val chip = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = rounded(PANEL, CYAN, 12)
                setPadding(dp(6), dp(4), dp(2), dp(4))
            }
            val thumb = if (p.isImage) thumbnail(p.path) else null
            if (thumb != null) chip.addView(ImageView(this).apply {
                setImageBitmap(thumb); scaleType = ImageView.ScaleType.CENTER_CROP
            }, LinearLayout.LayoutParams(dp(40), dp(40)))
            else chip.addView(TextView(this).apply {
                text = p.name.take(24); setTextColor(TEXT); textSize = 13f
                setCompoundDrawablesRelativeWithIntrinsicBounds(R.drawable.ic_file, 0, 0, 0)
                compoundDrawablePadding = dp(6); compoundDrawableTintList = android.content.res.ColorStateList.valueOf(MUTED)
            })
            chip.addView(iconButton(R.drawable.ic_close, "Retirer") { pending.remove(p); showPending() }.apply {
                imageTintList = android.content.res.ColorStateList.valueOf(MUTED); setPadding(dp(10), dp(10), dp(10), dp(10))
            }, LinearLayout.LayoutParams(dp(36), dp(36)))
            pendingBar.addView(chip, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { setMargins(0, 0, dp(8), 0) })
        }
    }

    private fun render() {
        if (drawerOpen && shownSync != AtlasSession.syncVersion) { shownSync = AtlasSession.syncVersion; fillDrawerList() }
        val s = AtlasSession.state
        stateView.text = if (s == State.LISTENING && AtlasSession.partialText.isNotBlank())
            "« ${AtlasSession.partialText} »" else s.label + (if (Battery.saving(this)) " · Économie de batterie" else "")
        mic.background = if (s == State.LISTENING) GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(OK) } else null
        mic.setImageResource(if (s == State.LISTENING || s == State.SPEAKING) R.drawable.ic_stop else R.drawable.ic_mic)
        mic.imageTintList = android.content.res.ColorStateList.valueOf(if (s == State.LISTENING) BG else TEXT)

        // On ne reconstruit la conversation que si elle a changé (pas à chaque mot entendu)
        val key = AtlasSession.currentId + "|" + AtlasSession.convVersion + "|" + AtlasSession.entries.size + "|" +
            AtlasSession.entries.count { it.answered }
        if (key == renderedKey) return
        renderedKey = key
        // Nouvelle réponse d'Atlas dans la même conversation : ses lettres défileront
        val lastEntry = AtlasSession.entries.lastOrNull()
        val fresh = lastEntry != null && !lastEntry.fromUser && !lastEntry.error && lastEntry.confirmId == null &&
            AtlasSession.currentId == typedConv && AtlasSession.convVersion == typedSync &&
            AtlasSession.entries.size > typedCount && lastEntry.text.length > 1
        typedConv = AtlasSession.currentId; typedSync = AtlasSession.convVersion; typedCount = AtlasSession.entries.size
        stopTyping()
        var typingView: TextView? = null
        val hiddenAfter = mutableListOf<View>()
        log.removeAllViews()
        if (AtlasSession.entries.isEmpty()) log.addView(welcome())
        for (e in AtlasSession.entries) {
            if (e.text.isNotBlank()) {
                val b = if (e.fromUser) bubble(e.text) else atlasMessage(e.text, e.error)
                b.setOnLongClickListener {
                    val report = AtlasSession.crashReport
                    copy(if (report != null && e.text.startsWith("Atlas s'est fermé")) report else e.text)
                    true
                }
                log.addView(b)
                if (fresh && e === lastEntry) typingView = (b as? LinearLayout)?.getChildAt(1) as? TextView
            }
            val firstExtra = log.childCount
            for (img in e.images) imageView(img)?.let { log.addView(it) }
            if (e.actions.isNotEmpty()) {
                log.addView(TextView(this).apply {
                    text = e.actions.joinToString(" · ")
                    setTextColor(MUTED); textSize = 11f; setPadding(dp(40), dp(2), 0, dp(6))
                })
            }
            if (e === AtlasSession.entries.lastOrNull() && AtlasSession.canAskClaude()) {
                log.addView(TextView(this).apply {
                    text = "Demander à Claude"; setTextColor(Color.parseColor("#7DD3FC")); textSize = 13f
                    setCompoundDrawablesRelativeWithIntrinsicBounds(R.drawable.ic_refresh, 0, 0, 0)
                    compoundDrawablePadding = dp(6)
                    compoundDrawableTintList = android.content.res.ColorStateList.valueOf(Color.parseColor("#7DD3FC"))
                    setPadding(dp(38), dp(2), dp(12), dp(8))
                    setOnClickListener { AtlasSession.askClaudeAgain() }
                })
            }
            if (e.confirmId != null && !e.answered) log.addView(confirmRow(e))
            if (fresh && e === lastEntry) for (i in firstExtra until log.childCount) hiddenAfter += log.getChildAt(i)
        }
        // En économie de batterie : la réponse s'affiche d'un coup (pas d'animation image par image)
        if (!Battery.saving(this)) typingView?.let { typeOut(it, lastEntry!!.text, hiddenAfter) }
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
    }

    private var typedConv = ""
    private var typedSync = -1
    private var typedCount = Int.MAX_VALUE
    private var typing: Runnable? = null
    private val typingHandler = android.os.Handler(android.os.Looper.getMainLooper())

    private fun stopTyping() {
        typing?.let { typingHandler.removeCallbacks(it); it.run() }
        typing = null
    }

    /** Les lettres de la réponse défilent, comme sur ChatGPT ; le reste apparaît à la fin. */
    private fun typeOut(view: TextView, text: String, after: List<View>) {
        after.forEach { it.visibility = View.GONE }
        val step = maxOf(2, (text.length + 239) / 240)   // ~4 s au plus, même pour un long texte
        var n = 0
        var done = false
        val finish = Runnable {
            if (!done) {
                done = true
                view.text = text
                after.forEach { it.visibility = View.VISIBLE }
                scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
            }
        }
        val tick = object : Runnable {
            override fun run() {
                if (done) return
                n += step
                if (n >= text.length) { typing = null; finish.run(); return }
                if (n > 0 && Character.isHighSurrogate(text[n - 1])) n++   // ne pas couper un emoji
                view.text = text.substring(0, n) + " ▍"
                val child = scroll.getChildAt(0)
                if (child != null && child.bottom - (scroll.scrollY + scroll.height) < dp(120)) scroll.scrollTo(0, child.bottom)
                typingHandler.postDelayed(this, 16)
            }
        }
        typing = finish
        view.text = ""
        typingHandler.post(tick)
    }

    private fun copy(text: String) {
        getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("Atlas", text))
        Toast.makeText(this, "Copié", Toast.LENGTH_SHORT).show()
    }

    /** Charge une image en taille réduite (pour ne pas saturer la mémoire du téléphone). */
    private fun thumbnail(where: String): Bitmap? = thumbs.getOrPut(where) {
        runCatching {
            fun open() = if (where.startsWith("content://")) contentResolver.openInputStream(Uri.parse(where))
            else java.io.FileInputStream(where)
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            open()?.use { BitmapFactory.decodeStream(it, null, bounds) }
            var sample = 1
            while (bounds.outWidth / (sample * 2) >= 900) sample *= 2
            open()?.use { BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = sample }) }
        }.getOrNull()
    }

    private fun imageView(where: String): View? {
        val bmp = thumbnail(where) ?: return TextView(this).apply {
            text = "Image supprimée de la Galerie"; setTextColor(MUTED); textSize = 12f
            setPadding(dp(14), dp(4), dp(14), dp(4))
        }
        val width = (resources.displayMetrics.widthPixels * 0.78).toInt()
        return LinearLayout(this).apply {
            setPadding(0, dp(6), 0, dp(2))
            addView(ImageView(context).apply {
                setImageBitmap(bmp)
                adjustViewBounds = true
                scaleType = ImageView.ScaleType.FIT_CENTER
                background = rounded(PANEL, CYAN, 12)
                setPadding(dp(3), dp(3), dp(3), dp(3))
                setOnClickListener { openImage(where) }
            }, LinearLayout.LayoutParams(width, WRAP_CONTENT))
        }
    }

    private fun openImage(where: String) {
        if (!where.startsWith("content://")) return
        try {
            startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(where), "image/*")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
        } catch (_: Exception) {
            Toast.makeText(this, "Ouvre l'appli Galerie, album « Atlas ».", Toast.LENGTH_LONG).show()
        }
    }

    // ===================================================================== //
    //  Allumer / éteindre Atlas sur le PC
    // ===================================================================== //
    private fun showPcPower() {
        val tools = AtlasSession.phoneTools
        Toast.makeText(this, "Je regarde si le PC répond…", Toast.LENGTH_SHORT).show()
        Thread {
            val st = tools.pcState()
            runOnUiThread {
                if (isFinishing) return@runOnUiThread
                val b = AlertDialog.Builder(this).setTitle("Atlas sur le PC").setMessage(st.description)
                when (st) {
                    PhoneTools.PcState.OFF -> b.setPositiveButton("Allumer Atlas") { _, _ -> pcAction("Démarrage d'Atlas sur le PC… (≈ 20 s)") { tools.startPcAtlas() } }
                    PhoneTools.PcState.ON -> b.setPositiveButton("Éteindre Atlas") { _, _ -> pcAction("Extinction…") { tools.stopPcAtlas() } }
                    PhoneTools.PcState.UNREACHABLE -> b.setPositiveButton("Réessayer") { _, _ -> showPcPower() }
                    PhoneTools.PcState.NOT_SET -> b.setPositiveButton("Réglages") { _, _ ->
                        startActivity(Intent(this, SettingsActivity::class.java)) }
                }
                b.setNegativeButton("Fermer", null).show()
            }
        }.start()
    }

    private fun pcAction(waiting: String, action: () -> String) {
        Toast.makeText(this, waiting, Toast.LENGTH_LONG).show()
        Thread {
            val msg = runCatching(action).getOrElse { "Erreur : ${it.javaClass.simpleName}" }
            runOnUiThread {
                if (!isFinishing) AlertDialog.Builder(this).setMessage(msg).setPositiveButton("OK", null).show()
            }
        }.start()
    }

    /** Accueil quand la conversation est vide : le logo Atlas et une phrase, au centre. */
    private fun welcome(): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER
        val ring = FrameLayout(context).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setStroke(dp(2), CYAN); setColor(Color.TRANSPARENT) }
            addView(emblem(dp(96)), FrameLayout.LayoutParams(dp(96), dp(96), Gravity.CENTER))
        }
        addView(ring, LinearLayout.LayoutParams(dp(124), dp(124)))
        val name = AtlasSession.prefs.userName.trim().split(" ").firstOrNull().orEmpty()
        addView(TextView(context).apply {
            text = if (name.isNotBlank()) SpannableString("Bonjour $name,\nque puis-je faire pour toi ?").apply {
                setSpan(ForegroundColorSpan(Color.parseColor("#7DD3FC")), 8, 8 + name.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            } else "Que puis-je faire pour toi ?"
            setTextColor(TEXT); textSize = 22f; gravity = Gravity.CENTER; typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(8), dp(20), dp(8), dp(6))
        })
        addView(TextView(context).apply {
            text = "Écris, appuie sur le micro ou dis « Atlas »."
            setTextColor(MUTED); textSize = 13f; gravity = Gravity.CENTER
        })
        layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT)
        minimumHeight = (resources.displayMetrics.heightPixels * 0.6).toInt()
    }

    /** Ton message : une bulle à droite. */
    private fun bubble(text: String): LinearLayout {
        val tv = TextView(this).apply {
            this.text = text; setTextColor(TEXT); textSize = 15f
            setPadding(dp(16), dp(10), dp(16), dp(10))
            background = rounded(Color.parseColor("#2938BDF8"), Color.parseColor("#4738BDF8"), 20)
            maxWidth = (resources.displayMetrics.widthPixels * 0.78).toInt()
        }
        return LinearLayout(this).apply {
            gravity = Gravity.END
            setPadding(0, dp(10), 0, dp(4))
            addView(tv)
        }
    }

    /** Réponse d'Atlas : sans bulle, avec le logo à gauche (comme Claude / ChatGPT). */
    private fun atlasMessage(text: String, error: Boolean): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        setPadding(0, dp(12), 0, dp(4))
        addView(emblem(dp(26)), LinearLayout.LayoutParams(dp(26), dp(26)).apply { setMargins(0, dp(1), dp(12), 0) })
        addView(TextView(context).apply {
            this.text = text; textSize = 15.5f
            setTextColor(if (error) DANGER else TEXT)
            setLineSpacing(0f, 1.15f)
            setTextIsSelectable(false)
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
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
