package com.atlas.assistant

import android.content.Context
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Dépenses de l'API Claude faites par le téléphone (estimation, en dollars), par mois.
 * Les totaux du mois sont envoyés au PC à la synchronisation.
 */
class Spend(context: Context) {
    private val sp = context.getSharedPreferences("atlas_spend", Context.MODE_PRIVATE)

    data class Month(val key: String, val usd: Double, val messages: Int, val byModel: Map<String, Double>)

    @Synchronized
    fun add(model: String, usd: Double, newMessage: Boolean) {
        val key = month()
        val o = JSONObject(sp.getString(key, "{}")!!)
        o.put("usd", o.optDouble("usd", 0.0) + usd)
        if (newMessage) o.put("messages", o.optInt("messages") + 1)
        val by = o.optJSONObject("models") ?: JSONObject()
        by.put(model, by.optDouble(model, 0.0) + usd)
        o.put("models", by)
        sp.edit().putString(key, o.toString()).apply()
    }

    fun get(key: String = month()): Month {
        val o = JSONObject(sp.getString(key, "{}")!!)
        val by = o.optJSONObject("models") ?: JSONObject()
        return Month(key, o.optDouble("usd", 0.0), o.optInt("messages"),
            by.keys().asSequence().associateWith { by.optDouble(it, 0.0) })
    }

    fun previous(): Month {
        val (y, m) = month().split("-").map { it.toInt() }
        return get(if (m == 1) "${y - 1}-12" else "%d-%02d".format(y, m - 1))
    }

    companion object {
        fun month(): String = SimpleDateFormat("yyyy-MM", Locale.ROOT).format(Date())
        fun usd(x: Double): String = when {
            x > 0 && x < 0.01 -> "< 0,01 $"
            else -> String.format(Locale.FRANCE, "%.2f $", x)
        }
    }
}
