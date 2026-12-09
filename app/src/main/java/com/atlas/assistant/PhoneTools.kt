package com.atlas.assistant

import android.Manifest
import android.app.SearchManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.telephony.SmsManager
import android.view.KeyEvent
import atlas.core.AtlasTool
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.text.Normalizer
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Les capacités d'Atlas sur le téléphone. Pour en ajouter une, ajoute un
 * AtlasTool(...) dans la liste : Claude le découvrira tout seul.
 */
class PhoneTools(private val ctx: Context, private val prefs: Prefs) {

    /** Reçoit les images créées par le PC (adresse à afficher dans la conversation). */
    var imageSink: ((String) -> Unit)? = null

    private fun str(type: String = "string", desc: String? = null, enum: List<String>? = null) =
        buildMap<String, Any> {
            put("type", type)
            desc?.let { put("description", it) }
            enum?.let { put("enum", it) }
        }

    fun all(): List<AtlasTool> = listOf(
        // ---------------- Infos ----------------
        AtlasTool("get_datetime", "Date et heure actuelles.") {
            SimpleDateFormat("EEEE d MMMM yyyy, HH:mm", Locale.FRANCE).format(Date())
        },
        AtlasTool("battery_status", "Niveau de batterie du téléphone et s'il est en charge.") {
            val bm = ctx.getSystemService(BatteryManager::class.java)
            val level = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
            "Batterie à $level %" + if (bm.isCharging) ", en charge." else "."
        },

        // ---------------- Alarmes et minuteurs ----------------
        AtlasTool(
            "set_alarm", "Crée une alarme dans l'application Horloge.",
            mapOf("hour" to str("integer", "0-23"), "minute" to str("integer", "0-59"),
                "label" to str(desc = "Nom de l'alarme (facultatif)")),
            listOf("hour", "minute"),
        ) { a ->
            val i = Intent(AlarmClock.ACTION_SET_ALARM)
                .putExtra(AlarmClock.EXTRA_HOUR, a.int("hour"))
                .putExtra(AlarmClock.EXTRA_MINUTES, a.int("minute"))
                .putExtra(AlarmClock.EXTRA_SKIP_UI, true)
            a.str("label")?.let { i.putExtra(AlarmClock.EXTRA_MESSAGE, it) }
            launch(i)
            "Alarme réglée à %02dh%02d.".format(a.int("hour"), a.int("minute"))
        },
        AtlasTool(
            "set_timer", "Lance un minuteur.",
            mapOf("seconds" to str("integer", "Durée en secondes"), "label" to str()),
            listOf("seconds"),
        ) { a ->
            val i = Intent(AlarmClock.ACTION_SET_TIMER)
                .putExtra(AlarmClock.EXTRA_LENGTH, a.int("seconds"))
                .putExtra(AlarmClock.EXTRA_SKIP_UI, true)
            a.str("label")?.let { i.putExtra(AlarmClock.EXTRA_MESSAGE, it) }
            launch(i)
            "Minuteur lancé pour ${a.int("seconds")} secondes."
        },
        AtlasTool("show_alarms", "Ouvre la liste des alarmes.") {
            launch(Intent(AlarmClock.ACTION_SHOW_ALARMS)); "Liste des alarmes ouverte."
        },

        // ---------------- Appels et SMS (avec confirmation) ----------------
        AtlasTool(
            "call", "Appelle un contact (nom) ou un numéro.",
            mapOf("contact" to str(desc = "Nom du contact ou numéro")), listOf("contact"),
            sensitive = true,
        ) { a ->
            need(Manifest.permission.CALL_PHONE, "passer des appels")
            val (name, number) = findContact(a.str("contact")!!)
            launch(Intent(Intent.ACTION_CALL, Uri.parse("tel:" + Uri.encode(number))))
            "Appel de $name ($number) en cours."
        },
        AtlasTool(
            "send_sms", "Envoie un SMS à un contact (nom) ou un numéro.",
            mapOf("contact" to str(), "message" to str()), listOf("contact", "message"),
            sensitive = true,
        ) { a ->
            need(Manifest.permission.SEND_SMS, "envoyer des SMS")
            val (name, number) = findContact(a.str("contact")!!)
            val sms = if (Build.VERSION.SDK_INT >= 31) ctx.getSystemService(SmsManager::class.java)
            else @Suppress("DEPRECATION") SmsManager.getDefault()
            sms.sendMultipartTextMessage(number, null, sms.divideMessage(a.str("message")), null, null)
            "SMS envoyé à $name."
        },
        AtlasTool(
            "find_contact", "Cherche le numéro d'un contact.",
            mapOf("name" to str()), listOf("name"),
        ) { a -> val (n, num) = findContact(a.str("name")!!); "$n : $num" },

        // ---------------- Applis et réglages ----------------
        AtlasTool(
            "open_app", "Ouvre une application installée (WhatsApp, Instagram, Deezer, appareil photo...).",
            mapOf("name" to str()), listOf("name"),
        ) { a -> openApp(a.str("name")!!) },
        AtlasTool(
            "flashlight", "Allume ou éteint la lampe torche.",
            mapOf("on" to str("boolean")), listOf("on"),
        ) { a ->
            val cm = ctx.getSystemService(CameraManager::class.java)
            val id = cm.cameraIdList.first {
                cm.getCameraCharacteristics(it).get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            }
            cm.setTorchMode(id, a["on"] == true)
            if (a["on"] == true) "Lampe allumée." else "Lampe éteinte."
        },
        AtlasTool(
            "volume", "Règle le volume multimédia : up, down, mute, unmute, ou set avec level 0-100.",
            mapOf("action" to str(enum = listOf("up", "down", "mute", "unmute", "set")),
                "level" to str("integer", "0-100, pour set")),
            listOf("action"),
        ) { a ->
            val am = ctx.getSystemService(AudioManager::class.java)
            val s = AudioManager.STREAM_MUSIC
            when (a.str("action")) {
                "up" -> am.adjustStreamVolume(s, AudioManager.ADJUST_RAISE, AudioManager.FLAG_SHOW_UI)
                "down" -> am.adjustStreamVolume(s, AudioManager.ADJUST_LOWER, AudioManager.FLAG_SHOW_UI)
                "mute" -> am.adjustStreamVolume(s, AudioManager.ADJUST_MUTE, AudioManager.FLAG_SHOW_UI)
                "unmute" -> am.adjustStreamVolume(s, AudioManager.ADJUST_UNMUTE, AudioManager.FLAG_SHOW_UI)
                "set" -> am.setStreamVolume(s, am.getStreamMaxVolume(s) * a.int("level").coerceIn(0, 100) / 100,
                    AudioManager.FLAG_SHOW_UI)
            }
            "Volume : ${a.str("action")}."
        },
        AtlasTool(
            "open_settings", "Ouvre un écran de réglages du téléphone.",
            mapOf("section" to str(enum = listOf("wifi", "bluetooth", "internet", "volume", "display",
                "battery", "location", "general"))),
            listOf("section"),
        ) { a -> openSettings(a.str("section")!!) },

        // ---------------- Navigation et musique ----------------
        AtlasTool(
            "navigate", "Lance le GPS (Google Maps) vers une destination.",
            mapOf("destination" to str(), "mode" to str(enum = listOf("driving", "walking", "bicycling", "transit"))),
            listOf("destination"),
        ) { a -> navigate(a.str("destination")!!, a.str("mode") ?: "driving") },
        AtlasTool(
            "play_music", "Joue de la musique. Par défaut sur Deezer (l'appli de musique de l'utilisateur). " +
                "kind : track (une chanson), album, artist (un artiste), playlist, flow (« mon Flow », la radio perso Deezer). " +
                "query : titre et/ou artiste (ex : « Get Lucky Daft Punk »). app : seulement si l'utilisateur demande une autre appli.",
            mapOf("query" to str(), "kind" to str(enum = listOf("track", "album", "artist", "playlist", "flow")),
                "app" to str(enum = listOf("deezer", "spotify", "youtube_music"))),
            listOf("query"),
        ) { a -> playMusic(a.str("query")!!, a.str("app") ?: "deezer", a.str("kind") ?: "track") },
        AtlasTool(
            "my_deezer_playlists", "Liste les playlists Deezer de l'utilisateur (son profil public).",
            emptyMap(), emptyList(),
        ) { _ -> myPlaylists() },
        AtlasTool(
            "play_my_playlist", "Lance une des playlists Deezer de l'utilisateur (« ma playlist Sport », " +
                "« mes coups de cœur »). name : le nom dit par l'utilisateur.",
            mapOf("name" to str()), listOf("name"),
        ) { a -> playMyPlaylist(a.str("name")!!) },
        AtlasTool(
            "media_control", "Contrôle la lecture en cours : play_pause, next, previous.",
            mapOf("action" to str(enum = listOf("play_pause", "next", "previous"))), listOf("action"),
        ) { a ->
            val code = when (a.str("action")) {
                "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
                "previous" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
                else -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            }
            val am = ctx.getSystemService(AudioManager::class.java)
            am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
            am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
            "Fait."
        },
        AtlasTool(
            "open_website", "Ouvre une page web ou une recherche Google dans le navigateur.",
            mapOf("url_or_search" to str()), listOf("url_or_search"),
        ) { a ->
            val q = a.str("url_or_search")!!
            val url = if (q.startsWith("http")) q
            else if (!q.contains(' ') && q.contains('.')) "https://$q"
            else "https://www.google.com/search?q=" + Uri.encode(q)
            launch(Intent(Intent.ACTION_VIEW, Uri.parse(url))); "Page ouverte."
        },

        // ---------------- Mémoire ----------------
        AtlasTool(
            "remember", "Mémorise durablement une info sur l'utilisateur (prénom, préférences, proches...).",
            mapOf("fact" to str()), listOf("fact"),
        ) { a -> prefs.memory = prefs.memory + a.str("fact")!!; "C'est noté." },
        AtlasTool(
            "forget", "Oublie les souvenirs qui contiennent ce mot-clé.",
            mapOf("keyword" to str()), listOf("keyword"),
        ) { a ->
            val k = a.str("keyword")!!.lowercase()
            val before = prefs.memory
            prefs.memory = before.filterNot { it.lowercase().contains(k) }
            "${before.size - prefs.memory.size} souvenir(s) oublié(s)."
        },

        // ---------------- Le PC ----------------
        AtlasTool(
            "pc_atlas_power",
            "Allume ou éteint Atlas sur le PC Windows (le PC lui-même doit être allumé), ou vérifie son état. " +
                "Inutile avant ask_pc : ask_pc lance Atlas sur le PC tout seul si besoin.",
            mapOf("action" to str(enum = listOf("allumer", "eteindre", "etat"))), listOf("action"),
        ) { a ->
            when (a.str("action")) {
                "allumer" -> startPcAtlas()
                "eteindre" -> stopPcAtlas()
                else -> pcState().description
            }
        },
        AtlasTool(
            "ask_pc",
            "Transmet une demande à Atlas sur le PC Windows de l'utilisateur (ouvrir une appli sur " +
                "le PC, musique du PC, fichiers, éteindre le PC, CRÉER UNE IMAGE / un dessin, Gmail, " +
                "Agenda, Drive...). Les images créées par le PC s'affichent automatiquement sur le " +
                "téléphone et vont dans la Galerie. Écris la demande en français.",
            mapOf("request" to str()), listOf("request"),
        ) { a -> askPc("/api/chat", JSONObject().put("text", a.str("request"))) },
        AtlasTool(
            "pc_confirm", "Valide ou refuse une action que le PC a demandé à confirmer.",
            mapOf("confirm_id" to str(), "approved" to str("boolean")), listOf("confirm_id", "approved"),
            sensitive = true,
        ) { a ->
            askPc("/api/confirm", JSONObject().put("id", a.str("confirm_id")).put("approved", a["approved"] == true))
        },
    )

    // ===================================================================== //

    private fun Map<String, Any?>.str(k: String) = this[k]?.toString()?.takeIf { it.isNotBlank() }
    private fun Map<String, Any?>.int(k: String) = (this[k] as? Number)?.toInt() ?: this[k].toString().toDouble().toInt()

    private fun launch(i: Intent) {
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        ctx.startActivity(i)
    }

    private fun need(permission: String, what: String) {
        if (ctx.checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED) {
            throw IllegalStateException("Atlas n'a pas l'autorisation de $what. Ouvre les réglages d'Atlas.")
        }
    }

    private fun normalize(s: String) = Normalizer.normalize(s.lowercase().trim(), Normalizer.Form.NFD)
        .replace(Regex("\\p{M}"), "")

    private fun findContact(query: String): Pair<String, String> {
        val digits = query.filter { it.isDigit() || it == '+' }
        if (digits.length >= 6 && digits.length >= query.count { !it.isWhitespace() } - 2) return query to digits
        need(Manifest.permission.READ_CONTACTS, "lire tes contacts")
        val found = mutableListOf<Pair<String, String>>()
        ctx.contentResolver.query(
            ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
            arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER),
            null, null, null,
        )?.use { c ->
            while (c.moveToNext()) found += (c.getString(0) ?: "") to (c.getString(1) ?: "")
        }
        val target = normalize(query)
        val best = found.firstOrNull { normalize(it.first) == target }
            ?: found.firstOrNull { normalize(it.first).startsWith(target) }
            ?: found.firstOrNull { normalize(it.first).split(" ").any { w -> w == target } }
            ?: found.firstOrNull { normalize(it.first).contains(target) }
            ?: throw IllegalStateException("Je ne trouve pas « $query » dans tes contacts.")
        return best
    }

    private fun openApp(name: String): String {
        val pm = ctx.packageManager
        val apps = pm.queryIntentActivities(
            Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0,
        ).map { it.loadLabel(pm).toString() to it.activityInfo.packageName }
        val target = normalize(name)
        val match = apps.firstOrNull { normalize(it.first) == target }
            ?: apps.firstOrNull { normalize(it.first).startsWith(target) }
            ?: apps.firstOrNull { normalize(it.first).contains(target) }
            ?: return "Je ne trouve pas d'application « $name » sur ce téléphone."
        val intent = pm.getLaunchIntentForPackage(match.second) ?: return "Impossible d'ouvrir ${match.first}."
        launch(intent)
        return "${match.first} ouvert."
    }

    private fun openSettings(section: String): String {
        val action = when (section) {
            "wifi" -> if (Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_WIFI else Settings.ACTION_WIFI_SETTINGS
            "internet" -> if (Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_INTERNET_CONNECTIVITY else Settings.ACTION_WIRELESS_SETTINGS
            "volume" -> if (Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_VOLUME else Settings.ACTION_SOUND_SETTINGS
            "bluetooth" -> Settings.ACTION_BLUETOOTH_SETTINGS
            "display" -> Settings.ACTION_DISPLAY_SETTINGS
            "battery" -> Settings.ACTION_BATTERY_SAVER_SETTINGS
            "location" -> Settings.ACTION_LOCATION_SOURCE_SETTINGS
            else -> Settings.ACTION_SETTINGS
        }
        launch(Intent(action))
        return "Réglages « $section » ouverts."
    }

    private fun navigate(destination: String, mode: String): String {
        val d = Uri.encode(destination)
        val intent = if (mode == "transit") {
            Intent(Intent.ACTION_VIEW, Uri.parse("https://www.google.com/maps/dir/?api=1&destination=$d&travelmode=transit"))
        } else {
            val m = mapOf("driving" to "d", "walking" to "w", "bicycling" to "b")[mode] ?: "d"
            Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=$d&mode=$m"))
                .setPackage("com.google.android.apps.maps")
        }
        try {
            launch(intent)
        } catch (e: ActivityNotFoundException) {
            launch(Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=$d")))
        }
        return "Itinéraire vers $destination lancé."
    }

    // ------------------------------------------------------------------ //
    //  Deezer : catalogue public (sans compte) + ouverture de l'appli Deezer
    // ------------------------------------------------------------------ //
    private val DEEZER = "deezer.android.app"

    private data class DeezerHit(val type: String, val id: Long, val label: String)

    /** Cherche dans le catalogue public de Deezer (api.deezer.com, sans connexion). */
    private fun deezerSearch(query: String, kind: String): DeezerHit? = runCatching {
        val type = when (kind) { "album" -> "album"; "artist" -> "artist"; "playlist" -> "playlist"; else -> "track" }
        val path = if (type == "track") "search" else "search/$type"
        val conn = URL("https://api.deezer.com/$path?limit=1&q=" + Uri.encode(query)).openConnection() as HttpURLConnection
        conn.connectTimeout = 6000; conn.readTimeout = 6000
        val json = JSONObject(conn.inputStream.bufferedReader().use { it.readText() })
        val o = json.optJSONArray("data")?.optJSONObject(0) ?: return null
        val label = when (type) {
            "track" -> "« ${o.optString("title")} » de ${o.optJSONObject("artist")?.optString("name").orEmpty()}"
            "album" -> "l'album « ${o.optString("title")} » de ${o.optJSONObject("artist")?.optString("name").orEmpty()}"
            "artist" -> o.optString("name")
            else -> "la playlist « ${o.optString("title")} »"
        }
        DeezerHit(type, o.getLong("id"), label)
    }.getOrNull()

    // --- Les playlists de l'utilisateur (profil Deezer public) ---
    private data class Playlist(val id: Long, val title: String, val tracks: Int, val loved: Boolean)
    private var playlistsCache: Pair<Long, List<Playlist>>? = null
    private var profileCache: Pair<String, String>? = null      // (texte des réglages, numéro)

    private fun httpGet(url: String): String {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 8000; conn.readTimeout = 8000
        conn.setRequestProperty("User-Agent", "Mozilla/5.0 (Android) Atlas")
        conn.instanceFollowRedirects = true
        return conn.inputStream.bufferedReader().use { it.readText() }.also { conn.disconnect() }
    }

    /** Lien ou numéro de profil (réglages) -> numéro du profil Deezer. */
    private fun deezerUserId(): String {
        val raw = prefs.deezerProfile
        if (raw.isBlank()) throw IllegalStateException(
            "Ton profil Deezer n'est pas enregistré : ouvre les réglages d'Atlas, rubrique Musique, et colle le lien de ton profil.")
        profileCache?.let { if (it.first == raw) return it.second }
        val re = Regex("profile/(\\d+)")
        var id = re.find(raw)?.groupValues?.get(1) ?: Regex("^\\d{3,}$").find(raw)?.value
        if (id == null && (raw.startsWith("http") || raw.startsWith("link.deezer"))) {
            // Lien court de partage : on suit la redirection
            val url = if (raw.startsWith("http")) raw else "https://$raw"
            id = runCatching {
                val conn = URL(url).openConnection() as HttpURLConnection
                conn.instanceFollowRedirects = true
                conn.setRequestProperty("User-Agent", "Mozilla/5.0 (Android) Atlas")
                conn.connectTimeout = 8000; conn.readTimeout = 8000
                val body = conn.inputStream.bufferedReader().use { it.readText().take(200000) }
                re.find(conn.url.toString())?.groupValues?.get(1) ?: re.find(body)?.groupValues?.get(1)
            }.getOrNull()
        }
        id ?: throw IllegalStateException("Je ne trouve pas de numéro de profil dans le lien Deezer des réglages.")
        profileCache = raw to id
        return id
    }

    private fun playlists(): List<Playlist> {
        val uid = deezerUserId()
        playlistsCache?.let { if (System.currentTimeMillis() - it.first < 300_000 && profileCache?.second == uid) return it.second }
        val out = mutableListOf<Playlist>()
        var url: String? = "https://api.deezer.com/user/$uid/playlists?limit=100"
        while (url != null && out.size < 500) {
            val json = JSONObject(httpGet(url))
            if (json.has("error")) throw IllegalStateException("Deezer refuse de montrer tes playlists : vérifie que ton profil est public.")
            val arr = json.optJSONArray("data") ?: JSONArray()
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                out += Playlist(o.getLong("id"), o.optString("title"), o.optInt("nb_tracks"), o.optBoolean("is_loved_track"))
            }
            url = json.optString("next").ifBlank { null }
        }
        playlistsCache = System.currentTimeMillis() to out
        return out
    }

    private fun norm(t: String) = Normalizer.normalize(t, Normalizer.Form.NFD)
        .replace(Regex("\\p{M}+"), "").lowercase().replace(Regex("[^a-z0-9]+"), " ").trim()

    private fun similar(a: String, b: String): Double {          // ressemblance de 0 à 1 (bigrammes)
        fun grams(s: String) = s.windowed(2).toSet()
        val ga = grams(a); val gb = grams(b)
        if (ga.isEmpty() || gb.isEmpty()) return 0.0
        return 2.0 * (ga intersect gb).size / (ga.size + gb.size)
    }

    private fun findPlaylist(name: String, items: List<Playlist>): Playlist? {
        val q = norm(name).removePrefix("ma playlist ").removePrefix("playlist ").trim()
        if ("coup de coeur" in q || "coups de coeur" in q || "favori" in q || q == "mes likes" || q == "titres likes")
            return items.firstOrNull { it.loved }
        val qWords = q.split(" ").filter { it.length >= 3 }.toSet()
        return items.map { p ->
            val t = norm(p.title)
            val s = when {
                q == t -> 2.0
                q.isNotEmpty() && (t.contains(q) || q.contains(t)) -> 0.85
                (qWords intersect t.split(" ").toSet()).isNotEmpty() -> maxOf(similar(q, t), 0.6)
                else -> similar(q, t)
            }
            p to s
        }.maxByOrNull { it.second }?.takeIf { it.second >= 0.55 }?.first
    }

    private fun myPlaylists(): String {
        val items = playlists()
        if (items.isEmpty()) return "Ton profil Deezer n'a aucune playlist publique."
        return "Tes playlists Deezer (${items.size}) :\n" + items.take(60).joinToString("\n") {
            "- ${if (it.loved) "Coups de cœur" else it.title} (${it.tracks} titres)"
        }
    }

    private fun playMyPlaylist(name: String): String {
        val items = playlists()
        val p = findPlaylist(name, items)
            ?: return "Je ne trouve pas de playlist « $name ». Tes playlists : " + items.take(15).joinToString(", ") { it.title } + "."
        val titre = if (p.loved) "tes coups de cœur" else "ta playlist « ${p.title} »"
        if (installed(DEEZER)) {
            try {
                launch(Intent(Intent.ACTION_VIEW, Uri.parse("deezer://www.deezer.com/playlist/${p.id}?autoplay=true")).setPackage(DEEZER))
                return "Je lance $titre sur Deezer."
            } catch (_: ActivityNotFoundException) { }
        }
        launch(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.deezer.com/playlist/${p.id}?autoplay=true")))
        return "J'ouvre $titre sur Deezer."
    }

    private fun installed(pkg: String) = ctx.packageManager.getLaunchIntentForPackage(pkg) != null

    private fun playDeezer(query: String, kind: String): String {
        if (!installed(DEEZER)) {
            val hit = if (kind == "flow") null else deezerSearch(query, kind)
            launch(Intent(Intent.ACTION_VIEW, Uri.parse(
                hit?.let { "https://www.deezer.com/${it.type}/${it.id}" }
                    ?: ("https://www.deezer.com/search/" + Uri.encode(query)))))
            return "L'appli Deezer n'est pas installée : j'ouvre ${hit?.label ?: "« $query »"} dans le navigateur. " +
                "Installe Deezer depuis le Play Store pour que la musique se lance toute seule."
        }
        // 1) La méthode des assistants vocaux : Deezer cherche et lance la lecture lui-même
        val focus = when (kind) {
            "artist" -> MediaStore.Audio.Artists.ENTRY_CONTENT_TYPE
            "album" -> MediaStore.Audio.Albums.ENTRY_CONTENT_TYPE
            "playlist" -> "vnd.android.cursor.item/playlist"
            "flow" -> "vnd.android.cursor.item/*"
            else -> "vnd.android.cursor.item/audio"
        }
        val hit = if (kind == "flow") null else deezerSearch(query, kind)
        val voice = Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH)
            .setPackage(DEEZER)
            .putExtra(SearchManager.QUERY, if (kind == "flow") "Flow" else query)
            .putExtra(MediaStore.EXTRA_MEDIA_FOCUS, focus)
        if (kind == "artist") voice.putExtra(MediaStore.EXTRA_MEDIA_ARTIST, query)
        if (kind == "album") voice.putExtra(MediaStore.EXTRA_MEDIA_ALBUM, query)
        if (voice.resolveActivity(ctx.packageManager) != null) {
            runCatching { launch(voice) }.onSuccess {
                return if (kind == "flow") "Je lance ton Flow sur Deezer." else "Je lance ${hit?.label ?: "« $query »"} sur Deezer."
            }
        }
        // 2) Sinon : on ouvre directement la bonne page dans l'appli Deezer
        val link = when {
            kind == "flow" -> "deezer://www.deezer.com/"
            hit != null -> "deezer://www.deezer.com/${hit.type}/${hit.id}?autoplay=true"
            else -> "deezer://www.deezer.com/search/" + Uri.encode(query)
        }
        return try {
            launch(Intent(Intent.ACTION_VIEW, Uri.parse(link)).setPackage(DEEZER))
            when {
                kind == "flow" -> "J'ouvre Deezer : touche « Flow » pour lancer ta radio."
                hit != null -> "J'ouvre ${hit.label} sur Deezer."
                else -> "J'ouvre la recherche « $query » sur Deezer."
            }
        } catch (e: ActivityNotFoundException) {
            launch(ctx.packageManager.getLaunchIntentForPackage(DEEZER)!!)
            "J'ouvre Deezer."
        }
    }

    private fun playMusic(query: String, app: String, kind: String = "track"): String {
        if (app == "deezer") return playDeezer(query, kind)
        val intent = Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH)
            .putExtra(SearchManager.QUERY, query)
            .putExtra(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/*")
        when (app) {
            "spotify" -> intent.setPackage("com.spotify.music")
            "youtube_music" -> intent.setPackage("com.google.android.apps.youtube.music")
        }
        return try {
            launch(intent); "Je lance « $query »."
        } catch (e: ActivityNotFoundException) {
            launch(Intent(Intent.ACTION_VIEW,
                Uri.parse("https://music.youtube.com/search?q=" + Uri.encode(query))))
            "J'ouvre la recherche « $query » dans YouTube Music."
        }
    }

    /** Liaison avec le PC : le code à 6 chiffres est échangé contre un jeton administrateur. */
    /** Jeton de liaison avec le PC (appel réseau possible) ; null si le téléphone n'est pas lié. */
    fun pcSessionOrNull(): String? = runCatching { pcSession() }.getOrNull()

    private fun pcSession(): String? {
        if (prefs.pcSession.isNotBlank()) return prefs.pcSession
        if (!Regex("\\d{6}").matches(prefs.pcCode)) return null
        val conn = URL(prefs.pcUrl + "/api/pair").openConnection() as HttpURLConnection
        try {
            conn.requestMethod = "POST"; conn.connectTimeout = 4000; conn.readTimeout = 10000
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write(JSONObject().put("code", prefs.pcCode).toString().toByteArray()) }
            if (conn.responseCode != 200) return null
            val token = JSONObject(conn.inputStream.bufferedReader().readText()).optString("session")
            prefs.pcSession = token
            return token
        } finally {
            conn.disconnect()
        }
    }

    // ===================================================================== //
    //  Allumer / éteindre Atlas sur le PC (grâce au « veilleur » du PC)
    // ===================================================================== //
    enum class PcState(val description: String) {
        ON("Atlas est allumé sur le PC."),
        OFF("Le PC est allumé mais Atlas est éteint."),
        UNREACHABLE("Le PC ne répond pas : il est éteint ou en veille, ou Tailscale est coupé (sur le PC ou le téléphone)."),
        NOT_SET("L'adresse du PC n'est pas configurée dans les réglages d'Atlas."),
    }

    private fun veilleurUrl(): String {
        val u = Uri.parse(prefs.pcUrl)
        return "${u.scheme ?: "http"}://${u.host}:8766"
    }

    private fun httpCode(url: String, method: String = "GET", session: String? = null, timeout: Int = 2500): Int {
        val conn = URL(url).openConnection() as HttpURLConnection
        return try {
            conn.requestMethod = method; conn.connectTimeout = timeout; conn.readTimeout = 8000
            session?.let { conn.setRequestProperty("X-Atlas-Session", it) }
            if (method == "POST") { conn.doOutput = true; conn.outputStream.use { it.write("{}".toByteArray()) } }
            conn.responseCode
        } finally {
            conn.disconnect()
        }
    }

    /** État d'Atlas sur le PC (appel réseau : à faire en arrière-plan). */
    fun pcState(): PcState {
        if (prefs.pcUrl.isBlank()) return PcState.NOT_SET
        if (runCatching { httpCode(prefs.pcUrl + "/api/public") == 200 }.getOrDefault(false)) return PcState.ON
        val veilleur = runCatching {
            val conn = URL(veilleurUrl() + "/etat").openConnection() as HttpURLConnection
            try {
                conn.connectTimeout = 2500; conn.readTimeout = 4000
                JSONObject(conn.inputStream.bufferedReader().readText()).optBoolean("atlas")
            } finally { conn.disconnect() }
        }.getOrNull()
        return when (veilleur) {
            null -> PcState.UNREACHABLE
            true -> PcState.ON
            false -> PcState.OFF
        }
    }

    /** Lance Atlas sur le PC et attend qu'il soit prêt (jusqu'à 90 s). */
    fun startPcAtlas(): String {
        when (pcState()) {
            PcState.ON -> return "Atlas est déjà allumé sur le PC."
            PcState.NOT_SET -> return PcState.NOT_SET.description
            PcState.UNREACHABLE -> return PcState.UNREACHABLE.description +
                " (Si le PC est bien allumé : lance Atlas une fois sur le PC avec la dernière version, " +
                "ça installe ce qui permet de l'allumer depuis le téléphone.)"
            PcState.OFF -> {}
        }
        val session = prefs.pcSession
        if (session.isBlank()) return "Ce téléphone n'est pas encore lié au PC. Sur le PC : ta photo > « Lier un appareil », " +
            "puis tape le code dans les réglages d'Atlas."
        val code = runCatching { httpCode(veilleurUrl() + "/lancer", "POST", session) }.getOrDefault(-1)
        if (code == 401) return "Le PC ne reconnaît plus ce téléphone : refais la liaison (« Lier un appareil » sur le PC)."
        if (code != 200) return "Le PC n'a pas pu lancer Atlas (erreur $code)."
        val t0 = System.currentTimeMillis()
        while (System.currentTimeMillis() - t0 < 90_000) {
            Thread.sleep(2000)
            if (runCatching { httpCode(prefs.pcUrl + "/api/public") == 200 }.getOrDefault(false)) {
                return "Atlas est allumé sur le PC."
            }
        }
        return "Atlas met du temps à démarrer sur le PC. Réessaie dans une minute."
    }

    fun stopPcAtlas(): String {
        if (prefs.pcUrl.isBlank()) return PcState.NOT_SET.description
        val session = prefs.pcSession.ifBlank { return "Ce téléphone n'est pas lié au PC (administrateur seulement)." }
        return when (runCatching { httpCode(prefs.pcUrl + "/api/shutdown", "POST", session) }.getOrDefault(-1)) {
            200 -> "Atlas est éteint sur le PC. Le PC, lui, reste allumé."
            401, 403 -> "Le PC refuse : refais la liaison du téléphone (« Lier un appareil » sur le PC)."
            -1 -> "Atlas était déjà éteint sur le PC (ou le PC ne répond pas)."
            else -> "Le PC n'a pas pu éteindre Atlas."
        }
    }

    /** Demande au PC de se mettre à jour (même version que le téléphone). */
    fun requestPcUpdate(): String {
        if (prefs.pcUrl.isBlank() || prefs.pcSession.isBlank()) return "PC non lié."
        return when (runCatching { httpCode(prefs.pcUrl + "/api/update", "POST", prefs.pcSession, 4000) }.getOrDefault(-1)) {
            200 -> "Le PC se met à jour."
            -1 -> "Le PC n'est pas joignable : il se mettra à jour tout seul à son prochain démarrage."
            else -> "Le PC n'a pas pu lancer sa mise à jour."
        }
    }

    class PcError(message: String) : Exception(message)

    /** Appel simple à l'API d'Atlas sur le PC (projets, Atlas Code…). Renvoie le texte JSON. */
    fun pcApi(method: String, path: String, body: JSONObject? = null, readTimeout: Int = 30000): String {
        if (prefs.pcUrl.isBlank()) throw PcError("L'adresse du PC n'est pas configurée dans les réglages d'Atlas.")
        val session = pcSessionOrNull()
            ?: throw PcError("Ce téléphone n'est pas lié au PC : sur le PC, ta photo > « Lier un appareil », puis tape le code dans les réglages.")
        val conn = URL(prefs.pcUrl + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 5000
            conn.readTimeout = readTimeout
            conn.setRequestProperty("X-Atlas-Session", session)
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = conn.responseCode
            if (code == 401) { prefs.pcSession = ""; throw PcError("Le PC ne reconnaît plus ce téléphone : refais la liaison.") }
            if (code >= 400) {
                val err = conn.errorStream?.bufferedReader()?.readText().orEmpty()
                val detail = runCatching { JSONObject(err).optString("detail") }.getOrNull().orEmpty().ifBlank { err.take(160) }
                throw PcError("Le PC a refusé ($code) : $detail")
            }
            return conn.inputStream.bufferedReader().readText()
        } catch (e: PcError) {
            throw e
        } catch (e: java.net.SocketTimeoutException) {
            throw PcError("Le PC met trop de temps à répondre. Le travail continue peut-être sur le PC.")
        } catch (e: java.io.IOException) {
            throw PcError("Le PC ne répond pas : il est éteint, en veille, ou Tailscale est coupé.")
        } finally {
            conn.disconnect()
        }
    }

    data class FreeAnswer(val text: String, val engine: String)

    /** Question simple pour les modèles gratuits du PC. null si le PC ne répond pas
     *  (éteint, pas sur le même réseau...) : Claude prend alors le relais. */
    fun askPcFree(text: String, history: List<Pair<Boolean, String>>, voice: Boolean, engine: String = "auto"): FreeAnswer? {
        if (prefs.pcUrl.isBlank()) return null
        val session = runCatching { pcSession() }.getOrNull() ?: return null
        val hist = JSONArray()
        for ((mine, t) in history.takeLast(20)) hist.put(JSONArray().put(mine).put(t))
        val body = JSONObject().put("text", text).put("history", hist).put("voice", voice).put("engine", engine)
        val conn = URL(prefs.pcUrl + "/api/phone-chat").openConnection() as HttpURLConnection
        return try {
            conn.requestMethod = "POST"
            conn.connectTimeout = 1500          // PC éteint : on n'attend pas
            conn.readTimeout = 150000           // les modèles du PC peuvent être lents
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.setRequestProperty("X-Atlas-Session", session)
            conn.outputStream.use { it.write(body.toString().toByteArray()) }
            if (conn.responseCode != 200) return null
            val j = JSONObject(conn.inputStream.bufferedReader().readText())
            if (j.optBoolean("error") || j.has("confirm") || j.optString("text").isBlank()) return null
            FreeAnswer(j.optString("text"), j.optString("engine"))
        } catch (_: Exception) {
            null
        } finally {
            conn.disconnect()
        }
    }

    /** Secours : pose la question à Atlas sur le PC (qui a ses propres cerveaux, dont Ollama).
     *  Renvoie null si le PC n'a pas pu répondre. */
    fun askPcAsBackup(text: String): String? {
        if (prefs.pcUrl.isBlank()) return null
        val r = askPc("/api/chat", JSONObject().put("text", text))
        val marker = "Réponse du PC : "
        if (!r.contains(marker)) return null
        return r.substringAfter(marker).trim().ifEmpty { null }
    }

    /** Envoie une demande au PC ; si Atlas y est éteint, on l'allume d'abord. */
    private fun askPc(path: String, body: JSONObject): String {
        val first = askPcOnce(path, body)
        if (first !== PC_REFUSED) return first
        if (pcState() != PcState.OFF) return "Le PC ne répond pas (est-il allumé et sur le même Wi-Fi ?)."
        val started = startPcAtlas()
        if (!started.startsWith("Atlas est allumé")) return started
        val second = askPcOnce(path, body)
        return if (second === PC_REFUSED) "Le PC ne répond pas." else "(J'ai d'abord allumé Atlas sur le PC.) $second"
    }

    private val PC_REFUSED = String("refused".toCharArray())

    private fun askPcOnce(path: String, body: JSONObject): String {
        if (prefs.pcUrl.isBlank()) return "L'adresse du PC n'est pas configurée dans les réglages d'Atlas."
        val relink = "Le PC ne reconnaît pas ce téléphone. Sur le PC, clique sur ta photo > " +
            "« Lier un appareil », puis tape le nouveau code dans les réglages d'Atlas."
        try {
            val session = pcSession()
            val conn = URL(prefs.pcUrl + path).openConnection() as HttpURLConnection
            try {
                conn.requestMethod = "POST"
                conn.connectTimeout = 4000
                conn.readTimeout = 360000   // la 1re image peut prendre 3 minutes
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                if (session != null) conn.setRequestProperty("X-Atlas-Session", session)
                else conn.setRequestProperty("X-Atlas-Code", prefs.pcCode)  // simple code d'accès (invité)
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
                if (conn.responseCode == 401) {
                    prefs.pcSession = ""
                    return relink
                }
                if (conn.responseCode >= 400) {
                    val err = conn.errorStream?.bufferedReader()?.readText().orEmpty().take(200)
                    return "Le PC a renvoyé une erreur (${conn.responseCode}) : $err"
                }
                val json = JSONObject(conn.inputStream.bufferedReader().readText())
                val sb = StringBuilder("Réponse du PC : ").append(json.optString("text"))
                val files = json.optJSONArray("files")
                for (i in 0 until (files?.length() ?: 0)) {
                    val f = files!!.optJSONObject(i) ?: continue
                    val name = f.optString("name")
                    if (f.optString("kind") == "image" && session != null) {
                        val saved = runCatching { downloadImage(f.optString("url"), name, session) }.getOrNull()
                        sb.append(if (saved != null) "\nImage « $name » affichée sur le téléphone et enregistrée dans la Galerie (album Atlas)."
                                  else "\nImage « $name » créée sur le PC (impossible de la copier sur le téléphone).")
                    } else if (name.isNotBlank()) {
                        sb.append("\nFichier créé sur le PC : $name")
                    }
                }
                json.optJSONObject("confirm")?.let {
                    sb.append("\nLe PC demande confirmation pour : ").append(it.optString("description"))
                        .append(" (confirm_id = ").append(it.optString("id"))
                        .append("). Utilise pc_confirm si l'utilisateur est d'accord.")
                }
                return sb.toString()
            } finally {
                conn.disconnect()
            }
        } catch (e: java.net.ConnectException) {
            return PC_REFUSED     // PC allumé mais Atlas éteint : askPc va l'allumer
        } catch (e: java.net.SocketTimeoutException) {
            return "Le PC met trop de temps à répondre. La demande continue peut-être sur le PC."
        } catch (e: java.io.IOException) {
            return "Le PC ne répond pas (est-il allumé et sur le même Wi-Fi ?)."
        }
    }

    /** Copie une image du PC dans la Galerie (album « Atlas ») et l'affiche dans la conversation. */
    private fun downloadImage(path: String, name: String, session: String): String? {
        if (path.isBlank()) return null
        val sep = if (path.contains("?")) "&" else "?"
        val conn = URL(prefs.pcUrl + path + sep + "s=" + Uri.encode(session)).openConnection() as HttpURLConnection
        val bytes = try {
            conn.connectTimeout = 4000; conn.readTimeout = 30000
            if (conn.responseCode != 200) return null
            conn.inputStream.use { it.readBytes() }
        } finally {
            conn.disconnect()
        }
        val clean = name.ifBlank { "atlas_${System.currentTimeMillis()}.png" }
        val mime = if (clean.lowercase().endsWith(".jpg") || clean.lowercase().endsWith(".jpeg")) "image/jpeg" else "image/png"
        val where: String = if (Build.VERSION.SDK_INT >= 29) {
            val values = android.content.ContentValues().apply {
                put(MediaStore.Images.Media.DISPLAY_NAME, clean)
                put(MediaStore.Images.Media.MIME_TYPE, mime)
                put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/Atlas")
            }
            val uri = ctx.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return null
            ctx.contentResolver.openOutputStream(uri)?.use { it.write(bytes) } ?: return null
            uri.toString()
        } else {
            val dir = java.io.File(ctx.filesDir, "images").apply { mkdirs() }
            java.io.File(dir, clean).apply { writeBytes(bytes) }.absolutePath
        }
        imageSink?.invoke(where)
        return where
    }
}
