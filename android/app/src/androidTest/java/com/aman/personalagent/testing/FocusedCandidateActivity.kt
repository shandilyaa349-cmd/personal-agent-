package com.aman.personalagent.testing

import android.os.SystemClock
import androidx.lifecycle.Lifecycle
import androidx.test.core.app.ActivityScenario
import com.aman.personalagent.MainActivity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue

/** Verify the real candidate Activity, never the potentially null UiAutomator package cache. */
internal fun awaitFocusedCandidate(scenario:ActivityScenario<MainActivity>, expectedPackage:String) {
    val deadline=SystemClock.elapsedRealtime()+10_000
    var focused=false
    do {
        focused=false
        if(scenario.state==Lifecycle.State.RESUMED) {
            // Read actual window focus and lifecycle on the app main thread.
            scenario.onActivity { activity ->
                assertEquals("Expected exact candidate package",expectedPackage,activity.packageName)
                focused=activity.lifecycle.currentState==Lifecycle.State.RESUMED && activity.hasWindowFocus()
            }
            if(focused && scenario.state==Lifecycle.State.RESUMED) break
        }
        SystemClock.sleep(100)
    } while(SystemClock.elapsedRealtime()<deadline)
    assertEquals("Candidate Activity must actually resume",Lifecycle.State.RESUMED,scenario.state)
    assertTrue("Candidate Activity must regain actual window focus",focused)
}
