package com.atlas.assistant

import android.app.Activity
import android.app.AlertDialog
import android.app.DownloadManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import android.widget.Toast
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Mises à jour de l'appli : elle regarde sur GitHub s'il y a une nouvelle version
 * (publiée en même temps que celle du PC), la télécharge et lance l'installation.
 * Elle demande aussi au PC de se mettre à jour, pour que les deux restent synchronisés.
 */
object AppUpdater {
    private const val REPO = "mayeulmougin25-spec/atlas-android"
    private const val CHECK_EVERY = 3 * 3600_000L

    data class Release(val tag: String, val number: Int, val apkUrl: String, val notes: String)

    fun installedNumber(ctx: Context): Long = runCatching {
        val info = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else @Suppress("DEPRECATION") info.versionCode.toLong()
    }.getOrDefault(0L)

    fun installedName(ctx: Context): String =
        runCatching { ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName }.getOrNull() ?: "?"

    /** Appel réseau : à faire en arrière-plan. */
    fun latest(): Release? = runCatching {
        val conn = URL("https://api.github.com/repos/$REPO/releases/latest").openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = 8000; conn.readTimeout = 10000
            conn.setRequestProperty("Accept", "application/vnd.github+json")
            val j = JSONObject(conn.inputStream.bufferedReader().readText())
            val tag = j.optString("tag_name")
            val assets = j.optJSONArray("assets")
            val apk = (0 until (assets?.length() ?: 0)).map { assets!!.getJSONObject(it) }
                .firstOrNull { it.optString("name") == "Atlas.apk" }?.optString("browser_download_url") ?: return null
            Release(tag, tag.substringAfterLast('.').toIntOrNull() ?: 0, apk, j.optString("body"))
        } finally {
            conn.disconnect()
        }
    }.getOrNull()

    /** Vérification discrète à l'ouverture de l'appli (au plus toutes les 3 heures). */
    fun checkQuietly(activity: Activity) {
        val sp = activity.getSharedPreferences("atlas", Context.MODE_PRIVATE)
        val last = sp.getLong("update_check", 0)
        if (System.currentTimeMillis() - last < CHECK_EVERY) return
        sp.edit().putLong("update_check", System.currentTimeMillis()).apply()
        check(activity, quiet = true)
    }

    /** quiet = pas de message si l'appli est déjà à jour. */
    fun check(activity: Activity, quiet: Boolean) {
        Thread {
            val rel = latest()
            activity.runOnUiThread {
                if (activity.isFinishing) return@runOnUiThread
                when {
                    rel == null -> if (!quiet) Toast.makeText(activity, "Impossible de vérifier (internet ?).", Toast.LENGTH_LONG).show()
                    rel.number <= installedNumber(activity) ->
                        if (!quiet) Toast.makeText(activity, "Atlas est à jour (${rel.tag}).", Toast.LENGTH_LONG).show()
                    else -> AlertDialog.Builder(activity)
                        .setTitle("Mise à jour disponible")
                        .setMessage("Atlas ${rel.tag} est disponible (tu as la version ${installedName(activity)}).\n\n" +
                            "Le téléphone et le PC vont se mettre à jour ensemble.")
                        .setPositiveButton("Installer") { _, _ -> install(activity, rel) }
                        .setNegativeButton("Plus tard", null)
                        .show()
                }
            }
        }.start()
    }

    private fun install(activity: Activity, rel: Release) {
        // 1) On prévient le PC (s'il est joignable) : il se met à jour de son côté
        Thread { runCatching { AtlasSession.phoneTools.requestPcUpdate() } }.start()

        // 2) Android doit autoriser Atlas à installer des applis (une seule fois)
        if (Build.VERSION.SDK_INT >= 26 && !activity.packageManager.canRequestPackageInstalls()) {
            AlertDialog.Builder(activity)
                .setMessage("Une seule fois : autorise Atlas à installer ses mises à jour. " +
                    "Active « Autoriser depuis cette source », reviens, puis appuie encore sur Installer.")
                .setPositiveButton("Ouvrir le réglage") { _, _ ->
                    runCatching {
                        activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:${activity.packageName}")))
                    }
                }
                .setNegativeButton("Annuler", null).show()
            return
        }

        // 3) Téléchargement puis installation
        val dm = activity.getSystemService(DownloadManager::class.java)
        val id = dm.enqueue(DownloadManager.Request(Uri.parse(rel.apkUrl))
            .setTitle("Atlas ${rel.tag}")
            .setMimeType("application/vnd.android.package-archive")
            .setDestinationInExternalFilesDir(activity, Environment.DIRECTORY_DOWNLOADS, "Atlas-${rel.tag}.apk")
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE))
        Toast.makeText(activity, "Téléchargement de la mise à jour…", Toast.LENGTH_LONG).show()
        Thread {
            var ok = false
            for (i in 0 until 600) {                     // jusqu'à 10 minutes
                Thread.sleep(1000)
                val st = dm.query(DownloadManager.Query().setFilterById(id))?.use { c ->
                    if (c.moveToFirst()) c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)) else -1
                } ?: -1
                if (st == DownloadManager.STATUS_SUCCESSFUL) { ok = true; break }
                if (st == DownloadManager.STATUS_FAILED || st == -1) break
            }
            activity.runOnUiThread {
                if (!ok) {
                    Toast.makeText(activity, "Le téléchargement a échoué. Réessaie plus tard.", Toast.LENGTH_LONG).show()
                    return@runOnUiThread
                }
                val uri = dm.getUriForDownloadedFile(id)
                runCatching {
                    activity.startActivity(Intent(Intent.ACTION_VIEW)
                        .setDataAndType(uri, "application/vnd.android.package-archive")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
                }.onFailure {
                    Toast.makeText(activity, "Installation impossible : ${it.javaClass.simpleName}", Toast.LENGTH_LONG).show()
                }
            }
        }.start()
    }
}
