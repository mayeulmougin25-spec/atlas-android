package com.atlas.assistant

/**
 * Qui répond ? Les questions simples partent vers les modèles gratuits du PC
 * (qwen2.5, puis Mistral) ; Claude, sur le téléphone, garde :
 *  - les demandes complexes (internet, code, documents, analyse...) ;
 *  - tout ce qui agit sur le téléphone (SMS, appels, alarmes, musique...),
 *    car seuls les outils du téléphone savent le faire.
 */
object Routing {
    private fun words(list: String) = Regex("(?<![\\p{L}\\p{N}])($list)(?![\\p{L}\\p{N}])", RegexOption.IGNORE_CASE)

    private val COMPLEX = words(
        "code|coder|programme|programmer|script|python|javascript|html|css|bug|débug\\p{L}*|algorithme" +
        "|excel|tableur|tableau|word|document|pdf|présentation|powerpoint|diaporama|rapport|dissertation" +
        "|rédige\\p{L}*|rédaction|lettre de motivation|cv|analyse\\p{L}*|compar\\p{L}+|en détail|détaillé\\p{L}*" +
        "|résume\\p{L}*|résumé|tradui\\p{L}+|traduction|e-?mails?|mails?|gmail|drive" +
        "|actualités?|news|météo|internet|web|en ligne|dernières? nouvelles|prix|combien coûte" +
        "|qui a gagné|score|bourse|claude|réfléchis|calcule\\p{L}*|équation\\p{L}*|maths?|mathématiques" +
        "|exercice\\p{L}*|devoirs?|plan de|stratégie")

    private val PHONE = words(
        "sms|textos?|messages?|écris à|envoie|appelle\\p{L}*|appel|téléphone|alarmes?|réveil\\p{L}*|minuteur|timer|chrono" +
        "|contacts?|numéro|lampe|torche|flash|wi-?fi|bluetooth|volume|muet|son|musique|chanson|joue|écouter|spotify|deezer|flow|playlist|album" +
        "|youtube|pause|suivant|précédent|ouvre|lance|réglages|paramètres|batterie|itinéraire|route|navigation|gps" +
        "|emmène|aller à|souviens|retiens|oublie|mémorise|rappel\\p{L}*|pc|ordinateur|allume|éteins|site|heure|date")

    /** true si la demande a besoin des outils du téléphone (SMS, appel, alarme, musique...). */
    fun needsPhone(text: String): Boolean = PHONE.containsMatchIn(text)

    /** true si un modèle gratuit du PC peut répondre. */
    fun freeCanAnswer(text: String, hasFiles: Boolean): Boolean =
        !hasFiles && text.isNotBlank() && text.length <= 500 && !COMPLEX.containsMatchIn(text) && !PHONE.containsMatchIn(text)
}
