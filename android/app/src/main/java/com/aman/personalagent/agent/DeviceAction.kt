package com.aman.personalagent.agent

import com.aman.personalagent.ai.DraftAssistant
import java.net.URI
import java.util.Locale

/** Never interpreted from a notification; only deliberate typed/voice user input. */
sealed interface DeviceAction {
    data object Settings : DeviceAction
    data object Calculator : DeviceAction
    data object Calendar : DeviceAction
    data class Event(val title: String) : DeviceAction
    data class Timer(val minutes: Int) : DeviceAction
    data class Maps(val location: String) : DeviceAction
    data class Browser(val address: String) : DeviceAction
    data class Dialer(val number: String) : DeviceAction
    data class Document(val text: String) : DeviceAction
    data class Plan(val steps: List<String>) : DeviceAction
}
object DeviceActionRouter {
    fun parse(input: String): DeviceAction? {
        val text = input.trim()
        if (text.length !in 1..500 || text.any { it.isISOControl() }) return null
        if (text.lowercase(Locale.ROOT) in setOf("open settings", "settings kholo", "सेटिंग खोलो")) return DeviceAction.Settings
        if (text.lowercase(Locale.ROOT) in setOf("open calculator", "calculator kholo", "कैलकुलेटर खोलो")) return DeviceAction.Calculator
        if (text.lowercase(Locale.ROOT) in setOf("open calendar", "calendar kholo", "कैलेंडर खोलो")) return DeviceAction.Calendar
        val timer = Regex("^(?:timer|set timer) (\\d{1,2}) (?:minutes?|mins?|min)$",RegexOption.IGNORE_CASE).matchEntire(text)
        if(timer != null) return timer.groupValues[1].toIntOrNull()?.takeIf { it in 1..60 }?.let { DeviceAction.Timer(it) }
        val event = Regex("^event:\\s*(.+)$", RegexOption.IGNORE_CASE).matchEntire(text)
        if(event != null) return event.groupValues[1].trim().takeIf { it.length in 1..120 && !DraftAssistant.isSensitive(it) }?.let { DeviceAction.Event(it) }
        val maps = Regex("^maps:\\s*(.+)$",RegexOption.IGNORE_CASE).matchEntire(text)
        if(maps != null) return maps.groupValues[1].trim().takeIf { it.length in 1..120 && !DraftAssistant.isSensitive(it) }?.let { DeviceAction.Maps(it) }
        val dial = Regex("^(?:dial|dialer) ([+]?[0-9]{7,15})$", RegexOption.IGNORE_CASE).matchEntire(text)
        if (dial != null) return DeviceAction.Dialer(dial.groupValues[1])
        val url = Regex("^(?:open|browser) (https?://[^ ]+)$",RegexOption.IGNORE_CASE).matchEntire(text)
        if (url != null) {
            val address=url.groupValues[1]
            val uri=runCatching { URI(address) }.getOrNull() ?: return null
            val host=uri.host?.lowercase(Locale.ROOT) ?: return null
            // Not a network verifier; restrict to DNS-style public-shaped domains.
            if (uri.userInfo != null || uri.port != -1 || uri.query != null || uri.fragment != null ||
                uri.rawPath.orEmpty().contains('%') || DraftAssistant.isSensitive(uri.rawPath.orEmpty()) ||
                !host.matches(Regex("[a-z0-9-]+(?:\\.[a-z0-9-]+)+")) ||
                !host.substringAfterLast('.').matches(Regex("[a-z]{2,63}")) ||
                host.substringAfterLast('.') in setOf("local","localhost","internal","lan","home","test","invalid","example")) return null
            return DeviceAction.Browser(address)
        }
        val document=Regex("^(?:export txt|document):\\s*(.+)$",RegexOption.IGNORE_CASE).matchEntire(text)
        if(document!=null) {
            val content=document.groupValues[1].trim()
            if(content.isNotBlank() && !DraftAssistant.isSensitive(content)) return DeviceAction.Document(content)
        }
        val plan=Regex("^plan:\\s*(.+)$",RegexOption.IGNORE_CASE).matchEntire(text)
        if(plan!=null) {
            val steps=plan.groupValues[1].split('|').map(String::trim)
            if(steps.size in 2..8 && steps.all { it.length in 1..120 && !DraftAssistant.isSensitive(it) }) return DeviceAction.Plan(steps)
        }
        return null
    }
    fun describe(action: DeviceAction): String = when(action) {
        DeviceAction.Settings -> "Open Android Settings."
        DeviceAction.Calculator -> "Open a calculator app, if available."
        DeviceAction.Calendar -> "Open your calendar app, if installed."
        is DeviceAction.Event -> "Open a calendar event draft: ${action.title}. Choose time and save manually in the calendar; no invitations sent by the assistant."
        is DeviceAction.Timer -> "Request a ${action.minutes}-minute timer in the installed clock app. Android may open a confirmation screen or start the timer."
        is DeviceAction.Maps -> "Open a map search for: ${action.location}. The maps provider may use the network. No location permission or device location is collected."

        is DeviceAction.Browser -> "Open this link in an installed browser: ${action.address}. Browser may use network and redirect. No web data is read by the agent."
        is DeviceAction.Dialer -> "Open dialer for ${action.number}. You must press Call yourself."
        is DeviceAction.Document -> "Write this text to a document at a location you choose (unencrypted outside this app):\n\n${action.text}"
        is DeviceAction.Plan -> "Save an encrypted manual checklist; no external action will run:\n"+action.steps.mapIndexed { i,s -> "${i+1}. $s" }.joinToString("\n")
    }
}
