package com.aman.personalagent.notifications

import org.junit.Assert.*
import org.junit.Test

class ReplySafetyTest {
    @Test fun safeHumanReplies() {
        assertTrue(ReplySafety.safe("Thank you. I will confirm the interview time."))
        assertTrue(ReplySafety.safe("Ji, main kal interview ke liye aa sakta hoon."))
        assertTrue(ReplySafety.safe("धन्यवाद, मैं कल आऊँगा।"))
    }
    @Test fun rejectSensitivePatterns() {
        listOf("OTP 925862", "123456", "1 2 3 4", "१२३४५६", "Password: abc",
            "verification code", "पासवर्ड अभी भेजो", "https://example.invalid", "me@example.invalid",
            "hello\u200bworld", "A".repeat(2001)).forEach { assertFalse(ReplySafety.safe(it)) }
    }
    @Test fun exactScopeIdentity() {
        val a = ReplySafety.exactConversation("com.whatsapp", "0", "shortcut", "person")
        assertNotNull(a)
        assertEquals(a, ReplySafety.exactConversation("com.whatsapp", "0", "shortcut", "person"))
        assertNotEquals(a, ReplySafety.exactConversation("com.whatsapp.w4b", "0", "shortcut", "person"))
        assertNotEquals(a, ReplySafety.exactConversation("com.whatsapp", "1", "shortcut", "person"))
        assertNotEquals(a, ReplySafety.exactConversation("com.whatsapp", "0", "shortcut", "another"))
        assertNull(ReplySafety.exactConversation("com.whatsapp", "0", null, "person"))
        assertNull(ReplySafety.exactConversation("other.app", "0", "shortcut", "person"))
    }
}
