# Credential and model data-boundary hardening

## Reproduced gaps

- The existing llama.cpp adapter tested the literal configured bearer only. A provider could return the same credential in standard/base64url (padded or unpadded), hex or uniformly percent-encoded form, including across separate SSE frames.
- Engine key/token reads and model credential reads accepted file hardlinks; an existing external file could be adopted as an access token or model key. On Unix the old engine path-based chmod could also affect the hardlink target.
- The nonstream llama.cpp path checked only the first response choice for tool proposals.

## Changes

- A shared bounded file reader checks regular file, single hardlink, non-reparse entry, resolved path, and file identity before and after opening/reading. Unix mode tightening is on the checked open descriptor, not the pathname. No credential content is included in error strings. Used by engine token/encryption key and configured llama.cpp bearer file.
- Model input/output checks cover the literal configured bearer and bounded common reversible encodings; long prefixes (16 characters) also fail closed. Stream guard retains prefixes across frames so a split credential does not escape; failed terminal receipt stores no assistant response.
- All OpenAI-shaped response choices are checked for tool/function proposals. No tools are passed to a draft provider. No change to existing action approval scope or dispatch.

## Acceptance evidence on Windows, Dec 31

Ran source worktree directly using existing Python runtime, not a packaged old module.

- New API tests use actual local HTTP on an ephemeral loopback port and exact authenticated FastAPI draft + streaming entry points. A synthetic provider receives only the transport Authorization header, not the key in request JSON. Plain/encoded model key outputs reject with HTTP 502; split outputs release harmless text but have terminal model_unavailable and assistant=null; no credential in saved session history. Raw/base64 input fails before dispatch. Secondary-choice tool output rejects; normal draft recovers and dashboard has no tasks.
- Actual native hardlinks were created to synthetic files. Model key and engine access token adoption denied; original file content/link count/mode preserved. Ordinary engine keys create and reopen. Oversized file denied.
- Combined first model safety and hardening suite: 18 run, 17 passed, one skip (host denies symlink creation). Added encoded input acceptance: 1 passed. Strengthened terminal receipt test independently rerun: 1 passed.
- Related model budget/vault/backup/session/audit regression: 31 run, 30 passed, one expected unsupported-platform skip.

Limits: Synthetic model service, not a real local LLM or hostile provider audit. The filter knows this configured model bearer only; not all possible credentials, arbitrary encodings, or partial obfuscation. No Windows ACL guarantee or same-owner hostile process defense. No physical-device/live external-account verification. Existing I02/I06 remain partial and I03 not promoted; do not count this as complete credential DLP or sandbox isolation.

## Windows short-name compatibility correction

Hosted Windows job 163862858264 rejected ordinary temporary key paths, while the resolved-path security fixtures passed. Reproduced on native Windows with a synthetic filename: `GetShortPathNameW` returned a distinct 8.3 spelling of the same ordinary file, but the old equality-to-resolved-path check denied it. The credential reader now checks ordinary, non-reparse ancestor identities on both spellings, single-link file identities before/open/after and their stable snapshots, rather than path-string equality. Existing hardlink refusal is preserved; actual Windows directory junction parent is rejected. No fixture key path normalization or bypass was added. Local Windows focused provider, stream, key and budget suite: 33 run, 32 passed, one preexisting symlink privilege skip, zero failures.
