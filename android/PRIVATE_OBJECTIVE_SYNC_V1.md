# v1.0 private phone objective and artifact metadata sync

The existing pinned HTTPS loopback bridge and AndroidKeyStore P-256 identity are reused; the owner explicitly enrolls each exact ID. Protocol personal-agent-phone/v1 remains backward-compatible: old grants are unchanged, and the new scope names are never implicitly granted.

- objective.read:<32hex> returns only exact run ID, status, updated time and total/completed/failed counts. No project, prompt, title, plan, stage arguments/results, artifact identifiers, or objective approval/control.
- artifact.read:<32hex> returns only exact registry ID, registered status, MIME type, recorded byte count and creation time. Registry metadata is not current file integrity or download authorization. No file paths, names, contents, hashes or associated task IDs; no disk access is performed.
- One-time explicit read or selected cursor sync; maximum five grants and five reads per batch. Cursor is per device/scope and signed challenge, with exact scoped results. Deleted rows return resource_unavailable. STOP, revocation, signature, expiry, replay and loopback restrictions remain unchanged.
- The owner Settings panel needs the exact ID from the laptop's existing objective or artifact detail. Device displays only the approved IDs. Mobile cannot list, approve, execute, download or access additional resources.
- Existing exact one-use encrypted memory submission remains independent.
- Debug package com.aman.personalagent.candidate.v11 (code 11, name 1.0.0-candidate) installs side by side, preserving older versions.
- Host tests use actual local TLS, real owner-created and executed synthetic objective and generated artifact; verify changed/unchanged cursor behavior, minimal response keys, cross-resource denial, replay, STOP/revocation and deleted resource. This is host evidence, not physical phone acceptance.
- The opt-in disposable hosted Android emulator fixture now additionally verifies the actual Android client can receive completed objective and registered artifact metadata, exact own memory task receipt and the unchanged second sync. Only a passing real CI run proves that path. No real WhatsApp, phone calls, recording, personal data or physical phone claims. ADB reported no connected physical phone during local checks.
