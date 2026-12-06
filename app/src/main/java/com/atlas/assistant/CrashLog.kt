package com.atlas.assistant

import android.content.Context
import android.os.Build
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Si Atlas plante, on note l'erreur dans un fichier. Au prochain lancement,
 * l'appli l'affiche : on peut ainsi savoir ce qui s'est passé et le corriger.
 */
object CrashLog {
    private fun file(ctx: Context) = File(ctx.filesDir, "dernier_plantage.txt")

    fun install(ctx: Context) {
        val app = ctx.applicationContext
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            try {
                val sw = StringWriter()
                error.printStackTrace(PrintWriter(sw))
                val version = runCatching {
                    app.packageManager.getPackageInfo(app.packageName, 0).versionName
                }.getOrNull()
                file(app).writeText(
                    "Atlas $version — Android ${Build.VERSION.RELEASE} (${Build.MODEL})\n" +
                        SimpleDateFormat("dd/MM/yyyy HH:mm", Locale.FRANCE).format(Date()) +
                        " — fil « ${thread.name} »\n\n" + sw.toString().take(6000)
                )
            } catch (_: Throwable) {
            }
            previous?.uncaughtException(thread, error)
        }
    }

    /** Le rapport du dernier plantage (une seule fois), ou null. */
    fun take(ctx: Context): String? {
        val f = file(ctx)
        if (!f.exists()) return null
        return runCatching { f.readText() }.getOrNull().also { f.delete() }
    }
}
