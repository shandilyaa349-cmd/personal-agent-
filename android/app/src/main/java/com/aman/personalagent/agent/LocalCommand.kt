package com.aman.personalagent.agent
import com.aman.personalagent.ai.DraftAssistant

sealed interface LocalCommand {
    data class Save(val kind: String, val text: String) : LocalCommand
    data class Reminder(val minutes: Long, val text: String) : LocalCommand
    data object Stop : LocalCommand
    data object Unsupported : LocalCommand
}
object CommandRouter {
    fun parse(input: String): LocalCommand {
        val text = input.trim()
        if (text.length !in 1..500 || DraftAssistant.isSensitive(text)) return LocalCommand.Unsupported
        if (text.lowercase() in setOf("stop","ruko","band karo","रुको")) return LocalCommand.Stop
        val reminder = Regex("^(?:remind me in|remind|yaad dilao|याद दिलाओ)\\s+(\\d{1,3})\\s*(minutes?|mins?|hours?|hrs?|min|ghante|ghanta|मिनट|घंटे)\\s+(?:to\\s+)?(.+)$", RegexOption.IGNORE_CASE).matchEntire(text)
        if (reminder != null) {
            val (number, unit, label) = reminder.destructured
            val mins = number.toLong() * if (unit.lowercase().startsWith("h") || unit.startsWith("gh") || unit.startsWith("घंट")) 60 else 1
            return if (mins in 1..10080 && label.isNotBlank()) LocalCommand.Reminder(mins,label) else LocalCommand.Unsupported
        }
        val entry = Regex("^(remember|yaad rakho|याद रखो|note|task|todo|kaam|काम)\\s*[: ]\\s*(.+)$",RegexOption.IGNORE_CASE).matchEntire(text) ?: return LocalCommand.Unsupported
        val (verb,body) = entry.destructured
        val kind = when(verb.lowercase()) {
            "remember","yaad rakho","याद रखो" -> "memory"
            "note" -> "note"
            else -> "task"
        }
        return LocalCommand.Save(kind,body)
    }
}
