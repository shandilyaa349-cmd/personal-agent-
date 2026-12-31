# Reviewed prerequisite decisions

Exact baseline 7290c6e96138e0d52a9310d77c5a7a894a090d72 returned HTTP 400 Unsupported explicit objective commands for a held-out inventory prerequisite workflow (packaging met, origin unknown, select a corresponding local note then generate a report). This is a concrete workflow gap rather than a request to hardcode benchmark answers.

## Actual feature

The existing approval-bound objective planner now accepts explicit owner-stated prerequisite reviews; no model inference or tool-call improvisation is involved. Type: verification stage with args {kind:"requirements", mode:"all"|"any", checks:[{name,state,evidence?}]}. States are met / not_met / unknown. The bounded list requires 1–12 unique safe names; optional owner evidence remains labeled as owner-supplied, not verified. ALL returns not_met if any known unmet condition exists, unknown if no condition is unmet but one remains unknown, otherwise met. ANY returns met if any condition is met, unknown if no condition is met but one remains unknown, otherwise not_met. A completed evaluation is not the same as a met condition.

Example user input for the One-prompt objective field:
    workflow: review requirements: all | packaging=met | origin=unknown; if stage_1 requirements met: note: Ready for next local review; if stage_1 requirements unknown: note: Confirm missing origin; report: Shipment evidence review

The existing plan hash and approval guard remain required. Predicate branches can select only local notes/reporting, not research, communication, scheduling, credential access, or other tools. Unsupported conditions, missing/incorrect direct dependencies, malformed receipt, duplicate label, secret-like input and unexpected fields fail closed. No implicit authorization, externally sourced facts or external actions are asserted. Both claiming and execution validate the prerequisite receipt against a deterministic recomputation; other existing static findings gates retain their requirements.

## Native test and evidence

On Windows, actual FastAPI application endpoints, approved durable objective worker, local artifact download and byte verification were used. 23 tests passed, no skips/failures (36.363 s): prerequisite review held-out tests, existing natural objective planner, existing objective tests, existing conditional workflow tests. The new tests cover all six ALL/ANY decision combinations, actual any/met, all/not_met, any/unknown receipts, actual no-approval effect and wrong hash denial, correct branch note and DOCX, rejection of blocked gate-to-other-tool cases, and fabricated/tampered authorization receipt denial.

A further independent synthetic exhibit-preparation workflow used explicit ALL of display area=met, safety sign=not_met, lighting=unknown; actual decision not_met. Stage states: completed, skipped, completed, skipped, completed. Exactly one branch file read back: Resolve missing safety sign. Underlying claims independently verified=false, authorization granted=false, owner-supplied assertion basis. Input SHA256 4f9157a51c106996e7a540b19fba9896e4f6c4d8ccce440725b0fb03bf335aa7. Actual report 1362 bytes, SHA256 fdb0919ec27c6795626a566fdccb8e599d4736ba811b58ca99d5c13cac26e047; independently parsed report contains the not_met safety-sign evidence. No model started, no personal data, no external activity.

## Interpretation

This is a reusable deterministic decision-and-local-report tool, not improved general LLM reasoning. No change to frozen 100-question benchmark corpus, expected answers, scoring or 88-capability count. The exact benchmark's arbitrary prose is not claimed to route automatically. Hosted CI and installed UI acceptance must be established on the integrated branch.
