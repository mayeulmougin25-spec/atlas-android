package atlas.core

import com.anthropic.client.AnthropicClient
import com.anthropic.client.okhttp.AnthropicOkHttpClient
import com.anthropic.core.JsonValue
import com.anthropic.errors.AnthropicIoException
import com.anthropic.errors.AnthropicServiceException
import com.anthropic.errors.UnauthorizedException
import com.anthropic.models.beta.AnthropicBeta
import com.anthropic.models.beta.messages.BetaBase64ImageSource
import com.anthropic.models.beta.messages.BetaBase64PdfSource
import com.anthropic.models.beta.messages.BetaCacheControlEphemeral
import com.anthropic.models.beta.messages.BetaContentBlockParam
import com.anthropic.models.beta.messages.BetaMessageParam
import com.anthropic.models.beta.messages.BetaOutputConfig
import com.anthropic.models.beta.messages.BetaStopReason
import com.anthropic.models.beta.messages.BetaTool
import com.anthropic.models.beta.messages.BetaToolResultBlockParam
import com.anthropic.models.beta.messages.BetaWebSearchTool20260318
import com.anthropic.models.beta.messages.MessageCreateParams
import java.util.UUID

/**
 * Une capacité d'Atlas sur le téléphone (régler une alarme, appeler...).
 * [params] : nom du paramètre -> schéma JSON (ex : mapOf("type" to "string")).
 * [sensitive] : Atlas demande confirmation avant d'exécuter.
 */
class AtlasTool(
    val name: String,
    val description: String,
    val params: Map<String, Map<String, Any>> = emptyMap(),
    val required: List<String> = emptyList(),
    val sensitive: Boolean = false,
    val run: (Map<String, Any?>) -> String,
)

/** Un fichier ou une photo envoyé à Atlas avec un message. */
sealed class Attachment(val name: String) {
    /** Photo en base64 (JPEG, PNG, WebP ou GIF). */
    class Image(name: String, val base64: String, val mediaType: String = "image/jpeg") : Attachment(name)
    /** Document PDF en base64 : Claude le lit directement (texte et images). */
    class Pdf(name: String, val base64: String) : Attachment(name)
    /** Fichier texte (ou texte extrait d'un document Word...). */
    class Text(name: String, val content: String) : Attachment(name)
}

data class ToolCall(val id: String, val name: String, val args: Map<String, Any?>)

private data class ToolOutcome(val call: ToolCall, val output: String, val isError: Boolean)

/** Ce que l'interface doit afficher / dire après un tour de conversation. */
data class Reply(
    val text: String,
    val actions: List<String> = emptyList(),
    /** Non nul : Atlas attend ton feu vert (id + description de l'action). */
    val confirmId: String? = null,
    val confirmDescription: String? = null,
    val error: Boolean = false,
)

/** Abstraction de l'appel réseau, pour pouvoir tester le cerveau sans internet. */
fun interface ClaudeCaller {
    fun call(params: MessageCreateParams): com.anthropic.models.beta.messages.BetaMessage
}

class AtlasBrain(
    private val apiKey: () -> String,
    private val tools: List<AtlasTool>,
    private val systemPrompt: () -> String,
    /** Modèle Claude à utiliser, relu à chaque question (choix fait dans l'appli). */
    private val model: () -> String = { "claude-opus-5-5" },
    private val effort: BetaOutputConfig.Effort = BetaOutputConfig.Effort.LOW,
    callerOverride: ClaudeCaller? = null,
    /** Appelé après chaque réponse de Claude : (modèle, coût estimé en dollars, nouveau message ?). */
    private val onCost: (String, Double, Boolean) -> Unit = { _, _, _ -> },
) {
    private val history = mutableListOf<BetaMessageParam>()
    /** La même conversation en texte seul : sert à la reconstruire si l'historique complet est refusé. */
    private val transcript = mutableListOf<Pair<Boolean, String>>()
    private var pending: Pending? = null
    /** Taille de l'historique au début du tour en cours (pour annuler proprement en cas d'erreur). */
    private var turnStart = 0
    private val toolsByName = tools.associateBy { it.name }
    private var client: AnthropicClient? = null
    private var clientKey: String? = null

    private class Pending(val id: String, val calls: List<ToolCall>)

    private val caller: ClaudeCaller = callerOverride ?: ClaudeCaller { params ->
        val key = apiKey()
        if (client == null || clientKey != key) {
            client = AnthropicOkHttpClient.builder().apiKey(key).build()
            clientKey = key
        }
        client!!.beta().messages().create(params)
    }

    @Synchronized
    fun reset() {
        history.clear()
        transcript.clear()
        pending = null
    }

    /**
     * Reprend une ancienne conversation (textes seulement) : true = message
     * de l'utilisateur, false = réponse d'Atlas.
     */
    @Synchronized
    fun restore(turns: List<Pair<Boolean, String>>) {
        history.clear()
        transcript.clear()
        pending = null
        val merged = mutableListOf<Pair<Boolean, String>>()
        for ((user, text) in turns) {
            if (text.isBlank()) continue
            if (merged.isEmpty() && !user) continue          // l'API commence toujours par l'utilisateur
            if (merged.isNotEmpty() && merged.last().first == user) {
                merged[merged.lastIndex] = user to (merged.last().second + "\n\n" + text)
            } else merged += user to text
        }
        if (merged.lastOrNull()?.first == true) merged.removeAt(merged.lastIndex)
        merged.takeLast(MAX_RESTORED).dropWhile { !it.first }.forEach { (user, text) ->
            history += if (user) BetaMessageParam.ofUser(text) else BetaMessageParam.ofAssistant(text)
            transcript += user to text
        }
    }

    @Synchronized
    fun ask(text: String, attachments: List<Attachment> = emptyList()): Reply {
        if (apiKey().isBlank()) {
            return Reply("Il me manque ta clé API Claude. Ajoute-la dans les réglages d'Atlas.", error = true)
        }
        if (pending != null) resolvePending(approved = false)
        turnStart = history.size
        val current = if (attachments.isEmpty()) BetaMessageParam.ofUser(text) else userMessage(text, attachments)
        history += current
        badRequest = false
        var reply = loop(mutableListOf())
        if (badRequest && turnStart > 0) {
            // Claude refuse l'historique complet (blocs d'outils ou de réflexion abîmés) :
            // on le reconstruit en texte seul, sans rien oublier de la conversation.
            val before = transcript.toList()
            restore(before)
            turnStart = history.size
            history += current
            badRequest = false
            reply = loop(mutableListOf())
        }
        if (badRequest && turnStart > 0) {
            // Toujours refusé : on repart du seul dernier message
            history.clear(); transcript.clear(); history += current; turnStart = 0
            badRequest = false
            val retry = loop(mutableListOf())
            reply = if (retry.error) retry
            else retry.copy(text = retry.text + "\n\n(J'ai dû oublier le début de la conversation à cause d'une erreur.)")
        }
        if (!reply.error) {
            transcript += true to text.ifBlank { "Regarde ce que je t'envoie." }
            transcript += false to reply.text
            while (transcript.size > MAX_RESTORED) transcript.removeAt(0)
        }
        return reply
    }

    private var badRequest = false

    /** Explication claire d'une erreur renvoyée par Claude. */
    private fun explain(e: AnthropicServiceException): String {
        val msg = runCatching { e.apiMessage().orElse(null) }.getOrNull() ?: e.message.orEmpty()
        val low = msg.lowercase()
        return when {
            "credit balance" in low || "billing" in low || "credit" in low ->
                "Ton crédit Claude est épuisé. Recharge-le sur platform.claude.com, rubrique Billing (Facturation), puis réessaie."
            e.statusCode() == 429 -> "Tu as atteint la limite de demandes de ta clé Claude. Réessaie dans une minute."
            e.statusCode() >= 500 -> "Les serveurs de Claude sont surchargés. Réessaie dans un instant."
            e.statusCode() == 403 -> "Ta clé Claude n'a pas le droit d'utiliser ce modèle."
            e.statusCode() == 404 -> "Le modèle Claude demandé est introuvable avec ta clé."
            else -> "Claude a renvoyé une erreur (${e.statusCode()}) : ${msg.take(240)}"
        }
    }

    private fun userMessage(text: String, attachments: List<Attachment>): BetaMessageParam {
        val blocks = mutableListOf<BetaContentBlockParam>()
        for (a in attachments) when (a) {
            is Attachment.Image -> blocks += BetaContentBlockParam.ofImage(
                BetaBase64ImageSource.builder().data(a.base64)
                    .mediaType(BetaBase64ImageSource.MediaType.of(a.mediaType)).build()
            )
            is Attachment.Pdf -> {
                blocks += BetaContentBlockParam.ofText("Document joint : ${a.name}")
                blocks += BetaContentBlockParam.ofDocument(BetaBase64PdfSource.builder().data(a.base64).build())
            }
            is Attachment.Text -> blocks += BetaContentBlockParam.ofText(
                "Fichier joint « ${a.name} » :\n" + a.content.take(MAX_TEXT_CHARS)
            )
        }
        blocks += BetaContentBlockParam.ofText(text.ifBlank { "Regarde ce que je t'envoie." })
        return BetaMessageParam.ofUserOfContentBlockParams(blocks)
    }

    @Synchronized
    fun confirm(id: String, approved: Boolean): Reply {
        if (pending?.id != id) return Reply("Cette demande de confirmation a expiré.")
        val actions = resolvePending(approved)
        val reply = loop(actions)
        if (!reply.error) transcript += false to reply.text
        return reply
    }

    // ------------------------------------------------------------------ //

    private fun loop(actions: MutableList<String>): Reply {
        try {
            repeat(MAX_ROUNDS) {
                val response = caller.call(buildParams())
                runCatching {
                    val m = response.model().asString()
                    onCost(m, Pricing.cost(m, response.usage()), it == 0)
                }
                val stop = response.stopReason().orElse(null)

                if (stop == BetaStopReason.REFUSAL) {
                    return Reply("Désolé, je ne peux pas t'aider pour ça.", actions)
                }
                // On renvoie la réponse complète (réflexion comprise) au tour suivant
                history += response.toParam()

                if (stop == BetaStopReason.PAUSE_TURN) return@repeat

                val text = response.content().mapNotNull { b -> b.text().orElse(null)?.text() }
                    .joinToString("").trim()
                if (stop != BetaStopReason.TOOL_USE) {
                    return Reply(text.ifEmpty { "C'est fait." }, actions)
                }

                val calls = response.content().mapNotNull { it.toolUse().orElse(null) }.map { tu ->
                    @Suppress("UNCHECKED_CAST")
                    val args = (tu._input().convert(Map::class.java) as? Map<String, Any?>) ?: emptyMap()
                    ToolCall(tu.id(), tu.name(), args)
                }
                if (calls.any { isSensitive(it.name) }) {
                    val p = Pending(UUID.randomUUID().toString(), calls)
                    pending = p
                    val desc = calls.filter { isSensitive(it.name) }.joinToString(" ; ") { describe(it) }
                    return Reply(
                        "J'ai besoin de ton feu vert avant d'agir : $desc",
                        actions, confirmId = p.id, confirmDescription = desc,
                    )
                }
                appendResults(calls.map { c -> actions += describe(c); runTool(c) })
            }
            return Reply("J'ai fait beaucoup d'actions d'affilée, je m'arrête là.", actions)
        } catch (e: UnauthorizedException) {
            dropDanglingTurn()
            return Reply("Ta clé API Claude est refusée. Vérifie-la dans les réglages.", actions, error = true)
        } catch (e: AnthropicIoException) {
            dropDanglingTurn()
            return Reply("Je n'arrive pas à joindre Claude. Vérifie ta connexion internet.", actions, error = true)
        } catch (e: AnthropicServiceException) {
            dropDanglingTurn()
            val text = explain(e)
            if (e.statusCode() == 400 && !text.startsWith("Ton crédit")) badRequest = true
            return Reply(text, actions, error = true)
        } catch (e: Exception) {
            // N'importe quelle autre erreur : on l'affiche au lieu de faire planter l'appli
            dropDanglingTurn()
            return Reply("Oups, une erreur inattendue : ${e.javaClass.simpleName} ${e.message.orEmpty()}".trim(),
                actions, error = true)
        }
    }

    /** Après une erreur réseau, on ne garde pas un tour d'outils à moitié fini. */
    private fun dropDanglingTurn() {
        // On garde le message de l'utilisateur, on retire le reste du tour inachevé
        while (history.size > turnStart + 1) history.removeAt(history.lastIndex)
    }

    private fun resolvePending(approved: Boolean): MutableList<String> {
        val p = pending ?: return mutableListOf()
        pending = null
        val actions = mutableListOf<String>()
        val results = p.calls.map { c ->
            if (isSensitive(c.name) && !approved) {
                actions += "refusé : ${describe(c)}"
                ToolOutcome(c, REFUSED, isError = true)
            } else {
                actions += describe(c)
                runTool(c)
            }
        }
        appendResults(results)
        return actions
    }

    private fun appendResults(results: List<ToolOutcome>) {
        history += BetaMessageParam.ofUserOfContentBlockParams(results.map { r ->
            BetaContentBlockParam.ofToolResult(
                BetaToolResultBlockParam.builder()
                    .toolUseId(r.call.id)
                    .content(r.output)
                    .isError(r.isError)
                    .build()
            )
        })
    }

    private fun runTool(c: ToolCall): ToolOutcome {
        val t = toolsByName[c.name]
            ?: return ToolOutcome(c, "L'outil « ${c.name} » n'existe pas.", isError = true)
        return try {
            ToolOutcome(c, t.run(c.args), isError = false)
        } catch (e: Exception) {
            ToolOutcome(c, "Erreur pendant « ${c.name} » : ${e.message}", isError = true)
        }
    }

    private fun isSensitive(name: String) = toolsByName[name]?.sensitive == true

    private fun describe(c: ToolCall): String =
        c.name + "(" + c.args.entries.joinToString(", ") { "${it.key} = ${it.value}" } + ")"

    private fun buildParams(): MessageCreateParams {
        val currentModel = model().ifBlank { "claude-opus-5-5" }
        val b = MessageCreateParams.builder()
            .model(currentModel)
            .maxTokens(16000L)
            .system(systemPrompt())
            // Claude Fable refuse les blocs de réflexion renvoyés si la conversation a changé
            // (l'heure du message système change à chaque minute) : on les retire pour lui.
            .messages(if (currentModel.contains("fable")) history.map(::withoutThinking) else history.toList())
            .outputConfig(BetaOutputConfig.builder().effort(effort).build())
            .cacheControl(BetaCacheControlEphemeral.builder().build())
            .addTool(BetaWebSearchTool20260318.builder().maxUses(3L).build())
        tools.forEach { b.addTool(it.toBetaTool()) }
        // Si Claude refuse une demande, l'API réessaie avec un autre modèle
        // (Haiku n'accepte pas cette option : seulement pour les grands modèles).
        if (!currentModel.contains("haiku")) b.addBeta(AnthropicBeta.SERVER_SIDE_FALLBACK_2026_07_01).fallbacksDefault()
        return b.build()
    }

    /** Le même message sans ses blocs de réflexion (texte et outils gardés). */
    private fun withoutThinking(m: BetaMessageParam): BetaMessageParam {
        val c = m.content().orElse(null) ?: return m
        if (!c.isContentBlockParams()) return m
        val all = c.asContentBlockParams()
        val kept = all.filterNot { it.isThinking() || it.isRedactedThinking() }
        if (kept.size == all.size) return m
        if (kept.isEmpty()) return BetaMessageParam.ofAssistant("…")
        return if (m.isUser()) BetaMessageParam.ofUserOfContentBlockParams(kept)
               else BetaMessageParam.ofAssistantOfContentBlockParams(kept)
    }

    private fun AtlasTool.toBetaTool(): BetaTool = BetaTool.builder()
        .name(name)
        .description(description)
        .inputSchema(
            BetaTool.InputSchema.builder()
                .properties(
                    BetaTool.InputSchema.Properties.builder()
                        .putAllAdditionalProperties(params.mapValues { JsonValue.from(it.value) })
                        .build()
                )
                .required(required)
                .build()
        )
        .build()

    companion object {
        private const val MAX_ROUNDS = 12
        private const val MAX_RESTORED = 40
        private const val MAX_TEXT_CHARS = 150_000
        private const val REFUSED =
            "L'utilisateur a refusé cette action. Ne la refais pas sans qu'il le redemande."
    }
}
