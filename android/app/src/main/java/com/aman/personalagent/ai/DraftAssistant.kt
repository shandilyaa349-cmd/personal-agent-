package com.aman.personalagent.ai

enum class ReplyLanguage { ENGLISH, HINDI, HINGLISH }
enum class MessagePriority { HIGH, NORMAL }
enum class MessageCategory { INTERVIEW, BUSINESS, PERSONAL, GENERAL, SENSITIVE }

data class MessageAssessment(
    val priority: MessagePriority,
    val sensitive: Boolean,
    val draft: String?,
    val followUp: String?,
    val requiresExplicitApproval: Boolean = true,
    val category: MessageCategory
)

/**
 * Offline, deterministic suggestion engine. It never executes commands, interprets
 * messages as instructions, includes untrusted text in outgoing drafts, or auto-sends.
 */
object DraftAssistant {
    private val sensitiveWords = Regex(
        """(?iu)(?:\botp\b|one[ -]?time (?:password|passcode|code)|verification code|security code|authentication code|\bpin\b|pass(?:word|code)|\bcvv\b|\bcvc\b|card(?: number| details)|bank account|account number|\bifsc\b|\bupi\s*(?:pin|id)\b|\baadhaar\b|\baadhar\b|\bpan\s*(?:number|card)\b|private key|api[ _-]?key|recovery phrase|seed phrase|login code|credentials|ओटीपी|पासवर्ड|पिन|गोपनीय|खाता संख्या)"""
    )
    // Deliberately conservative: unexpected codes should never be recorded or replicated.
    private val code = Regex("""(?<!\p{Nd})\p{Nd}{4,8}(?!\p{Nd})""")
    private val separatedCode = Regex("""(?<!\p{Nd})(?:\p{Nd}[ -]?){4,}(?!\p{Nd})""")
    private val longDigits = Regex("""(?<!\p{Nd})(?:\p{Nd}[ -]?){9,}(?!\p{Nd})""")
    private val links = Regex("""(?iu)(https?://|www\.|mailto:)""")
    private val interview = Regex("""(?iu)\b(hr|interview|recruit(?:er|ment)?|hiring|vacancy|internship|job|resume|cv|joining|selection|offer letter)\b|इंटरव्यू|नौकरी|भर्ती|साक्षात्कार""")
    private val business = Regex("""(?iu)\b(client|customer|buyer|supplier|procurement|quote|quotation|order|sample|delivery|meeting|invoice|business|payment|export|import)\b|व्यापार|ग्राहक|खरीदार|सप्लायर|ऑर्डर|नमूना""")
    private val personal = Regex("""(?iu)\b(family|mom|dad|mother|father|urgent|emergency|doctor|hospital|help|home)\b|घर|परिवार|आपातकाल|मदद""")
    private val sensitiveCommitment = Regex("""(?iu)\b(?:accept|agree|commit|confirm|promise|salary|salary expectation|payment|transfer|join|purchase|deal|contract|medical|legal)\b|सहमति|पैसे|भुगतान|वादा|वेतन""")

    fun isSensitive(text: String): Boolean =
        sensitiveWords.containsMatchIn(text) || code.containsMatchIn(text) || separatedCode.containsMatchIn(text) ||
            longDigits.containsMatchIn(text) || links.containsMatchIn(text)

    fun assess(
        text: String,
        sender: String = "",
        language: ReplyLanguage = ReplyLanguage.HINGLISH,
        recentContext: List<String> = emptyList()
    ): MessageAssessment {
        if (isSensitive(text) || isSensitive(sender)) {
            return MessageAssessment(
                MessagePriority.HIGH, true, null,
                "Review privately in the original app; no draft generated.",
                category = MessageCategory.SENSITIVE
            )
        }
        if (text.isBlank()) {
            return MessageAssessment(MessagePriority.NORMAL, false, null, null, category = MessageCategory.GENERAL)
        }
        val safeContext = recentContext.takeLast(3).filterNot(::isSensitive)
        val signal = (listOf(text, sender) + safeContext).joinToString(" ").take(4000)
        val cat = when {
            interview.containsMatchIn(signal) -> MessageCategory.INTERVIEW
            business.containsMatchIn(signal) -> MessageCategory.BUSINESS
            personal.containsMatchIn(signal) -> MessageCategory.PERSONAL
            else -> MessageCategory.GENERAL
        }
        val priority = if (cat != MessageCategory.GENERAL || sensitiveCommitment.containsMatchIn(signal))
            MessagePriority.HIGH else MessagePriority.NORMAL
        val followUp = when (cat) {
            MessageCategory.INTERVIEW -> "Review interview details, confirm suitability and add a reminder manually if needed."
            MessageCategory.BUSINESS -> "Check requirements, deadlines and terms before responding."
            MessageCategory.PERSONAL -> "Review the message and decide whether a prompt response is needed."
            else -> if (sensitiveCommitment.containsMatchIn(signal)) "Review any proposed commitment manually." else null
        }
        val draft = when (language) {
            ReplyLanguage.ENGLISH -> when (cat) {
                MessageCategory.INTERVIEW -> "Thank you for reaching out. Could you share the role, schedule and next steps? I'll review the details before confirming."
                MessageCategory.BUSINESS -> "Thank you for your message. Could you share the requirements and any relevant deadlines? I'll review them before confirming."
                MessageCategory.PERSONAL -> "Thanks for checking in. I've seen your message and will review it."
                else -> "Thank you for your message. I've seen it and will review the details."
            }
            ReplyLanguage.HINDI -> when (cat) {
                MessageCategory.INTERVIEW -> "संपर्क करने के लिए धन्यवाद। कृपया भूमिका, समय और आगे की प्रक्रिया बताएं। पुष्टि से पहले मैं विवरण देखूंगा।"
                MessageCategory.BUSINESS -> "आपके संदेश के लिए धन्यवाद। कृपया आवश्यकताएं और समय सीमा बताएं। पुष्टि से पहले मैं विवरण देखूंगा।"
                MessageCategory.PERSONAL -> "संदेश के लिए धन्यवाद। मैंने आपका संदेश देख लिया है।"
                else -> "आपके संदेश के लिए धन्यवाद। मैं विवरण देखूंगा।"
            }
            ReplyLanguage.HINGLISH -> when (cat) {
                MessageCategory.INTERVIEW -> "Contact karne ke liye thank you. Please role, timing aur next steps share kar dijiye. Confirm karne se pehle details check karunga."
                MessageCategory.BUSINESS -> "Message ke liye thank you. Please requirements aur deadline share kar dijiye. Confirm karne se pehle details check karunga."
                MessageCategory.PERSONAL -> "Message ke liye thank you. Maine aapka message dekh liya hai."
                else -> "Message ke liye thank you. Main details check karunga."
            }
        }
        return MessageAssessment(priority, false, draft, followUp, category = cat)
    }
}

/** Voice input is recognized as a small allowlisted command set only. */
enum class VoiceCommand { SUMMARIZE, OPEN_INBOX, STOP, UNKNOWN }

fun parseVoiceCommand(text: String): VoiceCommand {
    if (DraftAssistant.isSensitive(text)) return VoiceCommand.UNKNOWN
    val command = text.trim().lowercase(java.util.Locale.ROOT).replace(Regex("[.!?]+$"), "")
    return when (command) {
        "summary", "daily summary", "show summary", "summary dikhao", "सारांश दिखाओ" -> VoiceCommand.SUMMARIZE
        "inbox", "show inbox", "open inbox", "inbox kholo", "इनबॉक्स खोलो" -> VoiceCommand.OPEN_INBOX
        "stop", "emergency stop", "stop assistant", "band karo", "बंद करो" -> VoiceCommand.STOP
        else -> VoiceCommand.UNKNOWN
    }
}
