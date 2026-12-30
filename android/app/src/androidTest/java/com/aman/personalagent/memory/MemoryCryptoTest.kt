package com.aman.personalagent.memory

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class MemoryCryptoTest {
    @Test fun ciphertextRoundTripAndUniqueNonce() {
        val input = "Synthetic permitted message"
        val a = MemoryCrypto.encrypt(input, "record-a")
        val b = MemoryCrypto.encrypt(input, "record-b")
        assertFalse(a.bytes.contentEquals(input.toByteArray()))
        assertFalse(a.nonce.contentEquals(b.nonce))
        assertEquals(input, MemoryCrypto.decrypt(a.bytes, a.nonce, "record-a"))
        assertTrue(runCatching { MemoryCrypto.decrypt(a.bytes, a.nonce, "record-b") }.isFailure)
        val changed = a.bytes.copyOf().apply { this[0] = (this[0].toInt() xor 1).toByte() }
        assertTrue(runCatching { MemoryCrypto.decrypt(changed, a.nonce, "record-a") }.isFailure)
    }
}
