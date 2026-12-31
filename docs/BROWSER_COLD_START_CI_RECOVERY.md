# Browser cold-start and CI version reproducibility

Baseline d15d2943eec78316d529547110a259b267d7750f, hosted browser job [163931759527](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52948339407/job/163931759527), 2026-12-31. Actual 33 tests: 27 passed, 1 documented public-network skip, 4 failures, 1 error. Subsequent web E2E commands did not run because the first suite failed.

## Evidence, not assumption

The preinstalled runner Chrome changed from 159.0.8154.58 (previous successful browser job) to 159.0.8154.112 (failed job). Printing Chrome --version took approximately 9.8 s in the failure. The first fixture failed after ~10.2 s (browser launch configured 8 s), and the first owned session returned HTTP 502 after ~11.7 s (launch timeout 10 s). Its startup failure prevented a positive disconnect receipt; later same-process attempts returned the intended 409 cleanup-unconfirmed guard. Other independent browser transaction, public-render, and website Chromium tests passed. The original job redacted driver internals, so the exact browser substage and causal Chrome change are not established; startup-latency mismatch and browser drift are evidenced risks rather than a conclusively reproduced original cause.

On Windows, the same two exact failing baseline acceptance cases passed with actual cached Chromium 159.0.8154.6 (2/2, 18.534 s). No user Chrome profile or active application was used.

## Small bounded repair

- Hosted checkout uses the exact Chromium revision fixed by requirements-browser.txt (Playwright 1.62.0); no silent mutable system Chrome selection. Official Playwright install and its executable path/version are used; an actual failed install remains red.
- Increase only cold browser launch to 25 s; full owned-session startup waits up to 45 s, checking STOP while waiting. Existing per-action/navigation/approval/lease timeouts and network scope remain unchanged. No automatic action retry or duplicate submission.
- Guard STOP before launch, after launch, and before exposing first real snapshot. Session startup failure gives a safe bounded phase name, never raw driver logs or local paths; bounded join requests teardown. Unknown browser termination remains cleanup-unconfirmed and blocks restart/resume exactly as before.
- Fixture tests now assert HTTP status before reading approval token, reporting the actual sanitized response instead of misleading KeyError.
- Additional real-browser regression injects 16 s cold-start latency before invoking actual Chromium, then requires a genuine PNG snapshot, closure receipt, and denial of subsequent action. This exceeds the old 15 s readiness budget. Original security assertions remain in place.

## Verification

Exact local candidate: all 20 tests in test_browser_lab, test_browser_session and test_browser_journey passed in 48.316 s, no failures or skips, including the added 16-second delay followed by actual Chromium PNG snapshot and closed receipt. Exact hosted Chromium install and full hosted browser job need fresh CI; the native installed Windows fallback remains unchanged.
