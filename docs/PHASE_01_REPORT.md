# Master specification: Phase 0–1 engineering report

Date: 30 December 2026. Existing public repository: [shandilyaa349-cmd/personal-agent-](https://github.com/shandilyaa349-cmd/personal-agent-). Base commit cfb1af1e6e8002346ae6ece6d878bed074e4b74a. Isolated branch development/v0.4-core, not a rewrite. Existing running Windows v0.3.1 remains untouched. Android native source remains the prior proven v0.3.0 APK, no new Android build claim.

## Scope and references

The two provided master specifications contain the same 86 capability IDs. [FEATURE_STATUS.md](../FEATURE_STATUS.md) records them all, including gaps. The linked AGROVERSE/GlobalTrade maintenance conversations are separate projects; none of their code or tests were used as evidence here.

- [Craft Agents OSS](https://github.com/craft-ai-agents/craft-agents-oss): publicly documents a session workbench and extensible skills; upstream describes Apache-2.0 and separate third-party terms. This application uses no copied Craft code/branding.
- [Craft Anything](https://github.com/storytold/craft-anything): verified installed v0.7.0 release from prior checksum-verified artifact. Actual clean-room CLI `web-site-open` on our own local synthetic v0.4 dashboard at 1200×844, fresh signed-out profile, zero asset budget; observed page title and Headless Chromium. No rebuild of competitor site or proprietary reverse engineering, no paid AI call. Evidence: `qa-evidence/v04-craft-observed.json`.
- [ECC](https://github.com/affaan-m/ECC): research-first, test and review methodology; not installed or executed blindly because hooks can execute commands. Used same principles through separate implementation and verification scopes.
- Reviewed the user's installed Unslop design skill guidance (Damir Sokolovsky, [heydamir.design/unslop](https://heydamir.design/unslop), CC-BY-4.0 per installed skill). Original interface, restrained typography, consistent controls, accessible labels and monochrome navigation glyphs; no copy of skill content or competitor assets.
- TinyFish and Canva are external optional tools. No TinyFish API or Canva integration was configured/claimed. Local real browser fixture, no paid plan needed. See `docs/MUSE_DOT_RESEARCH.md` for public Muse/Dot references.

## What was implemented

1. Durable authenticated multi-session chat workspace: encrypted profile and messages, history, archive, rename, search, deletion confirmation, bounded context only from the same selected session, truthful unavailable model state. Model replies are draft/chat only; they never execute tool actions.
2. Profile name/language/timezone. Timezone is a preference only; existing scheduler remains UTC.
3. Original responsive Inbox, Chat, Profile and Diagnostics screens. Existing Tasks, Goals, Memory, Files, Activity, Stop and approval flows preserved. No dummy connector success.
4. Local registry and three reviewed versioned declarative skill templates. Preview produces exact typed steps, never dispatches. Existing approved workflow execution reused. No generic tool code installation or external connector credential.
5. Real optional Chromium Browser Lab, restricted to an owned temporary loopback HTML form, no arbitrary site/URL, external network denied, separate preview/fill vs one-time expiring approved submit, exact app-instance recipient and text binding, random per-fixture request header, receipt validation, STOP. General browser navigation, takeover, user sessions and real external form completion remain unavailable.
6. Hosted CI remediation: Windows actual inbox failure reproduced and fixed with direct file lstat while preserving hardlink and reparse-point protection; hosted Android SDK setup removed deprecated legacy tools install and checks only required Android SDK packages. Added optional real Browser Lab CI job. Hosted new branch run required.

## Local and observed evidence

- **96 backend tests + 24 desktop tests passed** in final local suite with actual Chromium path; previous Android source unchanged: 26 native Gradle tests and lint 0 errors / 19 warnings on v0.3.0. Do not add historical Android tests to v0.4 test total.
- Linux real HTTP persistent session/profile/archive/deletion/auth and restart smoke. Actual Qwen CPU inference in two messages: OK then mango (3.91 seconds second turn), 4 saved messages in one session and zero in separate session, zero executed tasks. Evidence `qa-evidence/v04-session-model-evidence.json`.
- Real actual Chromium browser fixture 7 tests: authenticated route, render, fill, exact approval gate, real POST/server receipt, reused/expired/cross-app approval rejected, fixture without auth denied, arbitrary URL denied, STOP. Browser test is local synthetic site, no internet or real account action.
- Real Uvicorn scheduler acceptance across actual process stop and restart after due time: one timed reminder completed; idempotency repeat returned same task ID, reminder event recorded. Evidence `qa-evidence/v04-live-restart.json`.
- Actual Windows local inbox isolated regression on owner's laptop: directory enumeration reported nlink 0, direct lstat returned 1; 9 tests passed, 1 symlink test skipped due to Windows developer mode, no failure. Existing v0.3.1 untouched.
- Next.js v0.4 TypeScript production build passed; actual Chromium E2E for existing workflow screens and new session/profile, registry, skill preview-to-approved workflow and nested synthetic browser test; model unavailable state shown honestly in browser test. Actual model tested separately above.
- Crafted source package archive test and native package inspection, not a claim of v0.4 native Windows acceptance.
- GitHub baseline run [52758928413](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52758928413) **failed**: core and web green, Windows inbox and Android SDK setup red. See `CI_REMEDIATION.md`. New hosted run pending, not fabricated.

## Master LIVE-01 through LIVE-05

| Gate | Outcome | Evidence / limit |
|---|---|---|
| LIVE-01 local agent/artifact | PARTIAL | Real Qwen two-turn session, real DOCX/EML previously on Windows, existing model plan + actual output verification; true streaming model-to-artifact chain absent. |
| LIVE-02 browser actions | PASS (synthetic scope) | Actual rendered owned website, fill, bound approval, real submission and server receipt; invalid/expired/reused/cross-instance approval blocked. No external site mutation. |
| LIVE-03 computer use | BLOCKED | v0.3.1 Windows app dispatch/file evidence exists; no paired-device permissions/takeover/revoke implementation. |
| LIVE-04 persistent automation | PASS (local scope) | Real client closure/worker stop before due/restart after due, exactly one result and duplicate idempotency returns same task ID. |
| LIVE-05 connected app + workspace | BLOCKED | Local imported EML and drafts exist; no external real sandbox account OAuth or remote receipt. |

## Start and test

Existing local launch recipes continue to work for v0.4. Optional Browser Lab requires actual Playwright and Chromium. In source Python environment:

```sh
python -m pip install -r local_agent/requirements.txt -r local_agent/requirements-browser.txt
python -m playwright install chromium
# Set PERSONAL_AGENT_CHROMIUM_PATH to the verified Chromium executable; do not expose it publicly.
python -m unittest local_agent.tests.test_browser_lab -v
```

App default remains loopback, owner-token protected. The Windows portable package bundles standard local backend dependencies and built web assets; Browser Lab optional Playwright/Chromium isn't bundled. Native live v0.4 acceptance is separate. Local service must stay on for work. No paid API, unauthorized real outreach or user data in source/evidence.

## Next meaningful batch

Streaming session model outputs with cancellation; safe PWA/device pairing (no public API port); user-authorized real connector and scoped browser navigation with a tested network/permission boundary; actual real Android device acceptance and appropriate speech/calling APIs. Add a distinct credential-vault implementation before authenticated external connector use. Do not enable a general terminal or unrestricted local file tool without isolation and explicit scopes.
