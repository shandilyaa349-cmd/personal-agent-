# Android companion actual UI acceptance

Four new real platform acceptance tests run under the existing explicit personalAgentFixtureOnly flag on the disposable API33+ emulator, exact candidate v13. They exercise MainActivity and native Android handlers through UIAutomator instead of fabricating an action outcome.

- Settings: typed command, explicit review, cancel stays in candidate, second fresh approval opens actual com.android.settings, return without changing settings, app reports handoff only (not action completion).
- SAF export: explicit reviewed synthetic document opens the actual system CreateDocument picker; Back cancels and visible result confirms cancellation. No save, directory selection or real data accessed.
- Microphone: require initial permission denied, explicit unmute/request, actual Android permission controller, tap Don't allow. Verify denied permission, visible VOICE MUTED and denial message. No microphone recognition or speaker output started.
- Call screening: fresh candidate without role or listener. If platform supports role, request and cancel system chooser (or actual system denial); otherwise verify unavailable. Never grant role, place calls, observe real call metadata or read notifications. Verify role absent, observation disabled and events empty.

These tests are scoped to emulator-owned UI/system handoffs and cannot prove physical phone audio, reliable on-device models, SIM/WhatsApp call capture, external app completion, background microphone, or personal notification handling. No physical/laptop emulator started locally. Local authorized ADB list empty, Java unavailable, so hosted instrumentation run remains required. No fake passing evidence.
