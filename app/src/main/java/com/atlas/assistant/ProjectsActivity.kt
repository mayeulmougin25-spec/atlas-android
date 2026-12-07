package com.atlas.assistant

import android.app.Activity
import android.app.AlertDialog
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import com.atlas.assistant.MainActivity.Companion.BG
import com.atlas.assistant.MainActivity.Companion.CYAN
import com.atlas.assistant.MainActivity.Companion.DANGER
import com.atlas.assistant.MainActivity.Companion.MUTED
import com.atlas.assistant.MainActivity.Companion.PANEL
import com.atlas.assistant.MainActivity.Companion.TEXT
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.Executors

/**
 * Projets et Atlas Code sur le téléphone. Tout est stocké et calculé sur le PC :
 * le téléphone affiche les projets et discute dans leurs conversations à distance.
 * Trois écrans : la liste, un projet, une conversation.
 */
class ProjectsActivity : Activity() {

    private sealed class Screen {
        object List : Screen()
        data class Project(val id: String) : Screen()
        data class Chat(val projectId: String, var conversationId: String, val firstText: String? = null) : Screen()
    }

    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private lateinit var tools: PhoneTools
    private var kind = "chat"
    private val stack = ArrayDeque<Screen>()

    private lateinit var root: LinearLayout
    private lateinit var titleView: TextView
    private lateinit var actionButton: ImageButton
    private lateinit var body: FrameLayout
    private val projectNames = mutableMapOf<String, String>()

    private val isCode get() = kind == "code"

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        tools = PhoneTools(applicationContext, Prefs(this))
        kind = intent.getStringExtra("kind") ?: "chat"
        window.statusBarColor = BG; window.navigationBarColor = BG

        root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(BG) }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(4), dp(10), dp(4), dp(6))
        }
        header.addView(iconButton(R.drawable.ic_back, "Retour") { goBack() })
        titleView = TextView(this).apply {
            setTextColor(TEXT); textSize = 19f; typeface = Typeface.DEFAULT_BOLD; maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END; setPadding(dp(4), 0, 0, 0)
        }
        header.addView(titleView, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        actionButton = iconButton(R.drawable.ic_plus, "Nouveau") {}
        header.addView(actionButton)
        root.addView(header)
        body = FrameLayout(this)
        root.addView(body, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        setContentView(root)
        show(Screen.List)
    }

    private fun show(s: Screen, push: Boolean = true) {
        if (push) stack.addLast(s)
        when (s) {
            is Screen.List -> showList()
            is Screen.Project -> showProject(s.id)
            is Screen.Chat -> showChat(s)
        }
    }

    private fun goBack() {
        if (stack.size <= 1) { finish(); return }
        stack.removeLast()
        show(stack.last(), push = false)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = goBack()

    // ===================================================================== //
    //  Outils d'affichage
    // ===================================================================== //

    private fun iconButton(icon: Int, description: String, onClick: () -> Unit) = ImageButton(this).apply {
        setImageResource(icon); contentDescription = description
        imageTintList = android.content.res.ColorStateList.valueOf(TEXT)
        background = null; scaleType = ImageView.ScaleType.FIT_CENTER
        setPadding(dp(11), dp(11), dp(11), dp(11))
        layoutParams = LinearLayout.LayoutParams(dp(46), dp(46))
        setOnClickListener { onClick() }
    }

    private fun rounded(color: Int, stroke: Int? = null, radius: Int = 14) = GradientDrawable().apply {
        setColor(color); cornerRadius = dp(radius).toFloat()
        if (stroke != null) setStroke(dp(1), stroke)
    }

    private fun text(t: String, size: Float = 14f, color: Int = TEXT, bold: Boolean = false) = TextView(this).apply {
        text = t; textSize = size; setTextColor(color)
        if (bold) typeface = Typeface.DEFAULT_BOLD
        setLineSpacing(0f, 1.12f)
    }

    private fun scrollColumn(): Pair<ScrollView, LinearLayout> {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(4), dp(16), dp(24)) }
        val sv = ScrollView(this).apply { addView(col); isFillViewport = true }
        return sv to col
    }

    private fun loading(message: String = "Chargement depuis le PC…") {
        body.removeAllViews()
        body.addView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            addView(ProgressBar(context).apply { indeterminateTintList = android.content.res.ColorStateList.valueOf(CYAN) })
            addView(text(message, 14f, MUTED).apply { setPadding(0, dp(10), 0, 0) })
        }, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
    }

    private fun failure(message: String, retry: () -> Unit) {
        body.removeAllViews()
        body.addView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setPadding(dp(30), 0, dp(30), 0)
            addView(text(message, 15f, DANGER).apply { gravity = Gravity.CENTER })
            addView(text("Réessayer", 15f, CYAN, bold = true).apply {
                setPadding(dp(16), dp(18), dp(16), dp(10)); setOnClickListener { retry() }
            })
        }, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
    }

    /** Appel au PC en arrière-plan, puis suite sur l'écran. */
    private fun <T> call(work: () -> T, then: (T) -> Unit, onError: (String) -> Unit) {
        io.execute {
            val r = runCatching { work() }
            main.post {
                if (isFinishing) return@post
                r.onSuccess(then).onFailure { onError(it.message ?: it.javaClass.simpleName) }
            }
        }
    }

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    // ===================================================================== //
    //  Écran 1 : la liste des projets
    // ===================================================================== //

    private fun showList() {
        titleView.text = if (isCode) "Atlas Code" else "Projets"
        actionButton.visibility = View.VISIBLE
        actionButton.setImageResource(R.drawable.ic_plus)
        actionButton.setOnClickListener { createProject() }
        loading()
        call({ JSONArray(tools.pcApi("GET", "/api/projects?kind=$kind")) }, { list ->
            val (sv, col) = scrollColumn()
            col.addView(text(if (isCode) "Atlas écrit de vrais programmes sur ton PC : il crée les fichiers, les lance et corrige les erreurs."
                             else "Chaque projet a ses instructions et ses fichiers : Atlas s'en sert dans toutes ses conversations.",
                13.5f, MUTED).apply { setPadding(0, 0, 0, dp(14)) })
            if (list.length() == 0) {
                col.addView(text(if (isCode) "Aucun projet de code. Touche + pour en créer un, puis demande par exemple « Fais-moi un jeu du serpent en Python »."
                                 else "Aucun projet. Touche + pour en créer un (cours, travail, passe-temps…).", 14f, MUTED).apply {
                    gravity = Gravity.CENTER; setPadding(dp(16), dp(26), dp(16), dp(26))
                    background = rounded(Color.TRANSPARENT, Color.parseColor("#1E3350"))
                })
            }
            for (i in 0 until list.length()) {
                val p = list.getJSONObject(i)
                projectNames[p.getString("id")] = p.optString("name")
                col.addView(projectCard(p), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(10) })
            }
            body.removeAllViews(); body.addView(sv)
        }, { failure(it) { showList() } })
    }

    private fun projectCard(p: JSONObject) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(14), dp(16), dp(14))
        background = rounded(PANEL, Color.parseColor("#1A2C45"))
        val name = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            addView(ImageView(context).apply {
                setImageResource(if (isCode) R.drawable.ic_code else R.drawable.ic_folder)
                imageTintList = android.content.res.ColorStateList.valueOf(CYAN)
            }, LinearLayout.LayoutParams(dp(18), dp(18)).apply { marginEnd = dp(10) })
            addView(text(p.optString("name"), 16f, TEXT, bold = true))
        }
        addView(name)
        val desc = p.optString("instructions").ifBlank { if (isCode) p.optString("folder") else "" }
        if (desc.isNotBlank()) addView(text(desc, 13f, Color.parseColor("#9FB2C8")).apply {
            maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END; setPadding(0, dp(6), 0, 0)
        })
        val n = p.optInt("conversations"); val f = p.optInt("files")
        addView(text("$n conversation${if (n > 1) "s" else ""}" + (if (f > 0) " · $f fichier${if (f > 1) "s" else ""}" else ""),
            11.5f, MUTED).apply { setPadding(0, dp(6), 0, 0) })
        setOnClickListener { show(Screen.Project(p.getString("id"))) }
    }

    private fun createProject() {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0) }
        val name = EditText(this).apply { hint = if (isCode) "Nom (ex : Jeu du serpent)" else "Nom (ex : Cours de maths)"; setSingleLine() }
        val ins = EditText(this).apply {
            hint = if (isCode) "Ce que tu veux créer (facultatif)" else "Instructions pour Atlas (facultatif)"
            minLines = 2; maxLines = 5
        }
        box.addView(name); box.addView(ins)
        AlertDialog.Builder(this)
            .setTitle(if (isCode) "Nouveau projet de code" else "Nouveau projet")
            .setView(box)
            .setNegativeButton("Annuler", null)
            .setPositiveButton("Créer") { _, _ ->
                val n = name.text.toString().trim()
                if (n.isEmpty()) return@setPositiveButton
                loading("Création sur le PC…")
                call({
                    JSONObject(tools.pcApi("POST", "/api/projects",
                        JSONObject().put("name", n).put("instructions", ins.text.toString()).put("kind", kind)))
                }, { p -> projectNames[p.getString("id")] = p.optString("name"); show(Screen.Project(p.getString("id"))) },
                    { failure(it) { showList() } })
            }
            .show()
    }

    // ===================================================================== //
    //  Écran 2 : un projet
    // ===================================================================== //

    private fun showProject(id: String) {
        titleView.text = projectNames[id] ?: if (isCode) "Atlas Code" else "Projet"
        actionButton.visibility = View.VISIBLE
        actionButton.setImageResource(R.drawable.ic_trash)
        actionButton.setOnClickListener { deleteProject(id) }
        loading()
        call({ JSONObject(tools.pcApi("GET", "/api/projects/" + enc(id))) }, { p ->
            projectNames[id] = p.optString("name"); titleView.text = p.optString("name")
            val (sv, col) = scrollColumn()
            if (isCode) {
                col.addView(section("Dossier sur le PC"))
                col.addView(text(p.optString("folder"), 12.5f, Color.parseColor("#7DD3FC")).apply {
                    typeface = Typeface.MONOSPACE; setPadding(dp(10), dp(8), dp(10), dp(8))
                    background = rounded(Color.parseColor("#0A1220"), radius = 8)
                })
            }
            col.addView(section("Instructions"))
            val ins = EditText(this).apply {
                setText(p.optString("instructions")); setTextColor(TEXT); setHintTextColor(MUTED); textSize = 14f
                hint = if (isCode) "Ce que tu veux créer, des consignes…" else "Ex : « Explique simplement, comme un prof patient. »"
                minLines = 2; maxLines = 6; gravity = Gravity.TOP
                background = rounded(Color.parseColor("#07101C"), Color.parseColor("#1E3350"), 10)
                setPadding(dp(12), dp(10), dp(12), dp(10))
            }
            col.addView(ins)
            col.addView(text("Enregistrer les instructions", 14f, CYAN, bold = true).apply {
                setPadding(0, dp(10), 0, dp(4))
                setOnClickListener {
                    call({ tools.pcApi("PUT", "/api/projects/" + enc(id), JSONObject().put("instructions", ins.text.toString())) },
                        { this.text = "Enregistré ✓"; main.postDelayed({ this.text = "Enregistrer les instructions" }, 1500) },
                        { msg -> this.text = msg })
                }
            })
            val files = p.optJSONArray("files") ?: JSONArray()
            col.addView(section("Fichiers"))
            if (files.length() == 0) col.addView(text("Ajoute des fichiers depuis Atlas sur le PC (page du projet) : Atlas les connaîtra dans tout le projet.", 13f, MUTED))
            for (i in 0 until files.length()) col.addView(row(R.drawable.ic_file, files.getJSONObject(i).optString("name"), null))
            val convs = p.optJSONArray("conversations") ?: JSONArray()
            col.addView(section("Conversations"))
            if (convs.length() == 0) col.addView(text("Pas encore de conversation. Écris en bas pour en démarrer une.", 13f, MUTED))
            for (i in 0 until convs.length()) {
                val c = convs.getJSONObject(i)
                col.addView(row(R.drawable.ic_chat, c.optString("title")) {
                    show(Screen.Chat(id, c.getString("id")))
                })
            }
            val wrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            wrap.addView(sv, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            wrap.addView(composer(if (isCode) "Décris ce qu'Atlas doit programmer…" else "Écris pour démarrer une conversation…") { t ->
                show(Screen.Chat(id, "", t))
            })
            body.removeAllViews(); body.addView(wrap)
        }, { failure(it) { showProject(id) } })
    }

    private fun section(t: String) = text(t.uppercase(), 12f, MUTED, bold = true).apply {
        letterSpacing = 0.06f; setPadding(0, dp(18), 0, dp(8))
    }

    private fun row(icon: Int, label: String, onClick: (() -> Unit)?) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
        setPadding(dp(12), dp(12), dp(12), dp(12))
        background = rounded(Color.parseColor("#0B1524"), radius = 10)
        addView(ImageView(context).apply {
            setImageResource(icon); imageTintList = android.content.res.ColorStateList.valueOf(MUTED)
        }, LinearLayout.LayoutParams(dp(18), dp(18)).apply { marginEnd = dp(12) })
        addView(text(label, 14.5f).apply { maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END },
            LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(6) }
        if (onClick != null) setOnClickListener { onClick() }
    }

    private fun deleteProject(id: String) {
        AlertDialog.Builder(this)
            .setTitle("Supprimer le projet ?")
            .setMessage("Le projet « ${projectNames[id] ?: ""} » et toutes ses conversations seront supprimés." +
                if (isCode) "\n(Le dossier de code sur ton PC est gardé.)" else "")
            .setNegativeButton("Annuler", null)
            .setPositiveButton("Supprimer") { _, _ ->
                call({ tools.pcApi("DELETE", "/api/projects/" + enc(id)) }, { goBack() },
                    { msg -> failure(msg) { showProject(id) } })
            }
            .show()
    }

    // ===================================================================== //
    //  Écran 3 : une conversation du projet (Atlas répond depuis le PC)
    // ===================================================================== //

    private lateinit var chatLog: LinearLayout
    private lateinit var chatScroll: ScrollView
    private var waiting = false

    private fun showChat(s: Screen.Chat) {
        titleView.text = projectNames[s.projectId] ?: "Conversation"
        actionButton.visibility = View.INVISIBLE
        chatLog = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(14), dp(4), dp(14), dp(16)) }
        chatScroll = ScrollView(this).apply { addView(chatLog) }
        val wrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        wrap.addView(chatScroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        wrap.addView(composer(if (isCode) "Demande une modification, un ajout…" else "Écris à Atlas…") { t -> send(s, t) })
        body.removeAllViews(); body.addView(wrap)
        if (s.conversationId.isNotBlank()) {
            chatLog.addView(text("Chargement…", 13f, MUTED))
            call({ JSONObject(tools.pcApi("GET", "/api/sync/conversation/" + enc(s.conversationId))) }, { conv ->
                chatLog.removeAllViews()
                val msgs = conv.optJSONArray("messages") ?: JSONArray()
                for (i in 0 until msgs.length()) {
                    val m = msgs.getJSONObject(i)
                    if (m.optString("role") == "user") userBubble(m.optString("text"))
                    else atlasMessage(m.optString("text"), m.optBoolean("error"), m.optJSONArray("actions"))
                }
                scrollDown()
            }, { msg -> chatLog.removeAllViews(); atlasMessage(msg, true, null) })
        }
        s.firstText?.let { first -> if (s.conversationId.isBlank()) send(s, first) }
    }

    private fun send(s: Screen.Chat, t: String) {
        if (waiting || t.isBlank()) return
        waiting = true
        userBubble(t)
        val thinking = text(if (isCode) "Atlas travaille sur le PC… (ça peut prendre quelques minutes)" else "Atlas réfléchit…", 13.5f, MUTED).apply {
            setPadding(dp(38), dp(10), 0, dp(4))
        }
        chatLog.addView(thinking); scrollDown()
        val body = JSONObject().put("text", t)
        if (s.conversationId.isNotBlank()) body.put("conversation_id", s.conversationId) else body.put("project", s.projectId)
        call({ JSONObject(tools.pcApi("POST", "/api/remote/chat", body, readTimeout = 15 * 60_000)) }, { r ->
            waiting = false
            chatLog.removeView(thinking)
            s.conversationId = r.optString("conversation_id", s.conversationId)
            handleReply(r)
        }, { msg ->
            waiting = false
            chatLog.removeView(thinking)
            atlasMessage(msg, true, null)
        })
    }

    private fun handleReply(r: JSONObject) {
        atlasMessage(r.optString("text"), r.optBoolean("error"), r.optJSONArray("actions"))
        val files = r.optJSONArray("files")
        for (i in 0 until (files?.length() ?: 0)) {
            val name = files!!.optJSONObject(i)?.optString("name").orEmpty()
            if (name.isNotBlank()) chatLog.addView(text("Fichier créé sur le PC : $name", 12.5f, MUTED).apply { setPadding(dp(38), 0, 0, dp(4)) })
        }
        r.optJSONObject("confirm")?.let { c -> confirmRow(c.optString("id"), c.optString("description")) }
        scrollDown()
    }

    private fun confirmRow(id: String, description: String) {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(38), dp(6), 0, dp(8))
        }
        box.addView(text("Action à confirmer : $description", 13.5f, Color.parseColor("#FBBF24")))
        val buttons = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(8), 0, 0) }
        fun answer(ok: Boolean) {
            chatLog.removeView(box)
            val wait = text(if (ok) "Autorisé, Atlas continue…" else "Refusé.", 13f, MUTED).apply { setPadding(dp(38), dp(6), 0, dp(4)) }
            chatLog.addView(wait)
            call({ JSONObject(tools.pcApi("POST", "/api/remote/confirm", JSONObject().put("id", id).put("approved", ok), 15 * 60_000)) },
                { r -> chatLog.removeView(wait); handleReply(r) }, { msg -> chatLog.removeView(wait); atlasMessage(msg, true, null) })
        }
        buttons.addView(text("Autoriser", 14f, BG, bold = true).apply {
            setPadding(dp(16), dp(9), dp(16), dp(9)); background = rounded(Color.parseColor("#34D399"), radius = 10)
            setOnClickListener { answer(true) }
        }, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(10) })
        buttons.addView(text("Refuser", 14f, TEXT, bold = true).apply {
            setPadding(dp(16), dp(9), dp(16), dp(9)); background = rounded(Color.parseColor("#334155"), radius = 10)
            setOnClickListener { answer(false) }
        })
        box.addView(buttons)
        chatLog.addView(box)
    }

    private fun userBubble(t: String) {
        val row = LinearLayout(this).apply { gravity = Gravity.END; setPadding(dp(48), dp(10), 0, dp(4)) }
        row.addView(text(t, 15f).apply {
            setPadding(dp(14), dp(10), dp(14), dp(10)); background = rounded(Color.parseColor("#11233A"), Color.parseColor("#1E3A5C"), 18)
            setTextIsSelectable(true)
        })
        chatLog.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
    }

    private fun atlasMessage(t: String, error: Boolean, actions: JSONArray?) {
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(12), 0, dp(2)) }
        row.addView(FrameLayout(this).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.WHITE) }
            addView(ImageView(context).apply { setImageResource(R.drawable.atlas_emblem) },
                FrameLayout.LayoutParams(dp(21), dp(21), Gravity.CENTER))
        }, LinearLayout.LayoutParams(dp(26), dp(26)).apply { marginEnd = dp(12) })
        row.addView(text(t.ifBlank { "…" }, 15f, if (error) DANGER else TEXT).apply { setTextIsSelectable(true) },
            LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        chatLog.addView(row)
        if (actions != null && actions.length() > 0) {
            val list = (0 until actions.length()).joinToString("\n") { "• " + actions.optString(it) }
            chatLog.addView(text(list, 11.5f, MUTED).apply { typeface = Typeface.MONOSPACE; setPadding(dp(38), dp(4), 0, dp(4)) })
        }
    }

    private fun scrollDown() = chatScroll.post { chatScroll.fullScroll(View.FOCUS_DOWN) }

    // ===================================================================== //
    //  Zone de saisie
    // ===================================================================== //

    private fun composer(hint: String, onSend: (String) -> Unit): View {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(6), dp(6), dp(6))
            background = rounded(PANEL, Color.parseColor("#2638BDF8"), 24)
        }
        val input = EditText(this).apply {
            this.hint = hint; setHintTextColor(MUTED); setTextColor(TEXT); textSize = 15f
            background = null; maxLines = 5; imeOptions = EditorInfo.IME_ACTION_SEND
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE or
                android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
        }
        box.addView(input, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        val send = ImageButton(this).apply {
            setImageResource(R.drawable.ic_send); contentDescription = "Envoyer"
            imageTintList = android.content.res.ColorStateList.valueOf(BG)
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(CYAN) }
            setPadding(dp(10), dp(10), dp(10), dp(10)); scaleType = ImageView.ScaleType.FIT_CENTER
        }
        box.addView(send, LinearLayout.LayoutParams(dp(42), dp(42)))
        val go = {
            val t = input.text.toString().trim()
            if (t.isNotEmpty()) { input.setText(""); onSend(t) }
        }
        send.setOnClickListener { go() }
        return FrameLayout(this).apply {
            setPadding(dp(12), dp(6), dp(12), dp(12))
            addView(box)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        io.shutdownNow()
    }
}
