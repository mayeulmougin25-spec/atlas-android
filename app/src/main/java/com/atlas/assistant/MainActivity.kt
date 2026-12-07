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
    private lateinit var input: EditText
    private lateinit var mic: Button
    private lateinit var pendingBar: LinearLayout
    private lateinit var pendingScroll: android.widget.HorizontalScrollView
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
    }

    override fun onResume() {
        super.onResume()
        AtlasSession.listeners += refresh
        render()
        if (AtlasSession.prefs.wakeWordEnabled && hasMic()) WakeWordService.start(this)
        AppUpdater.checkQuietly(this)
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
            setTextColor(CYAN); textSize = 17f; maxLines = 1
            letterSpacing = 0.18f; typeface = Typeface.DEFAULT_BOLD
        }
        stateView = TextView(this).apply {
            setTextColor(MUTED); textSize = 12f; maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }
        val historyBtn = smallButton("☰") { showHistory() }
        val pcBtn = smallButton("💻") { showPcPower() }
        val reset = smallButton("+") { AtlasSession.reset() }
        val settings = smallButton("⚙") { startActivity(Intent(this, SettingsActivity::class.java)) }
        val titles = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(title); addView(stateView)
        }
        header.addView(titles, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        header.addView(pcBtn); header.addView(historyBtn); header.addView(reset); header.addView(settings)
        root.addView(header)

        // Conversation
        scroll = ScrollView(this).apply { isFillViewport = true }
        log = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(12))
        }
        scroll.addView(log)
        root.addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))

        // Pièces jointes en attente
        pendingBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(10), dp(4), dp(10), 0)
        }
        pendingScroll = android.widget.HorizontalScrollView(this).apply {
            addView(pendingBar); visibility = View.GONE; isHorizontalScrollBarEnabled = false
        }
        root.addView(pendingScroll, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))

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
        val attach = Button(this).apply {
            text = "📎"; textSize = 18f; setTextColor(TEXT)
            background = rounded(PANEL, Color.parseColor("#33A5DBF8"), 24)
            setOnClickListener { chooseAttachment() }
        }
        bar.addView(mic, LinearLayout.LayoutParams(dp(52), dp(52)))
        bar.addView(attach, LinearLayout.LayoutParams(dp(44), dp(44)).apply { setMargins(dp(6), 0, 0, 0) })
        bar.addView(input, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { setMargins(dp(6), 0, dp(6), 0) })
        bar.addView(send, LinearLayout.LayoutParams(dp(52), dp(52)))
        root.addView(bar)

        setContentView(root)
    }

    private fun smallButton(label: String, onClick: () -> Unit) = Button(this).apply {
        text = label; textSize = 18f; setTextColor(TEXT)
        background = rounded(PANEL, Color.parseColor("#33A5DBF8"), 10)
        layoutParams = LinearLayout.LayoutParams(dp(40), dp(40)).apply { setMargins(dp(4), 0, 0, 0) }
        setPadding(0, 0, 0, 0)
        setOnClickListener { onClick() }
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
            .setItems(arrayOf("📷  Prendre une photo", "🖼  Photos de la galerie", "📄  Fichier (PDF, Word, texte…)")) { _, which ->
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
                text = "📄 " + p.name.take(22); setTextColor(TEXT); textSize = 13f
            })
            chip.addView(Button(this).apply {
                text = "✕"; setTextColor(MUTED); textSize = 13f; background = null
                setOnClickListener { pending.remove(p); showPending() }
            }, LinearLayout.LayoutParams(dp(36), dp(36)))
            pendingBar.addView(chip, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { setMargins(0, 0, dp(8), 0) })
        }
    }

    private fun render() {
        val s = AtlasSession.state
        stateView.text = if (s == State.LISTENING && AtlasSession.partialText.isNotBlank())
            "« ${AtlasSession.partialText} »" else s.label
        mic.background = rounded(if (s == State.LISTENING) OK else PANEL, CYAN, 28)
        mic.text = if (s == State.LISTENING || s == State.SPEAKING) "■" else "🎙"

        // On ne reconstruit la conversation que si elle a changé (pas à chaque mot entendu)
        val key = AtlasSession.currentId + "|" + AtlasSession.entries.size + "|" +
            AtlasSession.entries.count { it.answered }
        if (key == renderedKey) return
        renderedKey = key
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
            if (e.text.isNotBlank()) {
                val b = bubble(e.text, e.fromUser, color, if (e.error) DANGER else null)
                b.getChildAt(0).setOnLongClickListener {
                    val report = AtlasSession.crashReport
                    copy(if (report != null && e.text.startsWith("Atlas s'est fermé")) report else e.text)
                    true
                }
                log.addView(b)
            }
            for (img in e.images) imageView(img)?.let { log.addView(it) }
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
            text = "🖼 Image supprimée de la Galerie"; setTextColor(MUTED); textSize = 12f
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
                val b = AlertDialog.Builder(this).setTitle("💻  Atlas sur le PC").setMessage(st.description)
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

    // ===================================================================== //
    //  Historique
    // ===================================================================== //
    private fun showHistory() {
        val list = AtlasSession.history.list()
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(8))
        }
        val dialog = AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_NoActionBar)
            .setTitle("Historique")
            .setView(ScrollView(this).apply { addView(box) })
            .setNegativeButton("Fermer", null)
            .create()
        if (list.isEmpty()) {
            box.addView(TextView(this).apply {
                text = "Aucune conversation enregistrée pour l'instant."
                setTextColor(MUTED); setPadding(dp(8), dp(12), dp(8), dp(12))
            })
        }
        val fmt = SimpleDateFormat("EEE d MMM, HH:mm", Locale.FRANCE)
        for (c in list) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = rounded(if (c.id == AtlasSession.currentId) Color.parseColor("#1A38BDF8") else PANEL,
                    Color.parseColor("#3338BDF8"), 12)
                setPadding(dp(12), dp(10), dp(4), dp(10))
            }
            val texts = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                addView(TextView(context).apply {
                    text = c.title.ifBlank { "Conversation" }; setTextColor(TEXT); textSize = 15f
                    maxLines = 2
                })
                addView(TextView(context).apply {
                    text = fmt.format(Date(c.updated)) + " · ${c.count} messages"; setTextColor(MUTED); textSize = 12f
                })
            }
            row.addView(texts, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            row.addView(Button(this).apply {
                text = "🗑"; textSize = 16f; background = null
                setOnClickListener {
                    AlertDialog.Builder(this@MainActivity)
                        .setMessage("Supprimer « ${c.title.take(40)} » ?")
                        .setPositiveButton("Supprimer") { _, _ ->
                            AtlasSession.deleteConversation(c.id); dialog.dismiss(); showHistory()
                        }
                        .setNegativeButton("Annuler", null).show()
                }
            }, LinearLayout.LayoutParams(dp(48), dp(48)))
            row.setOnClickListener {
                if (AtlasSession.state == State.THINKING) {
                    Toast.makeText(this, "Attends qu'Atlas ait fini de répondre.", Toast.LENGTH_SHORT).show()
                } else {
                    AtlasSession.open(c.id); dialog.dismiss()
                }
            }
            box.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(8) })
        }
        dialog.show()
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

    private fun bubble(text: String, mine: Boolean, color: Int, stroke: Int? = null): LinearLayout {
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
