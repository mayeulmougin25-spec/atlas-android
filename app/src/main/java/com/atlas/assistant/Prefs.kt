package com.atlas.assistant

import android.content.Context
import org.json.JSONArray

/** Réglages et mémoire d'Atlas, enregistrés sur le téléphone. */
class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("atlas", Context.MODE_PRIVATE)

    var apiKey: String
        get() = sp.getString("api_key", "")!!.trim()
        set(v) = sp.edit().putString("api_key", v.trim()).apply()

    /** Clé Mistral (gratuite) : cerveau de secours quand Claude ne répond pas. */
    var mistralKey: String
        get() = sp.getString("mistral_key", "")!!.trim()
        set(v) = sp.edit().putString("mistral_key", v.trim()).apply()

    /** Questions simples envoyées aux modèles gratuits du PC (Claude pour le reste). */
    var freeFirst: Boolean
        get() = sp.getBoolean("free_first", true)
        set(v) = sp.edit().putBoolean("free_first", v).apply()

    var userName: String
        get() = sp.getString("user_name", "")!!.trim()
        set(v) = sp.edit().putString("user_name", v.trim()).apply()

    /** Adresse d'Atlas sur le PC, ex : http://192.168.1.20:8765 */
    var pcUrl: String
        get() = sp.getString("pc_url", "")!!.trim().trimEnd('/')
        set(v) = sp.edit().putString("pc_url", v.trim()).apply()

    var pcCode: String
        get() = sp.getString("pc_code", "")!!.trim()
        set(v) = sp.edit().putString("pc_code", v.trim()).apply()

    /** Jeton donné par le PC après la liaison (administrateur). */
    var pcSession: String
        get() = sp.getString("pc_session", "")!!
        set(v) = sp.edit().putString("pc_session", v).apply()

    var wakeWordEnabled: Boolean
        get() = sp.getBoolean("wake_word", false)
        set(v) = sp.edit().putBoolean("wake_word", v).apply()

    /** Quand on appelle Atlas : petite fenêtre par-dessus l'appli en cours (comme Google). */
    var compactAssist: Boolean
        get() = sp.getBoolean("compact_assist", true)
        set(v) = sp.edit().putBoolean("compact_assist", v).apply()

    /** Sensibilité du mot « Atlas » : 0 = faible (défaut), 1 = normale, 2 = forte. */
    var wakeSensitivity: Int
        get() = sp.getInt("wake_sensitivity", 0)
        set(v) = sp.edit().putInt("wake_sensitivity", v).apply()

    /** Ne réagir qu'à la voix enregistrée. */
    var voiceMatch: Boolean
        get() = sp.getBoolean("voice_match", false)
        set(v) = sp.edit().putBoolean("voice_match", v).apply()

    /** Empreintes de la voix (5 enregistrements de « Atlas »). */
    var voiceprint: List<DoubleArray>
        get() {
            val arr = JSONArray(sp.getString("voiceprint", "[]"))
            return List(arr.length()) { i -> arr.getJSONArray(i).let { v -> DoubleArray(v.length()) { v.getDouble(it) } } }
        }
        set(v) = sp.edit().putString("voiceprint", JSONArray(v.map { JSONArray(it.toList()) }).toString()).apply()

    /** Ressemblance moyenne entre tes propres enregistrements (sert à régler le seuil). */
    var voiceRef: Float
        get() = sp.getFloat("voice_ref", 0f)
        set(v) = sp.edit().putFloat("voice_ref", v).apply()

    /** Dernière détection : ressemblance avec ta voix et seuil (pour régler). */
    var lastVoiceScore: String
        get() = sp.getString("last_voice_score", "")!!
        set(v) = sp.edit().putString("last_voice_score", v).apply()

    var memory: List<String>
        get() {
            val arr = JSONArray(sp.getString("memory", "[]"))
            return List(arr.length()) { arr.getString(it) }
        }
        set(v) = sp.edit().putString("memory", JSONArray(v).toString()).apply()
}
