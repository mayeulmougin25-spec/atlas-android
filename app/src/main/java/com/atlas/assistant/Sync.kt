package com.atlas.assistant

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Synchronisation avec Atlas sur le PC (même compte = même historique et même mémoire).
 * Le PC sert de point central : le téléphone lui envoie ce qu'il a de plus récent
 * et récupère ce qui a changé sur le PC. Pour une même conversation, la version
 * la plus récente gagne.
 */
class Sync(private val prefs: Prefs, private val history: History, private val tools: PhoneTools,
           private val spend: Spend) {

    data class Result(val changed: Set<String>, val deleted: Set<String>, val memoryChanged: Boolean) {
        val any get() = changed.isNotEmpty() || deleted.isNotEmpty() || memoryChanged
    }

    /** Appel réseau : à lancer en arrière-plan. null si le PC n'est pas joignable. */
    fun run(): Result? {
        if (prefs.pcUrl.isBlank()) return null
        val session = tools.pcSessionOrNull() ?: return null
        val changed = mutableSetOf<String>()
        val deleted = mutableSetOf<String>()

        // 1) Suppressions faites sur le téléphone -> le PC
        val pendingDeletes = prefs.deletedIds.toMutableMap()
        for (id in pendingDeletes.keys.toList()) {
            if (request("DELETE", "/api/conversations/$id", session) != null) pendingDeletes.remove(id)
        }
        prefs.deletedIds = pendingDeletes

        val state = request("GET", "/api/sync/state", session) ?: return null

        // Dépenses de l'API Claude faites par le téléphone ce mois-ci -> le PC (compteur commun)
        runCatching {
            val m = spend.get()
            request("POST", "/api/depenses/telephone", session, JSONObject()
                .put("mois", m.key).put("usd", m.usd).put("messages", m.messages)
                .put("par_modele", JSONObject(m.byModel)))
        }
        val local = history.list().associateBy { it.id }

        // 2) Suppressions faites sur le PC -> le téléphone
        val tomb = state.optJSONObject("deleted") ?: JSONObject()
        for (id in tomb.keys()) {
            val c = local[id] ?: continue
            if (c.updated <= (tomb.getDouble(id) * 1000).toLong() + 1000) { history.delete(id); deleted += id }
        }

        // 3) Conversations plus récentes sur le PC -> le téléphone
        val items = state.optJSONArray("items") ?: JSONArray()
        val onPc = HashMap<String, Long>()
        for (i in 0 until items.length()) {
            val it = items.getJSONObject(i)
            val id = it.getString("id")
            val pcUpdated = (it.optDouble("updated", 0.0) * 1000).toLong()
            onPc[id] = pcUpdated
            val mine = local[id]
            if (id in deleted || pendingDeletes.containsKey(id)) continue
            if (mine == null || pcUpdated > mine.updated + 1500) {
                val conv = request("GET", "/api/sync/conversation/$id", session) ?: continue
                val entries = fromPc(conv.optJSONArray("messages") ?: JSONArray())
                if (entries.any { e -> e.fromUser }) {
                    history.save(id, entries, pcUpdated, conv.optString("title"))
                    changed += id
                }
            }
        }

        // 4) Conversations plus récentes sur le téléphone -> le PC
        for (c in history.list()) {
            if (c.id in changed) continue
            val pcUpdated = onPc[c.id]
            if (pcUpdated == null && tomb.has(c.id)) continue
            if (pcUpdated == null || c.updated > pcUpdated + 1500) {
                val body = JSONObject().put("id", c.id).put("title", c.title)
                    .put("updated", c.updated / 1000.0).put("messages", toPc(history.load(c.id)))
                request("PUT", "/api/sync/conversation", session, body)
            }
        }

        // 5) Mémoire d'Atlas (ce qu'il sait sur toi) : la plus récente gagne
        var memoryChanged = false
        request("POST", "/api/sync/memory", session, JSONObject()
            .put("facts", JSONArray(prefs.memory)).put("updated", prefs.memoryUpdated / 1000.0))?.let { r ->
            val pcUpdated = (r.optDouble("updated", 0.0) * 1000).toLong()
            if (pcUpdated > prefs.memoryUpdated + 1000) {
                val arr = r.optJSONArray("facts") ?: JSONArray()
                prefs.setMemoryFromPc(List(arr.length()) { arr.getString(it) }, pcUpdated)
                memoryChanged = true
            }
        }
        // 6) Fiche « À propos de moi » : la plus récente gagne
        request("POST", "/api/sync/profile", session, JSONObject()
            .put("text", prefs.profile).put("updated", prefs.profileUpdated / 1000.0))?.let { r ->
            val pcUpdated = (r.optDouble("updated", 0.0) * 1000).toLong()
            if (pcUpdated > prefs.profileUpdated + 1000) prefs.setProfileFromPc(r.optString("text", ""), pcUpdated)
        }
        return Result(changed, deleted, memoryChanged)
    }

    private fun toPc(entries: List<Entry>): JSONArray {
        val arr = JSONArray()
        for (e in entries) {
            if (e.extra != null) { runCatching { arr.put(JSONObject(e.extra)) }; continue }
            val o = JSONObject().put("role", if (e.fromUser) "user" else "assistant").put("text", e.text)
                .put("phone", JSONObject().put("u", e.fromUser).put("t", e.text).put("e", e.error)
                    .put("a", JSONArray(e.actions)).put("i", JSONArray(e.images)))
            if (e.error) o.put("error", true)
            if (e.actions.isNotEmpty()) o.put("actions", JSONArray(e.actions))
            if (e.fromUser && e.images.isNotEmpty()) o.put("phone_images", e.images.size)
            arr.put(o)
        }
        return arr
    }

    private fun fromPc(messages: JSONArray): List<Entry> = (0 until messages.length()).mapNotNull { i ->
        val m = messages.getJSONObject(i)
        val p = m.optJSONObject("phone")
        if (p != null) {
            Entry(fromUser = p.optBoolean("u"), text = p.optString("t"), error = p.optBoolean("e"),
                actions = p.optJSONArray("a").strings(), images = p.optJSONArray("i").strings(), answered = true)
        } else {
            val files = m.optJSONArray("files").names()
            val attached = m.optJSONArray("attachments").names()
            val text = buildString {
                append(m.optString("text"))
                if (attached.isNotEmpty()) append("\n(Envoyé sur le PC : ${attached.joinToString(", ")})")
                if (files.isNotEmpty()) append("\n(Créé sur le PC : ${files.joinToString(", ")})")
            }
            if (text.isBlank()) null
            else Entry(fromUser = m.optString("role") == "user", text = text, error = m.optBoolean("error"),
                actions = m.optJSONArray("actions").strings(), answered = true, extra = m.toString())
        }
    }

    private fun JSONArray?.strings(): List<String> = if (this == null) emptyList() else List(length()) { optString(it) }
    private fun JSONArray?.names(): List<String> =
        if (this == null) emptyList() else List(length()) { optJSONObject(it)?.optString("name").orEmpty() }.filter { it.isNotBlank() }

    private fun request(method: String, path: String, session: String, body: JSONObject? = null): JSONObject? {
        val conn = URL(prefs.pcUrl + path).openConnection() as HttpURLConnection
        return try {
            conn.requestMethod = method
            conn.connectTimeout = 2000; conn.readTimeout = 20000
            conn.setRequestProperty("X-Atlas-Session", session)
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            if (conn.responseCode !in 200..299) return null
            JSONObject(conn.inputStream.bufferedReader().readText().ifBlank { "{}" })
        } catch (_: Exception) {
            null
        } finally {
            conn.disconnect()
        }
    }
}
