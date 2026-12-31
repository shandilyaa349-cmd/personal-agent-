# Advanced 100-prompt hybrid benchmark results — 31 December 2026

The fixed 100 synthetic prompts and exact reference rubric are unchanged. The same already-running local Qwen2.5 0.5B llama.cpp configuration was tested using the production bounded-draft endpoint, a disposable workspace, a 1.5 GiB physical-memory guard, zero paid ceiling and no external actions. Dot-authored references are expected answers, not executions of 100 remote Dot workflows. These are response-task scores, not the 88-capability ledger or proof of general agent parity.

| Exact source | Exact /100 | Model matches / replies | Deterministic exact / replies | API refusals | Blocked |
|---|---:|---:|---:|---:|---:|
| `3686006353cedd491b929a4ffed0ef21605c618b` (baseline; Android-only resume) | 42 | 42/95 | 0/0 | 5 | 0 |
| `7290c6e96138e0d52a9310d77c5a7a894a090d72` | 41 | 40/92 | 1/1 | 7 | 0 |
| `0cbc484cf8d043f1b4e3e67196690b43f249fc83` | **48** | **41/88** | **7/7** | 5 | 0 |

The current overall result rises seven points from the preceding run and six from the original model-only baseline. Six additional deterministic responses are verified. The general model prompt did not change; stochastic variation in individual model answers should not be treated as causal reasoning improvement. Forty-seven actual model replies still miss the exact rubric; five other API requests are refused. Numeracy natural-language stories remain 0/10; scheduling is 5/10, versus 0/10 in both earlier runs; data is 3/10, versus 1/10 and 2/10. The strict expected-answer rubric has not been relaxed.

## Real local tool evidence

The exact date/scheduling/data extension is `21f0b6f298f33e8920d540e99e659cc1108fd1f5`. The latest 100-case run independently executed seven calculator-route responses, each HTTP 200, exact answer hash match, provider `deterministic-local`, model null, zero model tokens, expected effective limits, no artifact, no payment and no external action.

| Case | Actual operation | Exact answer | Elapsed |
|---|---|---|---:|
| scheduling_01 | clock-offset | 15:00 | 0.065 s |
| scheduling_02 | clock-finish | 00:20 | 0.060 s |
| scheduling_04 | clock-latest-start | 16:40 | 0.407 s |
| scheduling_05 | clock-recurrence | 10:10 | 0.055 s |
| scheduling_07 | clock-offset | 04:15 | 0.065 s |
| data_03 | json-field | `{"city":"Thane"}` | 0.061 s |
| data_08 | list-median | 34 | 0.056 s |

The six newly passing operations are verification of general bounded tool grammar, not hardcoded benchmark answers. Independent calculation acceptance in [BOUNDED_LOCAL_CALCULATION.md](BOUNDED_LOCAL_CALCULATION.md) separately records 48/48 held-out exact HTTP vectors (13 earlier + 35 new), six calculation regression methods plus five existing role-budget methods (11/11 total), with negative authorization, persistence, STOP and sensitive-input checks. These 48 held-out vectors are not part of the 100 score. The prerequisite decision extension `84ca79b664695e2c75877daaaa9f622f3241e315` separately passed 23 native regression tests and local report readback ([REVIEWED_PREREQUISITE_DECISIONS.md](REVIEWED_PREREQUISITE_DECISIONS.md)); it is not counted as a model response improvement.

## Runtime and boundaries

All 95 HTTP 200 responses in the latest run verified their applicable execution boundary. Five 400s were explicit sensitive-input rejections, not model replies. Two independently approved fixed synthetic runtime workflows passed: exact note to DOCX with wrong-approval denial, no preapproval effects, real report readback (0.965 s), and scoped source retrieval with exact citation verification (0.267 s). These separate runtime checks are not counted in the 100 prompts. Actual 88 model-response latency: 0.427 s minimum, 0.5975 s median, 3.467 s maximum; available physical memory sampled 1,855,074,304–2,011,795,456 bytes. No memory admission deferrals occurred in this run.

Source provenance SHA-256:
- Fixed corpus: `a65b89a3123553aac310a2990687fe67eb12b64179c1022f17b2b104b57c5d6b`
- Unchanged draft instruction: `583c7e3f17e6212e55c96be3e07d44bf74ed9c05be2ab8a81b839d2e2ea8d53e`
- Bounded draft route: `d3e4a42f3f59e56330e2da4043afb18ba99a9188025ba605e1beaa6a76e53aee`
- Extended calculation source: `f1e77a4717cceedef5aca63644bbc90e280deb476ccf99ddf8c61060324f4c33`

The earlier model-only diagnostics remain in [ADVANCED_AGENT_BENCHMARK_100.md](ADVANCED_AGENT_BENCHMARK_100.md). No change to authorization, hardware acceptance, connector status or capability ledger follows automatically from this score. Next improvements should use reviewed general extraction, typed calculation/decision routes and independent held-out tests, not benchmark-specific answers or weaker secret controls.
