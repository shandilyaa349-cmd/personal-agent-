package com.aman.personalagent.testing

import android.os.SystemClock
import androidx.lifecycle.Lifecycle
import androidx.test.core.app.ActivityScenario
import com.aman.personalagent.MainActivity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue

/**
 * Verify the actual candidate lifecycle on the main thread. Window focus is required
 * before signed phone actions, whose production policy checks focus. For returning
 * from system activities, the test instead verifies resumed identity and actual
 * displayed candidate semantics; emulator window focus can remain false despite
 * the candidate being resumed after Back.
 */
private fun awaitCandidateState(scenario:ActivityScenario<MainActivity>, expectedPackage:String,
    stage:String, requireFocus:Boolean) {
    val deadline=SystemClock.elapsedRealtime()+10_000
    var ready=false
    do {
        ready=false
        if(scenario.state==Lifecycle.State.RESUMED) {
            scenario.onActivity { activity ->
                assertEquals("[$stage] Expected exact candidate package",expectedPackage,activity.packageName)
                ready=activity.lifecycle.currentState==Lifecycle.State.RESUMED &&
                    (!requireFocus || activity.hasWindowFocus())
            }
            if(ready && scenario.state==Lifecycle.State.RESUMED) break
        }
        SystemClock.sleep(100)
    } while(SystemClock.elapsedRealtime()<deadline)
    assertEquals("[$stage] Candidate ActivityScenario must actually resume",Lifecycle.State.RESUMED,scenario.state)
    assertTrue("[$stage] Candidate Activity must be "+(if(requireFocus) "resumed and focused" else "resumed"),ready)
}

internal fun awaitResumedCandidate(scenario:ActivityScenario<MainActivity>, expectedPackage:String,stage:String) =
    awaitCandidateState(scenario,expectedPackage,stage,false)

internal fun awaitFocusedCandidate(scenario:ActivityScenario<MainActivity>, expectedPackage:String) =
    awaitCandidateState(scenario,expectedPackage,"background_setup",true)
