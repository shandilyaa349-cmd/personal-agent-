# Android companion actual UI acceptance

Four new real platform acceptance tests run under the existing explicit personalAgentFixtureOnly flag on the disposable API33+ emulator, exact candidate v13. They exercise MainActivity and native Android handlers through Compose semantic control actions and native system UiAutomator instead of fabricating an action outcome.

- Settings: typed command, explicit review, cancel stays in candidate, second fresh approval opens actual com.android.settings, return without changing settings, app reports handoff only (not action completion).
- SAF export: explicit reviewed synthetic document opens the actual system CreateDocument picker; Back cancels and visible result confirms cancellation. No save, directory selection or real data accessed.
- Microphone: require initial permission denied, explicit unmute/request, actual Android permission controller, tap Don't allow. Verify denied permission, visible VOICE MUTED and denial message. No microphone recognition or speaker output started.
- Call screening: fresh candidate without role or listener. If platform supports role, request and cancel system chooser (or actual system denial); otherwise verify unavailable. Never grant role, place calls, observe real call metadata or read notifications. Verify role absent, observation disabled and events empty.

These tests are scoped to emulator-owned UI/system handoffs and cannot prove physical phone audio, reliable on-device models, SIM/WhatsApp call capture, external app completion, background microphone, or personal notification handling. No physical/laptop emulator started locally. Local authorized ADB list empty, Java unavailable, so hosted instrumentation run remains required. No fake passing evidence.

After initial hosted failures at pre-OS controls, candidate-side interactions use stable nonvisual Compose test tags, editable-text replacement and actual semantic button actions, with explicit lazy-list scrolling. OS permission denial requires a real permission-controller-owned deny button even when it overlays the candidate rather than changing the foreground package. Re-run required; no earlier failed results are reclassified.
