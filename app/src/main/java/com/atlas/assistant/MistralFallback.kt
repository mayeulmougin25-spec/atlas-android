package com.atlas.assistant

import atlas.core.Attachment
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Cerveau de secours gratuit : l'API de Mistral AI (offre « Experiment »).
 * Utilisé quand Claude ne répond pas (plus de crédit, panne...). Il répond en texte,
 * sans les actions du téléphone (SMS, appels...), qui restent réservées à Claude.
 */
object MistralFallback {
    private const val URL_CHAT = "https://api.mistral.ai/v1/chat/completions"
    const val MODEL = "mistral-small-latest"

    class Failure(message: String) : Exception(message)

    /** turns = conversation (true = toi), le dernier élément est ta demande actuelle. */
    fun ask(key: String, system: String, turns: List<Pair<Boolean, String>>, attachments: List<Attachment>): String {
        val messages = JSONArray().put(JSONObject().put("role", "system").put("content",
            system + "\n\nTu es en mode secours : tu ne peux pas agir sur le téléphone (SMS, appels, " +
                "alarmes...). Si on te le demande, explique que ce sera possible quand Claude sera de retour."))
        val history = turns.filter { it.second.isNotBlank() }.takeLast(20)
        history.forEachIndexed { i, (user, text) ->
            val role = if (user) "user" else "assistant"
            val last = i == history.lastIndex
            if (last && user && attachments.isNotEmpty()) {
                val parts = JSONArray()
                var extra = ""
                for (a in attachments) when (a) {
                    is Attachment.Image -> parts.put(JSONObject().put("type", "image_url")
                        .put("image_url", "data:${a.mediaType};base64,${a.base64}"))
                    is Attachment.Text -> extra += "\n\n<document nom=\"${a.name}\">\n${a.content.take(30_000)}\n</document>"
                    is Attachment.Pdf -> extra += "\n\n[PDF « ${a.name} » joint : je ne peux pas le lire en mode secours.]"
                }
                parts.put(0, JSONObject().put("type", "text").put("text", text + extra))
                messages.put(JSONObject().put("role", role).put("content", parts))
            } else messages.put(JSONObject().put("role", role).put("content", text))
        }
        val body = JSONObject().put("model", MODEL).put("messages", messages)

        val conn = URL(URL_CHAT).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = "POST"
            conn.connectTimeout = 8000; conn.readTimeout = 90000
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.setRequestProperty("Authorization", "Bearer $key")
            conn.outputStream.use { it.write(body.toString().toByteArray()) }
            val code = conn.responseCode
            if (code == 401) throw Failure("Mistral refuse la clé API : vérifie-la dans les réglages.")
            if (code == 402) throw Failure("ton compte Mistral n'a pas d'offre active : active l'offre gratuite « Experiment » sur console.mistral.ai.")
            if (code == 429) throw Failure("limite de l'offre gratuite de Mistral atteinte pour l'instant.")
            if (code >= 400) throw Failure("Mistral a renvoyé une erreur ($code).")
            val json = JSONObject(conn.inputStream.bufferedReader().readText())
            return json.getJSONArray("choices").getJSONObject(0).getJSONObject("message")
                .optString("content").trim().ifEmpty { "…" }
        } catch (e: Failure) {
            throw e
        } catch (e: java.io.IOException) {
            throw Failure("impossible de joindre Mistral (internet ?).")
        } finally {
            conn.disconnect()
        }
    }
}
