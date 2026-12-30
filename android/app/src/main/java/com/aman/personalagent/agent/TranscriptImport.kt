package com.aman.personalagent.agent

import android.content.ContentResolver
import android.net.Uri
import com.aman.personalagent.ai.DraftAssistant
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction

internal enum class NoteSource(val label: String) {
    DICTATED_NOTE("Offline dictated note"), IMPORTED_TRANSCRIPT("Owner-imported meeting transcript")
}

internal data class TranscriptDraft(val source: NoteSource, val text: String) {
    fun storedText(): String = source.label + "\n\n" + text
}

/** Import only explicitly selected plain text. No audio decoder/recording or background capture. */
internal object TranscriptImport {
    private const val MAX_BYTES = 32*1024
    private const val MAX_CHARS = 8_000

    fun parse(bytes: ByteArray): TranscriptDraft {
        require(bytes.size in 1..MAX_BYTES)
        val text=Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString()
        return TranscriptDraft(NoteSource.IMPORTED_TRANSCRIPT,validate(text,MAX_CHARS))
    }

    fun dictate(text: String): TranscriptDraft =
        TranscriptDraft(NoteSource.DICTATED_NOTE,validate(text,500))

    private fun validate(value: String,maxChars: Int): String {
        val normalized=value.removePrefix("\uFEFF").replace("\r\n","\n").trim()
        require(normalized.length in 1..maxChars)
        require(normalized.none { (it.isISOControl() && it!='\n' && it!='\t') ||
            it in '\u202A'..'\u202E' || it in '\u2066'..'\u2069' })
        require(!DraftAssistant.isSensitive(normalized))
        return normalized
    }

    fun read(resolver: ContentResolver,uri: Uri,stillAllowed: ()->Boolean = { false }): TranscriptDraft {
        require(uri.scheme=="content" && stillAllowed())
        val output=ByteArrayOutputStream()
        requireNotNull(resolver.openInputStream(uri)).use { stream ->
            val buffer=ByteArray(4*1024)
            while (true) {
                require(stillAllowed())
                val n=stream.read(buffer)
                require(stillAllowed())
                if(n<0) break
                require(output.size()+n<=MAX_BYTES)
                output.write(buffer,0,n)
            }
        }
        require(stillAllowed())
        return parse(output.toByteArray())
    }
}
