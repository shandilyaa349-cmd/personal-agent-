# Private phone background chat (candidate)

This adds an opt-in, exact one-session scope bundle: `chat.submit:<id>`,
`session.read:<id>`, `chat_progress.read:<id>`. The desktop owner compares the
phone key and TLS certificate, approves the exact bundle, and transfers the
signed offer. The phone signs the message SHA-256, request ID, device ID,
scope, expiry, nonce, and pinned certificate claim. The phone uses only the
existing USB-reverse loopback TLS endpoint. No public port, owner token,
arbitrary tools, side effects, external connectors or phone background sync.

The desktop atomically stores the encrypted prompt and pending user turn,
returns a queued receipt, and admits a separate bounded background draft job.
A disconnected phone socket does not cancel the laptop job. A fresh signed
sync shows exact progress and recent conversation messages; the app renders
those in bubbles and never claims an unreturned result. Repeating the same
request ID and digest is idempotent. An altered digest or session is rejected.
Desktop STOP, revocation or cancellation withholds uncommitted late replies.
Laptop restart rotates TLS identity, interrupts unfinished jobs, and requires
fresh pairing; it does not automatically revive old device work. Authentication
and pending jobs are excluded from backup restoration.

## Dec 31 evidence

- Actual Windows loopback TLS + P-256 signing, independent host queue, phone
  connection closed/reopened, synthetic deterministic model adapter: PASS.
- Four final focused tests passed: exact receipt/replay/scope/readback;
  tamper/revocation; immediate STOP/resume; exact grant and sensitive text.
- Initial regression (mobile background, phone bridge, streams, sessions):
  29/29 passed. One existing bounded graceful TLS shutdown warning emitted.
- Kotlin signed protocol vector tests added. Hosted Gradle compilation and
  Android emulator execution remain to be run on the integrated commit.
- No local model or physical Android phone acceptance in this worktree.
  An actual socket and database were exercised; a deterministic test adapter
  is not genuine LLM inference.
