package atlas.core

import com.anthropic.client.AnthropicClient
import com.anthropic.client.okhttp.AnthropicOkHttpClient
import com.anthropic.core.JsonValue
import com.anthropic.errors.AnthropicIoException
import com.anthropic.errors.AnthropicServiceException
import com.anthropic.errors.UnauthorizedException
import com.anthropic.models.beta.AnthropicBeta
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
    private val model: String = "claude-opus-5-5",
    private val effort: BetaOutputConfig.Effort = BetaOutputConfig.Effort.LOW,
    callerOverride: ClaudeCaller? = null,
) {
    private val history = mutableListOf<BetaMessageParam>()
    private var pending: Pending? = null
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
        pending = null
    }

    /**
     * Reprend une ancienne conversation (textes seulement) : true = message
     * de l'utilisateur, false = réponse d'Atlas.
     */
    @Synchronized
    fun restore(turns: List<Pair<Boolean, String>>) {
        history.clear()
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
        }
    }

    @Synchronized
    fun ask(text: String): Reply {
        if (apiKey().isBlank()) {
            return Reply("Il me manque ta clé API Claude. Ajoute-la dans les réglages d'Atlas.", error = true)
        }
        if (pending != null) resolvePending(approved = false)
        history += BetaMessageParam.ofUser(text)
        return loop(mutableListOf())
    }

    @Synchronized
    fun confirm(id: String, approved: Boolean): Reply {
        if (pending?.id != id) return Reply("Cette demande de confirmation a expiré.")
        val actions = resolvePending(approved)
        return loop(actions)
    }

    // ------------------------------------------------------------------ //

    private fun loop(actions: MutableList<String>): Reply {
        try {
            repeat(MAX_ROUNDS) {
                val response = caller.call(buildParams())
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
            return Reply("Claude a renvoyé une erreur (${e.statusCode()}). Réessaie dans un instant.", actions, error = true)
        } catch (e: Exception) {
            // N'importe quelle autre erreur : on l'affiche au lieu de faire planter l'appli
            dropDanglingTurn()
            return Reply("Oups, une erreur inattendue : ${e.javaClass.simpleName} ${e.message.orEmpty()}".trim(),
                actions, error = true)
        }
    }

    /** Après une erreur réseau, on ne garde pas un tour d'outils à moitié fini. */
    private fun dropDanglingTurn() {
        while (history.isNotEmpty() && !isPlainUserText(history.last())) history.removeAt(history.lastIndex)
    }

    private fun isPlainUserText(m: BetaMessageParam): Boolean =
        m.user().map { u -> u.content().isString() }.orElse(false)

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
        val b = MessageCreateParams.builder()
            .model(model)
            .maxTokens(16000L)
            .system(systemPrompt())
            .messages(history.toList())
            .outputConfig(BetaOutputConfig.builder().effort(effort).build())
            .cacheControl(BetaCacheControlEphemeral.builder().build())
            // Si Claude refuse une demande, l'API réessaie avec un autre modèle
            .addBeta(AnthropicBeta.SERVER_SIDE_FALLBACK_2026_07_01)
            .fallbacksDefault()
            .addTool(BetaWebSearchTool20260318.builder().maxUses(3L).build())
        tools.forEach { b.addTool(it.toBetaTool()) }
        return b.build()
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
        private const val REFUSED =
            "L'utilisateur a refusé cette action. Ne la refais pas sans qu'il le redemande."
    }
}
