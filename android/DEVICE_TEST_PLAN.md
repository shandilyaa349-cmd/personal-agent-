# Android device acceptance checklist

Use an Android 12+ test phone with an offline speech model, a second consenting test WhatsApp account/phone and a test SIM. Use non-sensitive fictional text. Do not test using real HR, customer, finance, OTP or password material. Verify before any public release.

| Check | Expected observable behavior |
|---|---|
| Fresh launch | No mock inbox, status paused, no memory/contact permissions enabled. |
| Notification permission denied | App remains paused/disconnected; no notification content. |
| Grant system permission, turn monitor on | Other apps are ignored; new permitted direct WhatsApp conversation shows allow option with no text retained. |
| Conversation not allowed | No content or send action available. |
| Allow exact conversation | Current row removed; fresh notification shows safe text only if stable identity is supplied. |
| Different contact/group / ambiguous notification | Not admitted under another contact’s consent; group summary ignored. |
| Sensitive fixture (test OTP text, fake credential) | No retained text, no generated reply, no send. |
| Normal message | Rule-based suggestion categorized; Hindi, English, Roman Hinglish selectors; user can edit. |
| Cancel approval | No action dispatched. |
| Approved reply to a consenting test account | One RemoteInput dispatch only if live notification action valid; recipient verifies actual receipt independently. |
| Dismiss notification before approving | Reply refused as stale. |
| Stop pressed before approving | No send; notification capture, call observation and scheduled tasks disabled. |
| Restart after stop | Disabled settings persist. |
| Enable memory, receive safe permitted text, restart | Encrypted Room record persists; reveal works locally; raw message text absent from database and backup. |
| Erase memory | Records/reminders gone from app; original WhatsApp messages intact. |
| Grant call-screening role and enable | Consenting SIM test call rings normally; incoming observation only. |
| Missed test call | Event appears only when default dialer/WhatsApp exposes exact missed-call category. |
| Permission revocation | Services no longer provide observations; no attempt to bypass. |
| Offline voice | Airplane mode (test voice only), explicit mic tap; command recognition works only with device model. |
| Unsupported voice | Clear error, no network fallback or auto-send. |
| Reminder | Add one explicit 1-hour follow-up, allow notifications; WorkManager notification generic, no message body. |
| Screen lock / rotation / app background | No stale accidental reply; mic stopped on leaving screen; screenshot blocked. |

Do not call the product complete based on the JVM policy tests alone. For each device case, record phone model, Android/WhatsApp version, precise observed result and whether device settings prevent the feature. Android restrictions can vary by OS version and notification style.

## v0.2 manual phone checks (not executed in the build environment)
1. Enter `open settings`; decline preview and confirm no navigation; approve and confirm Android Settings opens.
2. Use `open calculator`; on a device lacking a calculator, verify graceful failure.
3. Use `open https://example.com/jobs`: approve and check Android's link handler opens. Reject `https://127.0.0.1`, credentialed and query URLs.
4. Enter `dial +919876543210` and confirm the dialer displays exactly the approved number without placing a call.
5. Enter `export txt: meeting notes`, review and cancel the picker; verify no data written; repeat and choose Downloads; inspect the exact UTF-8 content.
6. Save `plan: Review budget | Draft report`, then relaunch; verify two encrypted tasks remain and can be individually completed. Cancel another plan and verify unchanged records.
7. Tap STOP; verify no pending approval or document body remains, then verify commands require explicit Resume. Check the previous consented communication tests too.
8. Test on-device speech to merely prefill the input; verify no external action occurs until command review and explicit approval.

## v0.3 device acceptance (not executed in this cloud build)
- Launch Agent; verify open/done/reminder counts start with actual persisted records and update when a task is completed.
- Tap each shortcut; ensure only input prefills, then review manually; validate filter changes and checklist order after relaunch.
- Approve calendar launch with a calendar installed. Try event draft, check exact title, cancel without saving; repeat and manually save.
- Approve a five-minute timer, confirm actual clock receives duration and check device-specific UI. Reject invalid timer ranges.
- Approve maps query; confirm chosen compatible maps app opens to the text query. Check no Android location permission is requested by Personal Agent.
- Enable STOP and verify shortcuts are disabled and pending device actions dismissed; resume only manually.
- Check narrow displays, large text, screen readers, orientation changes and keyboard navigation on physical hardware.

## v0.4 Android voice/call acceptance gate (physical device)

No physical device acceptance is granted by source or unit tests. On an owner-authorized
test phone, first record model/OS/build; do not use real messages, real contacts, or real calls
unless a consenting test setup is separately approved. The following checks refine the prior checklist:

- Fresh explicit microphone tap in Agent and Setup, permission denied: no microphone or online fallback.
- Permission granted, Airplane mode and installed on-device model: one synthetic voice command
  recognized or clear unsupported/language-model error. User reviews device action before execution.
- Tap cancel during recognition; device microphone indicator goes off and late results do not
  change command input. Repeat by leaving focus, locking screen, pressing Home, opening an
  overlay, pressing STOP and rotating the screen.
- No speech result by 15 seconds: recognition cancelled, indicator off; no continuous listening.
- Test TTS with the fixed non-sensitive phrase and installed offline voice; cancel mid-speech,
  press STOP, background/lock device and reopen; no late playback or stale completion.
  If offline voice unavailable, display failure without online fallback.
- STOP disables both Setup voice controls and role-request button; Resume is explicit and does
  not reactivate consented communication settings. Role request is only user initiated.
- Inspect the ACTION_DIAL with the synthetic number through preview, cancel without touching Call.
  Call screening role is optional; every actual supported Telecom call is allowed unchanged.
  No call audio capture, automatic dialing, blocking, answering or recording is implemented.
- The app itself has no INTERNET or CALL_PHONE permission. Manual external-browser handoff is
  not an agent network boundary; the system browser controls redirects outside the app.

First run trusted synthetic instrumentation (connectedDebugAndroidTest) after owner has
enabled USB debugging and authorized this computer. This checks closed speech and dialer intent
construction without speaking or launching a call. It is not a substitute for the human-entered
airplane-mode, lifecycle, platform role and permission checks above.
