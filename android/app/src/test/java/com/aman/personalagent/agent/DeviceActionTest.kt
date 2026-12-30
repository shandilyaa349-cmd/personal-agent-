package com.aman.personalagent.agent
import org.junit.Assert.*
import org.junit.Test
class DeviceActionTest {
    @Test fun knownAppsOnly() {
        assertEquals(DeviceAction.Settings,DeviceActionRouter.parse("settings kholo"))
        assertEquals(DeviceAction.Calculator,DeviceActionRouter.parse("open calculator"))
        assertNull(DeviceActionRouter.parse("open banking app"))
    }
    @Test fun explicitDialerOnly() {
        assertEquals(DeviceAction.Dialer("+919876543210"),DeviceActionRouter.parse("dial +919876543210"))
        assertNull(DeviceActionRouter.parse("call +919876543210"))
        assertNull(DeviceActionRouter.parse("dial *123#"))
        assertNull(DeviceActionRouter.parse("dial 123456"))
    }
    @Test fun publicShapedLinksOnly() {
        assertEquals(DeviceAction.Browser("https://example.com/jobs"), DeviceActionRouter.parse("open https://example.com/jobs"))
        listOf("file:///etc/passwd","https://localhost","https://127.0.0.1","http://router.local","http://user@example.com","https://example.com/?token=abc","https://example.com/a%20b","https://example.com/password","https://example.com:1234").forEach { assertNull(it,DeviceActionRouter.parse("open $it")) }
    }
    @Test fun documentAndChecklistRejectSecrets() {
        assertEquals(DeviceAction.Document("meeting notes"),DeviceActionRouter.parse("export txt: meeting notes"))
        assertEquals(DeviceAction.Plan(listOf("Review budget","Draft report")),DeviceActionRouter.parse("plan: Review budget | Draft report"))
        assertNull(DeviceActionRouter.parse("export txt: OTP 123456"))
        assertNull(DeviceActionRouter.parse("plan: draft | password"))
        assertNull(DeviceActionRouter.parse("plan: single"))
    }
    @Test fun supportedClockAndCalendarDestinations() {
        assertEquals(DeviceAction.Calendar, DeviceActionRouter.parse("calendar kholo"))
        assertEquals(DeviceAction.Event("Team meeting"), DeviceActionRouter.parse("event: Team meeting"))
        assertEquals(DeviceAction.Timer(5), DeviceActionRouter.parse("timer 5 minutes"))
        assertEquals(DeviceAction.Timer(60), DeviceActionRouter.parse("set timer 60 mins"))
        assertNull(DeviceActionRouter.parse("timer 0 minutes"))
        assertNull(DeviceActionRouter.parse("timer 99 minutes"))
        assertNull(DeviceActionRouter.parse("timer -5 minutes"))
        assertNull(DeviceActionRouter.parse("event: password"))
    }
    @Test fun mapsDoesNotAllowSensitiveCommands() {
        assertEquals(DeviceAction.Maps("Gateway of India Mumbai"), DeviceActionRouter.parse("maps: Gateway of India Mumbai"))
        assertNull(DeviceActionRouter.parse("maps: OTP 123456"))
        assertNull(DeviceActionRouter.parse("maps: https://example.com"))
        assertNull(DeviceActionRouter.parse("maps:"))
    }
}
