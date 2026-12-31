# Durable reviewed objective-to-conversation delivery

The One-prompt objective form now offers an optional local conversation
destination. Select a conversation in the **same project**, or an unlinked
conversation for a general objective. The preview displays its identity, and
the exact objective approval hash includes the destination. No tool executes
on preview. Existing objective plans that do not request delivery retain their
original hashes and behavior.

The existing local scheduler runs the approved bounded workflow independently
of the web panel. On terminal completion or failure it sends one encrypted
local assistant-message receipt to the selected conversation, atomically with
the persisted delivery message ID. The receipt contains the real stage-state
counts, locally registered artifact IDs whose returned digests and sizes match
the registry, and only reviewed checklist items that match the actual result.
The detailed Objective panel retains full receipt and artifact history.
The conversation message is an actual durable local chat record, not a
live-model response or an external message. Never includes copied retrieved
memory, arbitrary model/public text, external connector results, or credentials.

The destination is checked at creation, approval, and delivery. Cross-project
routing, archived/deleted destinations, STOP/review epoch changes and exhausted
message capacity fail closed. If a regular chat reply is pending, delivery
waits and retries via the durable scheduler; normal app restart can recover
that delivery. Backup/restore or STOP invalidates the old approval epoch.
The inserted chat message and delivery marker commit together; repeated ticks
or reopen do not duplicate it. Cancellation never sends a terminal assistant
message. Device/network notification and arbitrary unattended model tool
execution remain out of scope. The local backend must be available; laptop
shutdown is not claimed to leave workers running.

Native acceptance uses actual ASGI application and its background scheduler,
real checklist and DOCX stages, artifact download/readback, database reopen,
exact stage counters, scoped delivery and repeat-tick deduplication. It does not
simulate task progress or model output. Physical phone receipt, live headed UI
acceptance and separate external worker deployment are not covered by this test.
