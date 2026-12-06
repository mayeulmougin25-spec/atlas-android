package com.atlas.assistant

import android.content.Context
import org.json.JSONArray

/** Réglages et mémoire d'Atlas, enregistrés sur le téléphone. */
class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("atlas", Context.MODE_PRIVATE)

    var apiKey: String
        get() = sp.getString("api_key", "")!!.trim()
        set(v) = sp.edit().putString("api_key", v.trim()).apply()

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

    var memory: List<String>
        get() {
            val arr = JSONArray(sp.getString("memory", "[]"))
            return List(arr.length()) { arr.getString(it) }
        }
        set(v) = sp.edit().putString("memory", JSONArray(v).toString()).apply()
}
