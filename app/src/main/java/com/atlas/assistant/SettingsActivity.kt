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
    private lateinit var name: EditText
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

        section("1. Cerveau (Claude)")
        note("Crée une clé sur platform.claude.com, rubrique API Keys, puis colle-la ici.")
        apiKey = field("Clé API Claude (sk-ant-…)", prefs.apiKey, secret = true)
        name = field("Ton prénom", prefs.userName)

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

        section("5. Relier ton PC (facultatif)")
        note("Adresse affichée dans la fenêtre d'Atlas sur le PC (même Wi-Fi). Pour qu'Atlas te " +
            "reconnaisse comme son créateur : sur le PC, clique sur ta photo > « Lier un appareil » " +
            "et tape ici le code à 6 chiffres.")
        pcUrl = field("Adresse du PC, ex : http://192.168.1.20:8765", prefs.pcUrl)
        pcCode = field("Code de liaison (6 chiffres)", prefs.pcCode)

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
        prefs.userName = name.text.toString()
        var url = pcUrl.text.toString().trim()
        if (url.isNotEmpty() && !url.startsWith("http")) url = "http://$url"
        prefs.pcUrl = url.substringBefore("/#")
        // Si l'utilisateur a collé l'adresse complète du PC (avec #code=...), on récupère le code
        val codeFromUrl = pcUrl.text.toString().substringAfter("#code=", "")
        val newCode = pcCode.text.toString().ifBlank { codeFromUrl }.trim()
        if (newCode != prefs.pcCode) prefs.pcSession = ""  // nouveau code : nouvelle liaison
        prefs.pcCode = newCode

        val wantWake = wake.isChecked
        prefs.wakeWordEnabled = wantWake
        if (wantWake) {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                askPermissions(); Toast.makeText(this, "Autorise le micro, puis enregistre à nouveau.", Toast.LENGTH_LONG).show()
                return
            }
            WakeWordService.start(this)
        } else {
            WakeWordService.stop(this)
        }
        Toast.makeText(this, "Réglages enregistrés", Toast.LENGTH_SHORT).show()
        finish()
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
            Toast.makeText(this, "C'est déjà fait 👍", Toast.LENGTH_SHORT).show(); return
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
