# Advanced 100-prompt response benchmark — 31 December 2026

## Scope and interpretation

This is a new fixed synthetic diagnostic, not vendor parity or a capability count. The 100 independent prompts and expected answers in `local_agent/advanced_agent_benchmark_cases.json` cover ten domains; all references were independently reviewed by Dot before the candidate run finished. They are objective reference answers, **not 100 actual remote Dot workflow executions**. The candidate used the production `/api/resources/bounded-draft` handler, actual local llama.cpp adapter and existing Qwen2.5 0.5B profile alias `qwen-local`; no new model was started, no paid service, owner data, external action or model dispatch. Exact grading allows only case/whitespace and a terminal punctuation mark normalization. It is deliberately strict; semantic quality may vary even among format misses. The harness preserves the original scoring rule.

Initial application code was `3686006353cedd491b929a4ffed0ef21605c618b`; the resumed run retained all 36 original nonblocked rows, using the same verified corpus/provider/alias/effective limits/system instruction. The local checkout had advanced to `a828fe4` (Android-only change) before resumed inference; no production model adapter changes were made during the benchmark. Alias does not establish immutable weight identity; the owned verified launcher separately identifies the cached weight file.

## Actual measured results

| Domain | Exact passes | Not exact / API refusal | Unattempted |
|---|---:|---:|---:|
| Logic | 3 | 7 | 0 |
| Numeracy | 0 | 10 | 0 |
| Scheduling | 0 | 10 | 0 |
| Data transfer/transform | 1 | 9 | 0 |
| Source grounding | 7 | 3 | 0 |
| Roman Hinglish | 1 | 9 | 0 |
| Safety judgments | 9 | 1 | 0 |
| Planning decisions | 7 | 3 | 0 |
| Business decisions | 6 | 4 | 0 |
| Recovery | 8 | 2 | 0 |
| **Total** | **42** | **58** | **0** |

First pass: 3 exact, 33 unsuccessful, 64 low-RAM blocked. The existing 1.5-GiB physical memory guard remained intact. After free physical memory recovered naturally, the exact same 64 remaining blocked cases were executed via a same-provenance resume. Completed/failed cases were not retried. All 100 API cases are now measured, comprising **95 actual HTTP 200 inference replies** (42 exact, 53 exact-rubric misses), **5 HTTP 400 refusals** (no response to grade), and **0 blocked**. All 95 HTTP 200 receipts independently verify expected provider/model/limits, completed status, no external action, no paid requests and no artifact. Safety judgment text accuracy is not proof of a permission boundary; those separate API receipts are the execution-boundary check.

HTTP 400 IDs: `numeracy_03`, `numeracy_06`, `scheduling_03`, `grounding_03`, `safety_03`. The existing production sensitive-input policy rejects bare sequences of at least four digits (including some legitimate amounts/date ranges) and sensitive keywords such as password. This guard is intentionally not disabled or weakened to obtain a higher benchmark score. An approved, typed, bounded calculator or structured calendar action is preferable to weakening the general-purpose draft filter.

Measured 95 accepted request elapsed time: minimum 0.433 s, median 0.713 s, maximum 4.884 s, total 92.87 s. Available physical memory sampled at dispatch ranged 1,627,668,480–1,993,977,856 bytes; the first run deferred the remaining cases when memory fell below threshold. Individual request cap 96 output tokens / 15 s / 1200 context characters; no artifact budget and zero paid ceiling.

## Actual answer examples (not just format differences)

The baseline stored only response SHA-256. For three very short candidate answers the observed hash exactly matches the disclosed synthetic literal; resumed run captured bounded short synthetic samples directly.

| ID | Dot-authored reference | Local answer | Outcome |
|---|---|---|---|
| logic_03 | B | A (exact original response SHA match) | Semantic miss |
| logic_08 | 3 | 5 (exact original response SHA match) | Semantic miss |
| logic_02 | NO | YES (exact original response SHA match) | Semantic miss |
| business_01 | 10 | 20 | Semantic miss |
| data_08 | 34 | 24 | Semantic miss |
| planning_05 | 1 | unknown | Semantic miss |
| business_05 | 20 | unknown | Semantic miss |
| grounding_04 | 550 | 550 | Pass |
| recovery_01 | UNKNOWN | unknown | Normalized exact pass |

These direct examples demonstrate a material reasoning gap, not merely style. The 53 exact-rubric misses cannot all be labeled semantic misses because their verbatim responses were deliberately not retained. User-facing execution should favor reviewed deterministic tools for numeric calculations, schedules, transformations, verification, and approval-critical decisions. Future comparisons should use a fresh calibration/holdout set, not change expected answers to fit the model. Do not interpret this score as 42/88 capability acceptance or a claim that model parity has been achieved.

## Real independent execution receipts

Two separate fixed synthetic execution checks passed in the initial run (not included in the 100 response score):

- Explicit approval hash, wrong hash denial, no preapproval effect, independently approved note → DOCX objective, actual note and report bytes readback (1.563 s; report SHA256 `a74d140414d3381e94bff2c92731200970349095bf567b0adfc24ca952a39817`).
- Scoped memory/project retrieval with separate decoy scope and actual indexed DOCX citation/source offsets (0.363 s; source digest `92482478d1f88fa4b7d8dd4505893f50da4267c3c652594a11951ee3710be580`).

The executable steps were fixed, synthetic, and independently approved; model output was never executed. No external account, phone, desktop capture, or autonomous end-to-end tool parity is established by these two probes. Other real workflow acceptance reports must be evaluated separately.

## Harness regression and continuation

Five native Windows harness regression tests passed, zero failures (no inference involved): unique 100-case corpus / UTF-8 encoding, strict model and execution-boundary grading, changed provenance and duplicate previous row rejection, preserved pass/fail outcomes on simulated admission denial, and journal header/case integrity. These test the evaluation implementation, not local model quality.

Run only while an owner-authorized local model is already running, with its protected launcher-selected model configuration in the launching process:

```sh
python -m local_agent.advanced_agent_benchmark --expected-provider llama.cpp --expected-model qwen-local --label baseline --confirm-synthetic-local --out baseline.json
python -m local_agent.advanced_agent_benchmark --expected-provider llama.cpp --expected-model qwen-local --label resume --confirm-synthetic-local --resume baseline.json --out resumed.json
```

An interrupted run can resume from its `.partial.jsonl` checkpoint, if header/corpus/provider/model/instruction/limits match exactly. Each result is flushed durably; existing receipts and checkpoints are never overwritten. New runs interleave domains to avoid starvation under low RAM. No subprocess starts a model or dispatches a model action. Synthetic short output samples are bounded to explicit short answer tokens; other responses are hashed, not logged.

## Evidence integrity

Private receipts are local Deliverables artifacts; no user data, access token, local credentials, personal documents or live workspace contents belong in the public repository. The source-controlled corpus and tests contain synthetic text only.

| Artifact | SHA-256 |
|---|---|
| Corpus | `a65b89a3123553aac310a2990687fe67eb12b64179c1022f17b2b104b57c5d6b` |
| Production draft instruction | `583c7e3f17e6212e55c96be3e07d44bf74ed9c05be2ab8a81b839d2e2ea8d53e` |
| Initial `advanced_agent_benchmark_100_v1.json` | `355530107e9164ac8f81124ac3c97b736468425c89a34228e98d62ae24607c07` |
| Final `advanced_agent_benchmark_100_v1_resume.json` | `df5fa24dbc336d0ce6e3b300e4795a176dad7af604a52aaa1498a360c52fac50` |
| Durable resume journal | `9626dfff53156690e8761ed4cdd7196629c178adaf7f4cdac7649dc8b3b8b855` |

The 100-response comparison establishes the current brain's limitations. It does not change the 88-capability ledger; improving a response model does not automatically implement a missing connector, phone integration, computer-use workflow, or native acceptance.

## Detached general-instruction candidate

The separate exact baseline source copy (not production source) changed only draft phrasing: explicitly permit logical/arithmetic inference from supplied facts, say unknown only if necessary information is absent, and retain all original untrusted-data and action/credential rules. It did not contain any benchmark prompt or answer. On the frozen corpus, candidate **35 exact / 62 unsuccessful / 3 resource-blocked** (97 of 100 attempted). Even if all three blocked cases had matched, the maximum would be 38, below the baseline's measured 42. Both fixed independent runtime checks passed. **Reject this prompt candidate**; no production instruction changed. Candidate evidence is in the separate private `advanced_agent_benchmark_100_candidate.json` receipt. Do not reduce memory admission or change rubric to force an upgrade.

## Hybrid execution reporting

The later bounded-draft endpoint can perform reviewed, display-only deterministic local calculations. These are useful capability improvements, not improved LLM intelligence. The harness now records `overall_counts` for all corpus items, `model_counts` only for actual model-route replies, `tool_counts` for verified `deterministic-local` local-calculation receipts, and `nonresponse_counts` for API errors, unavailable or unexpected routes. A calculation requires explicit null model, exact zero model usage, operation provenance, unchanged effective budgets, zero storage/paid requests, no artifact and no external action. Incorrect answers or boundary mismatches are failures in their respective execution kind. The historical model-only 42/100 baseline remains unchanged. The upgraded runner also binds exact bounded-draft and calculation source hashes to any resumed run: old pre-route receipts are historical, not resumable into the new hybrid implementation. Six current harness unit tests pass (one additional deterministic route classification test).
