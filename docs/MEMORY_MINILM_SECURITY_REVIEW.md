# Independent review: personal facts and local MiniLM

Reviewed the merged source at `e92b0a19aaa21539a6a3a0ff20b904a8e83e7dfe`
against the tested implementation commits `911e37c` and `8e32215`.
The memory fact/semantic modules and UI were unchanged by integration; the
merged app adds an owner-authenticated audit journal and generic encrypted
events. No private user content was accessed.

## Confirmed boundaries

- Personal facts are owner-authenticated explicit assertions. A conflicting
  value remains unresolved, and a correction requires the exact latest
  revision and a reason. The normalized subject lineage is HMAC-bound; each
  revision/source/decision is bound into its encrypted receipt. The selected
  message must be user-authored, non-project, contain the exact approved
  value, and still match its original SHA-256/offsets before use.
- Global personalization is default off and decrypts automatic facts only
  after explicit opt-in. Project-linked conversations suppress global memory.
  Unresolved/invalid/unavailable lineages do not become prompt content; a
  matching obsolete free-form memory is suppressed when a keyed correction
  exists. Personal fact history tamper causes a fail-closed automatic context.
  Audit activity contains generic change descriptions, not fact values.
- Encrypted backup validates fact receipts. Selective memory reset removes
  both personal and project fact histories; conversation reset removes the
  complete session-sourced personal lineage, including later corrections,
  preserving independent manual histories. Restore disables personalization.
- MiniLM uses only exact local public model/runtime assets (Apache-2.0
  Mozilla MiniLM Q8 model; verified official existing llama.cpp CPU archive).
  Its cache is outside the user workspace/resettable data. Model and runtime
  bytes are copied and checked before launch; archive member paths and binary
  layout are bounded. No automatic network download, paid service, or
  remote model fallback.
- Each query is an independent authenticated loopback-only process. It uses
  one worker, an available-physical-memory floor of 1 GiB, a Windows Job Object
  with 256 MiB process-memory limit and one child, a private transient key,
  fixed typed endpoints, bounded chunks/deadline/digest and vector validation.
  The chosen project's exact source snapshots are verified before and after
  inference. Query content is not embedded in command-line flags or logs.
  A result is published only after actual child process exit.

## Review corrections and evidence

Readiness previously read an HTTP health body without a separate cap. The
review patch now caps raw identity responses (4 KiB health, 256 KiB normal
responses) and rejects unexpected transfer encoding before reading. If an
owned process cleanup cannot be verified, the worker slot remains held
rather than allowing another local embedding process; there is no success
receipt under that failure.

After the hardening, **10/10** relevant tests passed in **14.469 seconds** on
the actual connected Windows laptop, including the real MiniLM project
paraphrase search with no lexical match, exact source digest/offset,
project isolation, verified child exit, response cap, malformed vector/hash,
unsupported platform/low-memory refusals, genuine cross-conversation fact
correction and prompt readback, encrypted backup/reset and tamper denial.
Pre-test physical available memory was **1,543,604 KiB**. No running Qwen
process was stopped; no new generative model was loaded. Earlier focused
memory/retrieval/backup regressions passed 28/28.

## Limits

The model is English MiniLM, not a multilingual/general reasoning model.
Keyed fact reconciliation is explicit and deterministic; it does not infer
all contradictions from arbitrary free-form conversation. Owner access is
the app's security boundary, not a hostile same-owner Windows process or
multi-user tenant sandbox. The loopback process is fixed-function with
verified assets; this is not an OS firewall/VM for arbitrary model code.
Resource limits and measured free RAM do not establish machine-wide quotas
or measured peak process RSS. Integrated browser/package acceptance is a
separate gate. No production parity or broader feature claims are inferred.
