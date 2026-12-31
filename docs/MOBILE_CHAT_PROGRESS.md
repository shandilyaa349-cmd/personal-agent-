# Mobile chat and task progress

## Scope

The responsive Inbox now provides a compact session switcher and collapsible session settings and attachments at phone widths. A workspace status panel uses real dashboard/objective snapshots, including stale/offline state, recorded completed steps, and recorded result counts. It does not present workspace-wide progress as the current chat's reply or claim that an objective summary is a receipt.

While an SSE reply is generating, an owner may draft a follow-up and explicitly queue one message with **Send after verified reply**. The pending follow-up is volatile browser memory, not a server task or background job. The client only dispatches it after the prior SSE completion and exact completed assistant message ID readback from saved history in the same non-archived session. Incomplete streams, cancellation, STOP, session switch, stale history, model errors, and unmount disarm it. Cancellation or a failed verification returns the unsent follow-up to the draft; session switching retains drafts only for the life of the open Inbox. No model-generated text becomes a tool command.

A real durable background/mobile job and delivery capability is separate from this UI; this patch does not claim mobile background execution, Android acceptance, or live model inference.

## Local verification

- TypeScript `npm run typecheck`: pass.
- Node `node --test tests/chat-stream.test.mjs tests/chat-followup.test.mjs tests/pwa.test.mjs`: 10 passed, 0 failures, 0 skipped.
- Python AST parse for `web/tests/stream_browser_smoke.py`: pass.
- `git diff --check`: pass.
- Found and corrected a UI submit button regression (disabled for all streaming responses rather than allowing the explicitly queued follow-up) and two UTF-8 mojibake files from the interrupted worktree.

The existing hosted web job now runs the follow-up tests alongside the existing stream/PWA tests. Its Chromium browser-lab acceptance script additionally checks a 390x844 viewport, collapsed conversations, no horizontal overflow, an actual local Note task receipt, one exactly-once queued follow-up after verified prior history, and cancellation restoring the unsent draft. A screenshot may be written if MOBILE_PROGRESS_SCREENSHOT_DIR is supplied. That Chromium script is prepared but has not been executed locally in this recovery pass. The model fixture is synthetic, explicitly not live inference.
