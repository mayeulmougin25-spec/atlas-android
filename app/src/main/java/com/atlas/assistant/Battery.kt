package com.atlas.assistant

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.PowerManager

/**
 * Mode économie de batterie d'Atlas.
 *  - « off » : Atlas fonctionne normalement ;
 *  - « on »  : toujours en économie ;
 *  - « auto » : en économie quand l'économiseur d'Android est actif,
 *               ou sous [LOW] % de batterie hors charge.
 * En économie : pas d'écoute permanente du mot « Atlas » (le micro tourne en continu,
 * c'est ce qui use le plus), pas d'animation d'écriture, widgets moins souvent rafraîchis.
 */
object Battery {
    const val LOW = 20

    fun mode(ctx: Context): String = Prefs(ctx).batteryMode

    /** Niveau (0–100) et branchement, lus sans s'abonner (diffusion « collante »). */
    fun level(ctx: Context): Pair<Int, Boolean> {
        val i = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return 100 to false
        val lvl = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val scale = i.getIntExtra(BatteryManager.EXTRA_SCALE, 100).coerceAtLeast(1)
        val plugged = i.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0
        return (if (lvl < 0) 100 else lvl * 100 / scale) to plugged
    }

    fun saving(ctx: Context): Boolean = when (mode(ctx)) {
        "on" -> true
        "auto" -> {
            val pm = ctx.getSystemService(PowerManager::class.java)
            val (lvl, plugged) = level(ctx)
            pm?.isPowerSaveMode == true || (!plugged && lvl <= LOW)
        }
        else -> false
    }
}
