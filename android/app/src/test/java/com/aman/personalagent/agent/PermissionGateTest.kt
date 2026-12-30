package com.aman.personalagent.agent

import org.junit.Assert.*
import org.junit.Test

class PermissionGateTest {
    @Test fun monitoringNeedsCurrentSystemGrantConsentAndNotStopped() {
        for (stopped in listOf(true,false))
            for (granted in listOf(true,false))
                for (consent in listOf(true,false))
                    assertEquals(!stopped && granted && consent,PermissionGate.monitorAllowed(stopped,granted,consent))
    }
    @Test fun callObservationNeedsActualRouteAndSeparateConsent() {
        for (stopped in listOf(true,false))
            for (role in listOf(true,false))
                for (notification in listOf(true,false))
                    for (consent in listOf(true,false))
                        assertEquals(!stopped && consent && (role||notification),
                            PermissionGate.callObservationAllowed(stopped,role,notification,consent))
        assertFalse(PermissionGate.reminderAllowed(false,false))
        assertFalse(PermissionGate.reminderAllowed(true,true))
        assertTrue(PermissionGate.reminderAllowed(false,true))
    }
    @Test fun stopInvalidatesPendingScheduleAcrossResume() {
        val epoch=ConsentEpoch()
        val before=epoch.issue()
        assertTrue(epoch.current(before))
        epoch.invalidate()
        assertFalse(epoch.current(before))
        val after=epoch.issue()
        assertTrue(epoch.current(after))
        assertFalse(epoch.current(before))
    }
    @Test fun permissionCallbackOnlyInformsNeverClaimsAction() {
        assertTrue(PermissionGate.microphoneNotice(false).contains("No recording"))
        assertTrue(PermissionGate.microphoneNotice(true).contains("Tap voice again"))
        assertTrue(PermissionGate.notificationNotice(false).contains("disabled"))
        assertTrue(PermissionGate.screeningNotice(true).contains("explicit consent"))
    }
}
