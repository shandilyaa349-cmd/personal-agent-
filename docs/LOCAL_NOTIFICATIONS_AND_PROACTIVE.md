# Local proactive deadline suggestions and notification center

## Scope and controls

The existing local scheduler can optionally detect two relevant transitions for an owner-authored milestone: within a reviewed deadline horizon, then overdue. Only approved active one-time or enabled recurring goals with unmet milestones qualify. Completed, cancelled, unapproved and disabled goals are excluded. Each milestone gets at most one approaching and one overdue notice; globally, no more than three deadline notices per hour. Persistent transition state prevents repeats after restart or notification deletion. The text is derived only from the existing milestone and its owner's optional next action. No model, web, account, command, email or other external action is performed.

A policy starts disabled. The owner explicitly reviews and confirms enable, horizon (1–168 hours) and dismissed retention (7, 30 or 90 days). STOP disables deadline suggestions and revokes outstanding browser claims; encrypted restore also disables the opt-in. The same scope is repeated in the UI. Existing watches and signed events continue using the shared encrypted notification inbox.

The inbox distinguishes unread, read and dismissed. Individual or explicitly confirmed all-active read marks persist across restarts and encrypted recovery. Only older dismissed notifications are pruned by the selected retention window; the existing 500-record inbox cap may evict oldest dismissed records first. Active unread and read records do not age out silently. Retained notification text stays encrypted at rest in the existing local suggestions table; deduplication and delivery metadata contain only record identifiers, states and timestamps.

## Optional local browser notification (not remote push)

From the notification panel, a user may explicitly enable open-tab notifications through the browser's permission flow. Older unread records are treated as a baseline, and only later new unread records qualify. The browser gets one exact, short-lived, single-use owner-authenticated claim and a **generic** device notification (no private notification content). An onshow report can be recorded as browser_reported_shown. Errors, no acknowledgment, STOP or expiry are unconfirmed and not automatically retried. Claims are hashed in storage, and outstanding claims are revoked on encrypted restore. The panel must remain mounted; closing the panel/tab ends optional delivery. There is no background service or external push, email, remote account, or claim of OS/user awareness. The in-app inbox is the durable delivery channel.

## Integration

The existing GoalInsights scheduler now owns LocalNotifications and installs the /api/notifications routes through install_insights. The two additive non-secret tables notification_state and proactive_deadline_state are in the encrypted backup allowlist. The web dashboard adds a header unread badge and a notification center at the top of Scheduled. No new dependency or listener.

## Actual acceptance

On Windows, three actual localhost TCP/Uvicorn tests passed in 21.924 seconds: owner policy and active approved deadline nearing→overdue on the real wall clock; persisted unread/read/dismiss and exactly-once deadline evidence across server shutdown/restart; hourly-three cap and dismissed-retention fixture; unapproved/cancelled exclusion; generic one-use browser claim rejection/replay, hash-only stored claim, unconfirmed response; STOP/restart policy behavior and real encrypted backup/restore. Four existing goal/watch tests then passed in 11.004 seconds. The browser API claim test deliberately reports unconfirmed, not a simulated OS presentation. Integrated dashboard build and native visible browser acceptance remain a separate gate.
