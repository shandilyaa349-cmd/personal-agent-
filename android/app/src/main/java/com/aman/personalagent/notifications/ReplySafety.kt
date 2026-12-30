package com.aman.personalagent.notifications

import java.util.Locale
import java.security.MessageDigest

/** Conservative local heuristic, not an exhaustive detector. No model may override it. */
object ReplySafety {
    private val sensitiveWord = Regex(
        """(?iu)\b(otp|one[ -]time|pass(?:word|code)|pin|cvv|cvc|secret|api[ -]?key|token|verification|verify code|aadhaar|aadhar|pan card|credit card|debit card|bank account|account number|upi id|ifsc|login code|recovery code|authorization|bearer|private key|credentials)\b|ओटीपी|पासवर्ड|पिन|गुप्त|आधार|खाता"""
    )
    // Conservatively suppress standalone codes and phone / financial identifiers.
    private val digits = Regex("""(?U)(?<!\p{Nd})\p{Nd}{4,}(?!\p{Nd})""")
    private val separatedDigits = Regex("""(?U)(?<!\p{Nd})(?:\p{Nd}[ .\-]?){4,}(?!\p{Nd})""")
    private val address = Regex("""(?i)https?://|www\.|[\w.+-]+@[\w.-]+\.[a-z]{2,}""")
    private val invisible = Regex("""[\p{Cf}\p{Cc}&&[^\n\r\t]]""")
    fun safe(text: String): Boolean = text.isNotBlank() && text.length <= 2000 &&
        !invisible.containsMatchIn(text) && !sensitiveWord.containsMatchIn(text) &&
        !digits.containsMatchIn(text) && !separatedDigits.containsMatchIn(text) &&
        !address.containsMatchIn(text)

    fun digest(vararg values: String): String {
        val bytes = values.joinToString(separator = "") { "${it.length}:$it" }.toByteArray(Charsets.UTF_8)
        return MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(Locale.ROOT, it.toInt() and 255) }
    }

    fun exactConversation(packageName: String, user: String, shortcut: String?, senderIdentity: String?): String? {
        if (packageName !in setOf("com.whatsapp", "com.whatsapp.w4b") ||
            shortcut.isNullOrBlank() || senderIdentity.isNullOrBlank()) return null
        return digest(packageName, user, shortcut, senderIdentity)
    }
}
