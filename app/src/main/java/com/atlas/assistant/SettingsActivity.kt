package com.atlas.assistant

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.util.TypedValue
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import com.atlas.assistant.MainActivity.Companion.BG
import com.atlas.assistant.MainActivity.Companion.CYAN
import com.atlas.assistant.MainActivity.Companion.MUTED
import com.atlas.assistant.MainActivity.Companion.OK
import com.atlas.assistant.MainActivity.Companion.PANEL
import com.atlas.assistant.MainActivity.Companion.TEXT

class SettingsActivity : Activity() {
    private val prefs get() = AtlasSession.prefs
    private lateinit var apiKey: EditText
    private lateinit var mistralKey: EditText
    private lateinit var deezer: EditText
    private lateinit var name: EditText
    private lateinit var profile: EditText
    private lateinit var pcUrl: EditText
    private lateinit var pcCode: EditText
    private lateinit var wake: Switch
    private lateinit var col: LinearLayout

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = BG
        col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(20), dp(20), dp(40))
        }
        val scroll = ScrollView(this).apply { setBackgroundColor(BG); fitsSystemWindows = true; addView(col) }

        col.addView(ImageView(this).apply {
            setImageResource(R.drawable.atlas_logo_full)
            adjustViewBounds = true
            background = GradientDrawable().apply { setColor(Color.WHITE); cornerRadius = dp(18).toFloat() }
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }, LinearLayout.LayoutParams(dp(150), WRAP_CONTENT).apply {
            gravity = android.view.Gravity.CENTER_HORIZONTAL; bottomMargin = dp(16)
        })
        title("Réglages d'Atlas")

        section("À propos de moi")
        note("Écris ici tout ce que tu veux qu'Atlas sache de toi : nom, métier, passions, projets, proches, " +
            "façon dont il doit te parler… Atlas le garde en tête en priorité, et c'est synchronisé avec le PC.")
        profile = field("Ex : Je m'appelle Léa Martin, je suis ébéniste en Suisse…", prefs.profile).apply {
            isSingleLine = false; minLines = 5; maxLines = 14; gravity = android.view.Gravity.TOP
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            filters = arrayOf(android.text.InputFilter.LengthFilter(8000))
        }

        section("1. Cerveau (Claude)")
        note("Crée une clé sur platform.claude.com, rubrique API Keys, puis colle-la ici.")
        apiKey = field("Clé API Claude (sk-ant-…)", prefs.apiKey, secret = true)
        note("Secours : si Claude ne répond pas, Atlas demande à Atlas sur ton PC (Mistral puis qwen2.5, gratuits). " +
            "La clé API Mistral ci-dessous est payante à l'usage : laisse-la vide pour rester gratuit.")
        mistralKey = field("Clé API Mistral (payante, facultatif)", prefs.mistralKey, secret = true)
        name = field("Ton prénom", prefs.userName)

        section("🎵 Musique : Deezer")
        note("Pour dire « Mets ma playlist Sport » : colle le lien de ton profil Deezer (dans Deezer : ton profil > " +
            "Partager > Copier le lien). Ton profil et tes playlists doivent être publics.")
        deezer = field("Lien de ton profil Deezer", prefs.deezerProfile)


        section("2. Autorisations")
        note("Micro, contacts, appels, SMS et notifications.")
        button("Accorder les autorisations") { askPermissions() }
        button("Autoriser Atlas à s'afficher par-dessus les applis") {
            open(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
        }
        note("Nécessaire pour qu'Atlas puisse ouvrir des applis quand tu lui parles écran verrouillé ou depuis une autre appli.")

        section("3. Remplacer Google Assistant")
        note("Dans l'écran qui s'ouvre : « Assistant numérique » (ou « Application d'assistance »), puis choisis Atlas.")
        button("Choisir Atlas comme assistant") {
            open(Intent(Settings.ACTION_VOICE_INPUT_SETTINGS), Intent(Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS))
        }
        note("Samsung : Paramètres > Fonctions avancées > Touche latérale > Appui prolongé > Réveiller l'assistant numérique.\n" +
            "Pense aussi à désactiver « Hey Google » dans l'appli Google pour éviter les doublons.")

        section("4. « Atlas » mains libres")
        wake = Switch(this).apply {
            text = "Écoute permanente du mot « Atlas »"; setTextColor(TEXT); isChecked = prefs.wakeWordEnabled
            setPadding(0, dp(8), 0, dp(8))
        }
        col.addView(wake)
        note("Atlas écoute en continu, sans internet, et une notification reste affichée. " +
            "Au premier lancement, il télécharge un petit modèle vocal (environ 40 Mo).")
        button("Empêcher le téléphone d'endormir Atlas") { askBatteryExemption() }
        note("Samsung : Paramètres > Batterie > Limites d'utilisation en arrière-plan > Applis jamais en veille > ajoute Atlas.")
        col.addView(Switch(this).apply {
            text = "Petite fenêtre par-dessus l'appli en cours (comme l'Assistant Google)"
            setTextColor(TEXT); isChecked = prefs.compactAssist
            setPadding(0, dp(10), 0, dp(6))
            setOnCheckedChangeListener { _, on -> prefs.compactAssist = on }
        })
        note("Quand tu appelles Atlas (mot « Atlas » ou bouton latéral), il s'affiche en bas de l'écran " +
            "sans quitter ce que tu fais. Décoche pour ouvrir l'appli complète.")
        voiceSection()

        section("5. Relier ton PC (facultatif)")
        note("Adresse affichée dans la fenêtre d'Atlas sur le PC (même Wi-Fi). Pour qu'Atlas te " +
            "reconnaisse comme son créateur : sur le PC, clique sur ta photo > « Lier un appareil » " +
            "et tape ici le code à 6 chiffres.")
        pcUrl = field("Adresse du PC, ex : http://192.168.1.20:8765", prefs.pcUrl)
        note("Pour joindre le PC de partout (pas seulement sur ton Wi-Fi) : installe Tailscale sur le PC et " +
            "sur le téléphone avec le même compte, puis mets ici l'adresse Tailscale du PC (elle commence par 100.). " +
            "Tu la trouves sur le PC : ta photo > « Lier un appareil ».")
        pcCode = field("Code de liaison (6 chiffres)", prefs.pcCode)

        col.addView(Switch(this).apply {
            text = "Modèles gratuits d'abord (qwen2.5 et Mistral sur le PC)"
            setTextColor(TEXT); isChecked = prefs.freeFirst
            setPadding(0, dp(10), 0, dp(6))
            setOnCheckedChangeListener { _, on -> prefs.freeFirst = on }
        })
        note("Les questions simples partent vers ton PC (gratuit, mais plus lent). Claude garde les demandes " +
            "complexes et tout ce qui agit sur le téléphone (SMS, appels, alarmes...). Si le PC est éteint, c'est Claude.")

        section("Mises à jour")
        note("Version installée : ${AppUpdater.installedName(this)}. Le téléphone et le PC se mettent à jour ensemble.")
        button("Rechercher une mise à jour") { AppUpdater.check(this, quiet = false) }

        val save = Button(this).apply {
            text = "Enregistrer"; setTextColor(BG); textSize = 16f
            background = GradientDrawable().apply { setColor(CYAN); cornerRadius = dp(12).toFloat() }
            setOnClickListener { save() }
        }
        col.addView(save, LinearLayout.LayoutParams(MATCH_PARENT, dp(52)).apply { topMargin = dp(28) })

        setContentView(scroll)
    }

    private fun save() {
        prefs.apiKey = apiKey.text.toString()
        prefs.mistralKey = mistralKey.text.toString()
        prefs.deezerProfile = deezer.text.toString()
        prefs.userName = name.text.toString()
        if (profile.text.toString().trim() != prefs.profile) {
            prefs.profile = profile.text.toString()
            AtlasSession.syncNow()
        }
        var url = pcUrl.text.toString().trim()
        if (url.isNotEmpty() && !url.startsWith("http")) url = "http://$url"
        url = url.substringBefore("/#").substringBefore("#").trimEnd('/')
        // Adresse sans port (ex : http://100.101.102.103) : on ajoute celui d'Atlas
        if (url.isNotEmpty() && !Regex("^https?://[^/]+:\\d+$").matches(url)) url = "$url:8765"
        prefs.pcUrl = url
        // Si l'utilisateur a collé l'adresse complète du PC (avec #code=...), on récupère le code
        val codeFromUrl = pcUrl.text.toString().substringAfter("#code=", "")
        val newCode = pcCode.text.toString().ifBlank { codeFromUrl }.trim()
        if (newCode != prefs.pcCode) prefs.pcSession = ""  // nouveau code : nouvelle liaison
        prefs.pcCode = newCode

        val wantWake = wake.isChecked
        prefs.wakeWordEnabled = wantWake
        AtlasWidgets.refreshAll(this)
        if (wantWake) {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                askPermissions(); Toast.makeText(this, "Autorise le micro, puis enregistre à nouveau.", Toast.LENGTH_LONG).show()
                return
            }
            WakeWordService.start(this)
        } else {
            WakeWordService.stop(this)
        }
        if (wantWake && Battery.saving(this))
            Toast.makeText(this, "Réglages enregistrés. Économie de batterie active : l'écoute du mot « Atlas » reprendra quand elle sera coupée.", Toast.LENGTH_LONG).show()
        else Toast.makeText(this, "Réglages enregistrés", Toast.LENGTH_SHORT).show()
        finish()
    }

    // --- Sensibilité et reconnaissance de la voix ---
    private fun voiceSection() {
        col.addView(TextView(this).apply {
            text = "Sensibilité"; setTextColor(TEXT); textSize = 15f; typeface = Typeface.DEFAULT_BOLD
            setPadding(0, dp(14), 0, dp(2))
        })
        val labels = listOf(
            "Faible : dis « Atlas » tout seul, puis attends le bip (recommandé)",
            "Normale : « Atlas, … » en une phrase",
            "Forte : réagit plus facilement (plus de fausses alertes)",
        )
        val group = android.widget.RadioGroup(this)
        labels.forEachIndexed { i, l ->
            group.addView(android.widget.RadioButton(this).apply {
                id = 1000 + i; text = l; setTextColor(TEXT); textSize = 14f
            })
        }
        group.check(1000 + prefs.wakeSensitivity.coerceIn(0, 2))
        group.setOnCheckedChangeListener { _, id -> prefs.wakeSensitivity = id - 1000 }
        col.addView(group)

        col.addView(TextView(this).apply {
            text = "Reconnaître uniquement ma voix"; setTextColor(TEXT); textSize = 15f; typeface = Typeface.DEFAULT_BOLD
            setPadding(0, dp(14), 0, dp(2))
        })
        val hasPrint = prefs.voiceprint.isNotEmpty()
        val match = Switch(this).apply {
            text = "Ne réagir qu'à ma voix"; setTextColor(TEXT)
            isChecked = prefs.voiceMatch && hasPrint; isEnabled = hasPrint
            setPadding(0, dp(6), 0, dp(6))
            setOnCheckedChangeListener { _, on -> prefs.voiceMatch = on }
        }
        col.addView(match)
        note(if (hasPrint) "Ta voix est enregistrée." else "Enregistre d'abord ta voix : tu diras 5 fois « Atlas ».")
        button(if (hasPrint) "Réenregistrer ma voix" else "Enregistrer ma voix") { enrollVoice() }
        prefs.lastVoiceScore.takeIf { it.isNotBlank() }?.let { note("Dernière détection : $it") }
        note("Comme pour Google, ce n'est pas infaillible : une voix très proche de la tienne peut passer, " +
            "et s'il te refuse trop souvent, réenregistre ta voix dans un endroit calme.")
    }

    private fun enrollVoice() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            askPermissions(); return
        }
        if (!prefs.wakeWordEnabled) {
            prefs.wakeWordEnabled = true
            wake.isChecked = true
        }
        val dialog = android.app.AlertDialog.Builder(this)
            .setTitle("Enregistrer ma voix")
            .setMessage("Préparation de l'écoute… (la 1re fois, un petit téléchargement)")
            .setNegativeButton("Annuler") { _, _ -> WakeWordService.cancelEnroll() }
            .setCancelable(false)
            .create()
        WakeWordService.enrollListener = { n, msg ->
            runOnUiThread {
                if (n < 0 || n >= WakeWordService.ENROLL_COUNT) {
                    dialog.setMessage(msg)
                    dialog.getButton(android.app.AlertDialog.BUTTON_NEGATIVE)?.text = "OK"
                    if (n >= WakeWordService.ENROLL_COUNT) WakeWordService.enrollListener = null
                } else {
                    dialog.setMessage("$msg\n\n" + "●".repeat(n) + "○".repeat(WakeWordService.ENROLL_COUNT - n) +
                        "   ($n/${WakeWordService.ENROLL_COUNT})")
                }
            }
        }
        dialog.setOnDismissListener {
            WakeWordService.enrollListener = null
            if (prefs.voiceprint.isNotEmpty()) recreate()     // pour afficher « voix enregistrée »
        }
        dialog.show()
        WakeWordService.requestEnroll(this)
    }

    private fun askPermissions() {
        val perms = mutableListOf(
            Manifest.permission.RECORD_AUDIO, Manifest.permission.READ_CONTACTS,
            Manifest.permission.CALL_PHONE, Manifest.permission.SEND_SMS,
        )
        if (Build.VERSION.SDK_INT >= 33) perms += Manifest.permission.POST_NOTIFICATIONS
        requestPermissions(perms.toTypedArray(), 2)
    }

    private fun askBatteryExemption() {
        val pm = getSystemService(PowerManager::class.java)
        if (pm.isIgnoringBatteryOptimizations(packageName)) {
            Toast.makeText(this, "C'est déjà fait.", Toast.LENGTH_SHORT).show(); return
        }
        open(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
    }

    private fun open(vararg intents: Intent) {
        for (i in intents) {
            try { startActivity(i); return } catch (_: ActivityNotFoundException) {}
        }
        startActivity(Intent(Settings.ACTION_SETTINGS))
    }

    // --- petits morceaux d'interface ---
    private fun title(t: String) = col.addView(TextView(this).apply {
        text = t; setTextColor(CYAN); textSize = 22f; typeface = Typeface.DEFAULT_BOLD
    })

    private fun section(t: String) = col.addView(TextView(this).apply {
        text = t; setTextColor(TEXT); textSize = 17f; typeface = Typeface.DEFAULT_BOLD
        setPadding(0, dp(24), 0, dp(4))
    })

    private fun note(t: String) = col.addView(TextView(this).apply {
        text = t; setTextColor(MUTED); textSize = 13f; setPadding(0, dp(2), 0, dp(6))
    })

    private fun field(hint: String, value: String, secret: Boolean = false): EditText {
        val e = EditText(this).apply {
            this.hint = hint; setText(value); setHintTextColor(MUTED); setTextColor(TEXT)
            isSingleLine = true
            inputType = if (secret) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            background = GradientDrawable().apply {
                setColor(PANEL); cornerRadius = dp(10).toFloat(); setStroke(dp(1), Color.parseColor("#3338BDF8"))
            }
            setPadding(dp(12), dp(12), dp(12), dp(12))
        }
        col.addView(e, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(6) })
        return e
    }

    private fun button(label: String, onClick: () -> Unit) = col.addView(Button(this).apply {
        text = label; setTextColor(TEXT); isAllCaps = false
        background = GradientDrawable().apply {
            setColor(PANEL); cornerRadius = dp(10).toFloat(); setStroke(dp(1), OK)
        }
        setOnClickListener { onClick() }
    }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(6) })
}
