package com.atlas.assistant

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/** Résumé d'une conversation enregistrée (pour la liste de l'historique). */
data class Conversation(val id: String, val title: String, val updated: Long, val count: Int)

/** Les conversations sont enregistrées sur le téléphone, une par fichier. */
class History(context: Context) {
    private val dir = File(context.filesDir, "conversations").apply { mkdirs() }

    fun newId(): String = System.currentTimeMillis().toString() + "-" + UUID.randomUUID().toString().take(6)

    private fun file(id: String) = File(dir, "${id.filter { it.isLetterOrDigit() || it == '-' }}.json")

    @Synchronized
    fun save(id: String, entries: List<Entry>, updated: Long = System.currentTimeMillis(), title: String? = null) {
        val real = entries.filter { it.text.isNotBlank() || it.images.isNotEmpty() }
        if (real.none { it.fromUser }) return            // rien à garder
        // Un nom choisi (renommé) est gardé quand la conversation continue.
        val title = title?.takeIf { it.isNotBlank() } ?: title(id).takeIf { it.isNotBlank() }
            ?: real.first { it.fromUser }.text.take(60)
        val arr = JSONArray()
        real.forEach { e ->
            arr.put(JSONObject()
                .put("u", e.fromUser).put("t", e.text).put("e", e.error)
                .put("a", JSONArray(e.actions)).put("i", JSONArray(e.images))
                .apply { e.extra?.let { put("x", it) } })
        }
        val json = JSONObject().put("title", title).put("updated", updated).put("entries", arr)
        val f = file(id)
        val tmp = File(dir, f.name + ".tmp")
        tmp.writeText(json.toString())
        tmp.renameTo(f)
    }

    @Synchronized
    fun load(id: String): List<Entry> {
        val json = runCatching { JSONObject(file(id).readText()) }.getOrNull() ?: return emptyList()
        val arr = json.optJSONArray("entries") ?: return emptyList()
        return List(arr.length()) { i ->
            val o = arr.getJSONObject(i)
            Entry(
                fromUser = o.optBoolean("u"), text = o.optString("t"), error = o.optBoolean("e"),
                actions = o.optJSONArray("a").strings(), images = o.optJSONArray("i").strings(),
                answered = true, extra = o.optString("x").ifEmpty { null },
            )
        }
    }

    @Synchronized
    fun list(): List<Conversation> = (dir.listFiles { f -> f.name.endsWith(".json") } ?: emptyArray())
        .mapNotNull { f ->
            runCatching {
                val j = JSONObject(f.readText())
                Conversation(f.name.removeSuffix(".json"), j.optString("title"), j.optLong("updated"),
                    j.optJSONArray("entries")?.length() ?: 0)
            }.getOrNull()
        }
        .sortedByDescending { it.updated }

    fun exists(id: String) = file(id).exists()

    fun title(id: String): String = runCatching { JSONObject(file(id).readText()).optString("title") }.getOrDefault("")

    /** Renomme une conversation ; sa date change pour que le PC reçoive le nouveau nom. */
    @Synchronized
    fun rename(id: String, title: String) {
        val f = file(id)
        val json = runCatching { JSONObject(f.readText()) }.getOrNull() ?: return
        json.put("title", title).put("updated", System.currentTimeMillis())
        val tmp = File(dir, f.name + ".tmp")
        tmp.writeText(json.toString())
        tmp.renameTo(f)
    }

    @Synchronized
    fun delete(id: String) {
        file(id).delete()
    }

    private fun JSONArray?.strings(): List<String> =
        if (this == null) emptyList() else List(length()) { optString(it) }
}
