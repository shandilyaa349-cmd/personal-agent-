# Personal Agent Android (new separate app)
This package is independent from ANSU and the earlier communication app. Source includes the reused permitted communications modules and new local task, note, memory and reminder tools.

Open the Agent tab on launch. Examples:
- `task: Review budget` creates an encrypted task; mark it done yourself.
- `remember: Prefer morning calls` or `yaad rakho: Monday meeting` adds an encrypted memory.
- `note: Questions for seminar` creates a local note.
- `remind 5 minutes to stretch` uses WorkManager; notification timing is best effort. View/cancel in History. Allow notification permission for delivery.
- STOP (or `ruko`) disables capture/replies/call observation and cancels scheduled reminder work. Resume is explicit; enable communication permissions separately. Tasks are retained until deleted.
- Commands outside the limited deterministic router are unsupported. No automatic third-party action or LLM inference, no Internet permission, and no fake external success.

Android Studio: open this directory. JDK 17, SDK 36, Gradle 8.11.1. Run `./gradlew testDebugUnitTest assembleDebug lintDebug`. Never copy build caches, SDK paths, or debug signing keys. The debug APK is not a production release. Real WhatsApp, Android permissions, voice, reminder timing and SIM screening require a physical test phone and consenting test contact.

## v0.2: approved device actions
Use the Agent tab; type the command or tap **Speak command offline** to produce editable text. Tap **Run / review command**, inspect exact target, then **Approve**. Android handles the subsequent action. No activity completion is assumed.
- `open settings` / `settings kholo`: launches Android Settings.
- `open calculator` / `calculator kholo`: opens an installed calculator if available.
- `open https://example.com/jobs`: hands a public-shaped HTTP(S) URL to an Android app; no network request by this assistant. DNS, redirects and the selected app's behavior are not verified. Local/private-shaped URL forms, ports, query/fragment and sensitive paths are rejected.
- `dial +919876543210`: opens dialer only; never places a call. A number is shown for manual approval and not saved.
- `export txt: meeting notes`: prompts for exact approval, then the system document picker. The resulting plain UTF-8 text is not encrypted and may be written to whichever provider the user chooses (including cloud). No document upload by this app.
- `plan: Review budget | Draft report`: previews a 2–8 step checklist; approval saves separately markable encrypted tasks locally. No steps executed on their own.
- STOP dismisses pending approval and clears any pending document export; cannot undo the user's activity in another app.

## v0.3: focus dashboard and approved extra tools
- Agent is the first tab. The dashboard uses actual local task/reminder counts and task completion progress. Filters show all/open/done/notes & memory.
- Tap a quick action to prefill an editable example. Nothing runs on shortcut tap. Review the command and approve device handoffs explicitly.
- `open calendar` opens an installed calendar app. `event: Team meeting` opens a calendar event draft; choose date/time and save in Calendar. No invitations are sent by this assistant.
- `timer 5 minutes` hands a 1–60 minute timer to the installed Android clock. The selected clock may show confirmation or start it. Agent cannot verify the timer elapsed.
- `maps: Gateway of India Mumbai` opens a map query using a selected app; that app may use the network. No user location is collected by Personal Agent.
- Checklist steps are saved with numbered labels and ordered timestamps. Finish each task manually.
