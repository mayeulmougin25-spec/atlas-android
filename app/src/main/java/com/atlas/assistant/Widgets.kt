package com.atlas.assistant

import android.app.Activity
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.widget.RemoteViews
import android.widget.Toast

/**
 * Les widgets d'Atlas pour l'écran d'accueil :
 *  - Atlas (1×1)            : le logo, on touche pour parler
 *  - Barre Atlas (4×1)      : « Demande à Atlas… » + micro + Live
 *  - Raccourcis (4×2)       : Parler, Écrire, Live, Projets
 *  - Dernière réponse (4×2) : ce qu'Atlas a répondu en dernier
 *  - Écoute « Atlas » (2×1) : interrupteur du mot d'activation
 */
object AtlasWidgets {
    const val EXTRA_ACTION = "widget_action"
    const val EXTRA_CONVERSATION = "conversation"

    private val providers = listOf(
        WidgetAtlas::class.java, WidgetBarre::class.java, WidgetRaccourcis::class.java,
        WidgetReponse::class.java, WidgetEcoute::class.java,
    )

    /** Met à jour tous les widgets posés sur l'écran d'accueil (ne fait rien s'il n'y en a pas). */
    fun refreshAll(ctx: Context) {
        val mgr = AppWidgetManager.getInstance(ctx) ?: return
        for (p in providers) {
            val ids = runCatching { mgr.getAppWidgetIds(ComponentName(ctx, p)) }.getOrNull() ?: continue
            if (ids.isNotEmpty()) update(ctx, mgr, ids, p)
        }
    }

    fun update(ctx: Context, mgr: AppWidgetManager, ids: IntArray, provider: Class<*>) {
        for (id in ids) {
            val views = when (provider) {
                WidgetAtlas::class.java -> atlas(ctx)
                WidgetBarre::class.java -> barre(ctx)
                WidgetRaccourcis::class.java -> raccourcis(ctx)
                WidgetReponse::class.java -> reponse(ctx)
                else -> ecoute(ctx)
            }
            runCatching { mgr.updateAppWidget(id, views) }
        }
    }

    /** Chaque bouton ouvre WidgetActionActivity avec son action (code différent = intention différente). */
    private fun action(ctx: Context, action: String, extra: String? = null): PendingIntent {
        val i = Intent(ctx, WidgetActionActivity::class.java)
            .putExtra(EXTRA_ACTION, action)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION)
            .setData(Uri.parse("atlas-widget://$action/${extra ?: ""}"))
        extra?.let { i.putExtra(EXTRA_CONVERSATION, it) }
        return PendingIntent.getActivity(ctx, action.hashCode(), i,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    private fun atlas(ctx: Context) = RemoteViews(ctx.packageName, R.layout.widget_atlas).apply {
        setOnClickPendingIntent(R.id.w_racine, action(ctx, "parler"))
    }

    private fun barre(ctx: Context) = RemoteViews(ctx.packageName, R.layout.widget_barre).apply {
        setOnClickPendingIntent(R.id.w_embleme, action(ctx, "parler"))
        setOnClickPendingIntent(R.id.w_ecrire, action(ctx, "ecrire"))
        setOnClickPendingIntent(R.id.w_live, action(ctx, "live"))
        setOnClickPendingIntent(R.id.w_parler, action(ctx, "parler"))
    }

    private fun etat(): String = runCatching { AtlasSession.state }.getOrNull()
        ?.takeIf { it != State.IDLE }?.label ?: ""

    private fun raccourcis(ctx: Context) = RemoteViews(ctx.packageName, R.layout.widget_raccourcis).apply {
        setOnClickPendingIntent(R.id.w_entete, action(ctx, "ouvrir"))
        setOnClickPendingIntent(R.id.w_parler, action(ctx, "parler"))
        setOnClickPendingIntent(R.id.w_ecrire, action(ctx, "ecrire"))
        setOnClickPendingIntent(R.id.w_live, action(ctx, "live"))
        setOnClickPendingIntent(R.id.w_projets, action(ctx, "projets"))
        setTextViewText(R.id.w_etat, etat())
    }

    private fun reponse(ctx: Context) = RemoteViews(ctx.packageName, R.layout.widget_reponse).apply {
        val sp = ctx.getSharedPreferences("atlas_widget", Context.MODE_PRIVATE)
        val question = sp.getString("question", "").orEmpty()
        val reponse = sp.getString("reponse", "").orEmpty()
        val conv = sp.getString("conversation", null)
        setTextViewText(R.id.w_question, if (question.isNotBlank()) "Toi : $question" else "")
        setTextViewText(R.id.w_reponse, reponse.ifBlank { "Touche le micro et pose ta question." })
        setTextViewText(R.id.w_etat, etat().ifEmpty { "En ligne" })
        setOnClickPendingIntent(R.id.w_racine, action(ctx, "conversation", conv))
        setOnClickPendingIntent(R.id.w_parler, action(ctx, "parler"))
    }

    private fun ecoute(ctx: Context) = RemoteViews(ctx.packageName, R.layout.widget_ecoute).apply {
        val on = runCatching { AtlasSession.prefs.wakeWordEnabled }.getOrDefault(false)
        setInt(R.id.w_racine, "setBackgroundResource", if (on) R.drawable.widget_pill_on else R.drawable.widget_pill)
        setInt(R.id.w_icone, "setBackgroundResource", if (on) R.drawable.widget_rond_cyan else R.drawable.widget_rond_sombre)
        setTextViewText(R.id.w_etat, if (on) "Écoute activée" else "Écoute coupée")
        setTextColor(R.id.w_etat, if (on) MainActivity.CYAN else MainActivity.MUTED)
        setOnClickPendingIntent(R.id.w_racine, action(ctx, "ecoute"))
    }

    /** Appelé quand la conversation change : on retient le dernier échange pour le widget. */
    fun onConversation(ctx: Context, entries: List<Entry>, conversationId: String) {
        val lastAtlas = entries.lastOrNull()?.takeIf { !it.fromUser && it.text.isNotBlank() } ?: return
        val lastUser = entries.lastOrNull { it.fromUser }
        ctx.getSharedPreferences("atlas_widget", Context.MODE_PRIVATE).edit()
            .putString("question", lastUser?.text?.replace('\n', ' ')?.take(200).orEmpty())
            .putString("reponse", lastAtlas.text.replace(Regex("[*#`_]+"), "").take(600))
            .putString("conversation", conversationId)
            .apply()
        refreshAll(ctx)
    }
}

abstract class AtlasWidgetProvider : AppWidgetProvider() {
    override fun onUpdate(context: Context, mgr: AppWidgetManager, ids: IntArray) =
        AtlasWidgets.update(context, mgr, ids, javaClass)
}

class WidgetAtlas : AtlasWidgetProvider()
class WidgetBarre : AtlasWidgetProvider()
class WidgetRaccourcis : AtlasWidgetProvider()
class WidgetReponse : AtlasWidgetProvider()
class WidgetEcoute : AtlasWidgetProvider()

/** Écran invisible qui reçoit les touches des widgets et ouvre le bon endroit d'Atlas. */
class WidgetActionActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val main = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        try {
            when (intent.getStringExtra(AtlasWidgets.EXTRA_ACTION)) {
                "parler" -> startActivity(AssistActivity.intent(this))
                "ecrire" -> startActivity(main.putExtra(AtlasWidgets.EXTRA_ACTION, "ecrire"))
                "live" -> {
                    AtlasSession.stopAll()
                    startActivity(Intent(this, LiveActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                }
                "projets" -> startActivity(Intent(this, ProjectsActivity::class.java).putExtra("kind", "chat")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                "conversation" -> startActivity(main.putExtra(AtlasWidgets.EXTRA_ACTION, "conversation")
                    .putExtra(AtlasWidgets.EXTRA_CONVERSATION, intent.getStringExtra(AtlasWidgets.EXTRA_CONVERSATION)))
                "ecoute" -> basculerEcoute()
                else -> startActivity(main)
            }
        } catch (e: Exception) {
            Toast.makeText(this, "Atlas n'a pas pu s'ouvrir : ${e.message}", Toast.LENGTH_LONG).show()
        }
        finish()
        overridePendingTransition(0, 0)
    }

    private fun basculerEcoute() {
        val prefs = AtlasSession.prefs
        if (!prefs.wakeWordEnabled &&
            checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            Toast.makeText(this, "Autorise d'abord le micro dans les réglages d'Atlas.", Toast.LENGTH_LONG).show()
            startActivity(Intent(this, SettingsActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return
        }
        prefs.wakeWordEnabled = !prefs.wakeWordEnabled
        if (prefs.wakeWordEnabled && Battery.saving(this)) {
            Toast.makeText(this, "Économie de batterie active : l'écoute du mot « Atlas » reprendra quand elle sera coupée.", Toast.LENGTH_LONG).show()
        } else if (prefs.wakeWordEnabled) {
            WakeWordService.start(this)
            Toast.makeText(this, "Dis « Atlas » quand tu veux.", Toast.LENGTH_SHORT).show()
        } else {
            WakeWordService.stop(this)
            Toast.makeText(this, "Écoute du mot « Atlas » coupée.", Toast.LENGTH_SHORT).show()
        }
        AtlasWidgets.refreshAll(this)
    }
}
