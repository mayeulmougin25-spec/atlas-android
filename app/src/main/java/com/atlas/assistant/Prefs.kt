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
    /** Profil Deezer public (lien ou numéro) : pour lancer ses playlists à la voix. */
    var deezerProfile: String
        get() = sp.getString("deezer_profile", "")!!.trim()
        set(v) = sp.edit().putString("deezer_profile", v.trim()).apply()

    var mistralKey: String
        get() = sp.getString("mistral_key", "")!!.trim()
        set(v) = sp.edit().putString("mistral_key", v.trim()).apply()

    /** Questions simples envoyées aux modèles gratuits du PC (Claude pour le reste). */
    var freeFirst: Boolean
        get() = sp.getBoolean("free_first", true)
        set(v) = sp.edit().putBoolean("free_first", v).apply()

    /** Modèle d'IA choisi dans l'appli : auto, opus, haiku, local (qwen2.5 du PC) ou mistral (PC). */
    var aiModel: String
        get() = sp.getString("ai_model", "auto")!!
        set(v) = sp.edit().putString("ai_model", v).apply()

    /** Économie de batterie : off, on ou auto (voir Battery). */
    var batteryMode: String
        get() = sp.getString("battery_mode", "off")!!
        set(v) = sp.edit().putString("battery_mode", v).apply()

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
        set(v) = sp.edit().putString("memory", JSONArray(v).toString())
            .putLong("memory_updated", System.currentTimeMillis()).apply()

    /** Date de la dernière modification de la mémoire (pour la synchronisation avec le PC). */
    val memoryUpdated: Long get() = sp.getLong("memory_updated", 0)

    fun setMemoryFromPc(facts: List<String>, updated: Long) =
        sp.edit().putString("memory", JSONArray(facts).toString()).putLong("memory_updated", updated).apply()

    /** Fiche « À propos de moi » : ce que l'utilisateur veut qu'Atlas sache de lui (prioritaire). */
    var profile: String
        get() = sp.getString("profile", "")!!
        set(v) = sp.edit().putString("profile", v.trim()).putLong("profile_updated", System.currentTimeMillis()).apply()

    val profileUpdated: Long get() = sp.getLong("profile_updated", 0)

    fun setProfileFromPc(text: String, updated: Long) =
        sp.edit().putString("profile", text).putLong("profile_updated", updated).apply()

    /** Bloc à mettre dans le prompt système (vide si la fiche est vide). */
    fun profileBlock(): String = profile.trim().takeIf { it.isNotEmpty() }?.let {
        "\n\nFICHE PROFIL — écrite par l'utilisateur lui-même, à garder en tête en priorité " +
            "(elle prime sur la mémoire si elles se contredisent). Tu la connais déjà : ne demande jamais " +
            "qu'on te la redonne, et si on te demande qui il est ou ce que tu sais de lui, réponds avec :\n\"\"\"\n$it\n\"\"\"\n"
    }.orEmpty()

    /** Conversations supprimées sur le téléphone, pas encore signalées au PC (id -> date). */
    var deletedIds: Map<String, Long>
        get() = runCatching {
            val o = org.json.JSONObject(sp.getString("deleted_ids", "{}")!!)
            o.keys().asSequence().associateWith { o.getLong(it) }
        }.getOrDefault(emptyMap())
        set(v) = sp.edit().putString("deleted_ids", org.json.JSONObject(v as Map<*, *>).toString()).apply()
}
