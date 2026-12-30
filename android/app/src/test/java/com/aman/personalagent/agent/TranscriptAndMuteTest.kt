package com.aman.personalagent.agent

import com.aman.personalagent.ai.VoiceSafety
import org.junit.Assert.*
import org.junit.Test

class TranscriptAndMuteTest {
    @Test fun muteIsMandatoryIndependentOfForegroundAndStop() {
        for(foreground in listOf(true,false)) for(focus in listOf(true,false))
            for(stopped in listOf(true,false)) for(muted in listOf(true,false))
                assertEquals(foreground&&focus&&!stopped&&!muted,VoiceSafety.mayUseAudio(foreground,focus,stopped,muted))
    }
    @Test fun boundedUtf8TranscriptNormalizesAndRemainsDraft() {
        val text="Team discussion\r\nNext steps: review the plan."
        val result=TranscriptImport.parse(text.toByteArray(Charsets.UTF_8))
        assertEquals(NoteSource.IMPORTED_TRANSCRIPT,result.source)
        assertEquals("Team discussion\nNext steps: review the plan.",result.text)
        assertTrue(result.storedText().startsWith("Owner-imported meeting transcript"))
        assertTrue(runCatching { TranscriptImport.parse(ByteArray(32*1024+1)) }.isFailure)
        assertTrue(runCatching { TranscriptImport.parse("x".repeat(8001).toByteArray()) }.isFailure)
        assertTrue(runCatching { TranscriptImport.parse(byteArrayOf(0xC3.toByte(),0x28)) }.isFailure)
    }
    @Test fun unsafeTextAndHiddenControlRejected() {
        for(value in listOf("OTP 1234","credential password","https://example.com","text\u0000hidden","text\u202Ehidden",""))
            assertTrue(value,runCatching { TranscriptImport.parse(value.toByteArray()) }.isFailure)
    }
    @Test fun dictatedNoteNeverInterpretsCommand() {
        val note=TranscriptImport.dictate("stop")
        assertEquals(NoteSource.DICTATED_NOTE,note.source)
        assertEquals("stop",note.text)
        assertTrue(runCatching { TranscriptImport.dictate("x".repeat(501)) }.isFailure)
    }
}
