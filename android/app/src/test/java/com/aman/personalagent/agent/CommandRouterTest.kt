package com.aman.personalagent.agent
import org.junit.Assert.*
import org.junit.Test
class CommandRouterTest {
 @Test fun explicitMemory() { assertEquals(LocalCommand.Save("memory","Monday meeting"),CommandRouter.parse("yaad rakho: Monday meeting")) }
 @Test fun reminder() { assertEquals(LocalCommand.Reminder(5,"stretch"),CommandRouter.parse("remind 5 minutes to stretch")) }
 @Test fun refusesExternal() { assertEquals(LocalCommand.Unsupported,CommandRouter.parse("send email to someone")) }
 @Test fun refusesSecrets() { assertEquals(LocalCommand.Unsupported,CommandRouter.parse("remember: OTP 123456")) }
 @Test fun refusesSpacedCodes() { assertEquals(LocalCommand.Unsupported,CommandRouter.parse("remember: 123 456")) }
 @Test fun stop() { assertEquals(LocalCommand.Stop,CommandRouter.parse("ruko")) }
 @Test fun boundedReminder() { assertEquals(LocalCommand.Unsupported,CommandRouter.parse("remind 999 hours to travel")) }
}
