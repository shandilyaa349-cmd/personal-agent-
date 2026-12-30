package com.aman.personalagent.ai

import org.junit.Assert.*
import org.junit.Test
import java.util.Date

class VoiceConversationTest {
    @Test fun explicitFiniteConsentAndThreeSuccessfulHalfDuplexTurns() {
        val gate=VoiceConversationGate()
        assertNull(gate.begin(100,false))
        val id=requireNotNull(gate.begin(100,true))
        assertNull(gate.begin(100,true))
        assertFalse(gate.current(id,99))
        assertFalse(gate.next(id,101))
        for(i in 1..3) {
            assertTrue(gate.acceptInput(id,100L+10*i))
            assertFalse(gate.acceptInput(id,100L+10*i))
            assertEquals(i,gate.turns)
            assertEquals(i<3,gate.speechDone(id,104L+10*i,true))
            if(i<3) {
                assertFalse(gate.speechDone(id,104L+10*i,true))
                assertTrue(gate.next(id,106L+10*i))
                assertFalse(gate.next(id,106L+10*i))
            }
        }
        assertFalse(gate.next(id,150))
        assertFalse(gate.acceptInput(id,150))
        gate.cancel()
        assertFalse(gate.current(id,121))
    }

    @Test fun cancellationDeadlineAndSpeechFailureCannotResume() {
        val gate=VoiceConversationGate()
        val first=requireNotNull(gate.begin(0,true))
        assertTrue(gate.acceptInput(first,1))
        assertFalse(gate.speechDone(first,2,false))
        assertFalse(gate.owns(first))
        assertFalse(gate.speechDone(first,3,true))
        assertFalse(gate.next(first,3))
        gate.cancel()
        val second=requireNotNull(gate.begin(10,true))
        assertFalse(gate.current(first,11))
        assertFalse(gate.speechDone(first,11,true))
        assertTrue(gate.acceptInput(second,12))
        assertFalse(gate.speechDone(second,90_010,true))
        assertFalse(gate.next(second,90_010))
        gate.cancel()
        assertFalse(gate.owns(second))
    }

    @Test fun actualLocalDateTimeAndRepeatButNoExternalOrSensitiveTask() {
        val now=Date(1800000000000L)
        val date=LocalVoiceConversation.reply("date",ReplyLanguage.ENGLISH,now,null)
        assertTrue(requireNotNull(date).startsWith("Today is "))
        val time=LocalVoiceConversation.reply("time",ReplyLanguage.ENGLISH,now,null)
        assertTrue(requireNotNull(time).startsWith("Local time is "))
        assertEquals(time,LocalVoiceConversation.reply("repeat",ReplyLanguage.ENGLISH,now,time))
        assertNotNull(LocalVoiceConversation.reply("help",ReplyLanguage.HINGLISH,now,null))
        assertNotNull(LocalVoiceConversation.reply("status",ReplyLanguage.HINDI,now,null))
        assertNull(LocalVoiceConversation.reply("send an email",ReplyLanguage.ENGLISH,now,null))
        assertNull(LocalVoiceConversation.reply("note: private test",ReplyLanguage.ENGLISH,now,null))
        assertNull(LocalVoiceConversation.reply("password 123456",ReplyLanguage.ENGLISH,now,null))
        assertNull(LocalVoiceConversation.reply("repeat",ReplyLanguage.ENGLISH,now,"OTP 123456"))
    }
}
