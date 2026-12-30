# Owned Windows desktop editor (v0.6 development gate)

This is a deliberately narrow physical Windows capability, not general computer control.

1. Sign in to the local dashboard on the Windows computer. Open the Browser Lab page,
   then **Approved native text edit**.
2. Enter up to 120 characters of non-sensitive, single-line sample text.
   Click **Open owned preview**. A native, blank, read-only Personal Agent edit window
   opens without activating or switching focus. The web panel presents the exact text.
3. Review the displayed local Windows process/session/owned window proof, then click
   **Approve this single edit**. The backend inserts the exact approved text only into
   the edit control created by this instance and independently reads it back.
4. The dashboard shows the readback receipt and SHA-256. Use the native **Take over
   manually** button to disable all future agent writes/readback and edit the temporary
   window yourself. Close it manually or use **Close owned editor**; global **STOP**
   closes it and invalidates approval. The preview lifetime is 120 seconds; the whole
   temporary window lifetime is five minutes. Closing it discards the temporary text.

### Security boundary

The local API must be authenticated; preview/approval are app-scoped. An unpredictable,
single-use token is bound to exact text and the current owned editor ID. A mismatched
text, editor ID, expiry, consumed token, STOP or cancelled/taken-over window fails
closed. The process verifies its own Windows session, its UI thread, the direct child
EDIT HWND, and the active interactive Default desktop in WinSta0; it never accepts an
HWND, executable or filesystem path supplied by the caller. It does not use SendInput,
global keystrokes/mouse, clipboard, shell, screenshots or external app data. Its only
input is a direct native SetWindowTextW into its own verified empty read-only edit
control followed by exact local GetWindowTextW readback. No text is persisted by the
editor. The OS visible flag is not evidence of a screenshot or human visual inspection.

The preview native window is intentionally temporary. Manual takeover removes the
agent's write/read authority; no real phone transport or arbitrary device control is
enabled. A single native write that starts before STOP is an in-flight atomic
owned-window operation; the post-write STOP check refuses a completion claim if the
scope changed, and STOP closes the window. No subsequent action is replayed.

### Evidence, Dec 30 2026

**Actual physical Windows host / real authenticated loopback HTTP: PASS.** Ran
desktop/windows_editor_acceptance.py with explicit synthetic confirmation in a
separate temporary data directory and isolated backend process, never touching the
installed live app. Win32 UI thread and child process ownership proof:

- Windows session 1, PID 17196, UI thread 12724.
- Native window handle 0x2b031e, child edit handle 0x1a0632.
- Active input desktop and native visible flag: true.
- Approved text: Synthetic approved editor fixture.
- One native write and exact readback. Receipt 2b07237adfd845b39d9961a297d72f6c;
  SHA-256 05dccc4a8a17afe7dcbf25093efbcb53a9aa649002e10bab3375e98a0816c55e.
- Missing auth, mismatched input/token, replay denied; owned window closed;
  STOP closed a separate unapproved fixture and rejected its old approval even after
  resume. Eight acceptance checks passed. No external app control.

Six additional deterministic API regression tests passed locally (including exact
scope, malformed input, single-use, expiry, STOP, cancelled token, simulated native
takeover and concurrent-window denial). TypeScript dashboard typecheck passed locally.
The native Take over button's callback is implemented and its revocation rule
tested with a synthetic window; a real human click on the native button is **not
tested**. Full browser UI end-to-end and hosted CI on this revision are pending.
Actual Android device acceptance still blocked: local adb devices -l had no devices.

This gives LIVE-03 evidence for **only the app-owned local Windows editor**. General
desktop/browser takeover, remote device pairing transport, arbitrary apps, screenshots,
keyboard/mouse injection, phone control and terminal are **not enabled or verified**.

Integrated v0.6 repeated physical Windows acceptance: process 10532, Windows session 1, receipt 79b53fd31862467e97b9f9f4ba37824a, one exact native readback, same sample SHA-256, STOP and replay denied. Native human takeover and arbitrary desktop screenshots/control remain unverified.
