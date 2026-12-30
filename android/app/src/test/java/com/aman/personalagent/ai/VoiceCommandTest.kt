package com.aman.personalagent.ai

import org.junit.Assert.assertEquals
import org.junit.Test

class VoiceCommandTest {
    @Test fun allowlistOnly() {
        assertEquals(VoiceCommand.STOP, parseVoiceCommand("Band karo"))
        assertEquals(VoiceCommand.SUMMARIZE, parseVoiceCommand("daily summary"))
        assertEquals(VoiceCommand.OPEN_INBOX, parseVoiceCommand("inbox kholo"))
        assertEquals(VoiceCommand.UNKNOWN, parseVoiceCommand("send reply to HR"))
        assertEquals(VoiceCommand.UNKNOWN, parseVoiceCommand("daily summary OTP 1234"))
    }
}
