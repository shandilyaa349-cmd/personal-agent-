# E06 — owner-controlled saved-memory personalization

Default is OFF for both newly created and existing workspaces. The prior release did not automatically inject global saved memories. Enabling this setting is an explicit owner opt-in, persisted in the existing local SQLite settings table. The owner can disable it at any time, including while STOP is active; this changes no permission or execution state.

Owner bearer-authenticated API:

- GET /api/memory/personalization returns enabled, scope and explicit management availability.
- PUT /api/memory/personalization accepts exact strict JSON { "enabled": true, "confirm": true } or false. No extra fields or untrusted origins. No token disclosure.
- Memory UI exposes the current setting, a checkbox/enable button, and a direct disable button. Explicit inspecting/editing/disabling/deleting, explicit List memories and search remain unchanged.

When enabled, ordinary local session chat and /api/chat inspect at most the most recent 100 enabled global memories with explicit Remember-task provenance. The small lexical relevance filter selects at most three complete relevant facts, bounded to 500 characters and existing model history budget. Each is labelled untrusted data rather than instructions. Sensitive and legacy-unverified records are excluded. When OFF, this automatic retrieval path returns before reading/decrypting memory. Project-linked chats never get automatic global memory, even when ON. Explicit project-scoped retrieval remains unchanged. Draft-only /api/ai/draft, objective/model planners and tool execution remain independent and receive no automatically retrieved global facts.

It is not a session-history deletion, full semantic memory system, or blanket suppression of facts that the user explicitly includes in their prompt. Previous conversations and copied results can contain earlier disclosed facts and are not rewritten or erased; preexisting in-flight prompts may already contain them. Cancel active work separately if needed. New prompts use the latest saved setting. Encrypted restore creates a stopped workspace with personalization OFF; selective memory reset also disables personalization. No cloud inference or model execution claims.

Evidence: owner-auth API strict field confirmation/rejection, untrusted origin rejection, reversible persistence, per-item disabled/excluded plus edited/deleted state, relevance and project isolation, captured real assembled nonstream/SSE prompt passed to deterministic provider fixtures, explicit project memory retrieval, encrypted backup restore and selective reset. Provider output is synthetic in the prompt-boundary tests, not a live LLM reasoning result. Existing inspect/edit/delete/per-item tests cover encryption and revision checks. Browser rendering of the newly wired setting remains for integrated frontend acceptance.
