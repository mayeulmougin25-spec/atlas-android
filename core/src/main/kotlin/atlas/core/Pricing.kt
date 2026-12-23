package atlas.core

import com.anthropic.models.beta.messages.BetaUsage

/** Prix publics de l'API Claude (dollars par million de jetons) : pour estimer les dépenses. */
object Pricing {
    private val PRICES = listOf(
        "fable" to Triple(8.0, 40.0, 0.20),
        "mythos" to Triple(8.0, 40.0, 0.20),
        "opus-5-6" to Triple(4.0, 20.0, 0.20),
        "opus-5-5" to Triple(4.0, 20.0, 0.20),
        "opus" to Triple(5.0, 25.0, 0.50),
        "sonnet-4" to Triple(3.0, 15.0, 0.30),
        "sonnet" to Triple(2.0, 10.0, 0.10),
        "haiku-5" to Triple(0.10, 0.50, 0.01),
        "haiku" to Triple(1.0, 5.0, 0.10),
    )
    private const val WEB_SEARCH = 0.01
    private const val CACHE_WRITE = 1.25

    fun cost(model: String, u: BetaUsage): Double {
        val (inp, out, read) = PRICES.firstOrNull { model.lowercase().contains(it.first) }?.second
            ?: Triple(4.0, 20.0, 0.40)
        val tokens = u.inputTokens() * inp +
            u.cacheCreationInputTokens().orElse(0L) * inp * CACHE_WRITE +
            u.cacheReadInputTokens().orElse(0L) * read +
            u.outputTokens() * out
        val searches = u.serverToolUse().map { it.webSearchRequests() }.orElse(0L)
        return tokens / 1_000_000.0 + searches * WEB_SEARCH
    }
}
