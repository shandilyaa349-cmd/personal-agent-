# A04 - Reviewed local specialist inference
Base: b5dc2bf. Windows isolated temporary app workspace, existing authenticated local llama.cpp server (qwen-local, loopback port 18087). No secret was printed, no additional model process was launched, no existing app state was changed.

## Actual acceptance
Private application API created a reviewed objective, returned awaiting approval, accepted exact plan hash, scheduled analyst/critic sequentially under shared model admission, independently verified both returned draft SHA-256 values and verified generated DOCX content and checksum. Both real requests were handled by the configured local model. No external tools, executed actions or verified external facts were claimed.

- Available RAM immediately before: 1,649,172,480 bytes; after: 1,578,045,440 bytes.
- Analyst completed at 7.21 s, critic completed at 15.51 s, report completed at 16.02 s.
- Analyst prompt SHA-256: 12da85f29bd363c42a31251675766f4bad07aefbf714335318ae3d39c0624da1.
- Analyst draft SHA-256: 8cb30a3354b3857d8956e18d0589f56baed125e55cda20fdba4f406170738659.
- Critic prompt SHA-256: 8c214b655ddeb279d183d53a30c42bba9b6ae316eecb5fc260d8f24207f2598a.
- Critic draft SHA-256: 21f262442306d17c6e83be2f34003a076b9ad8976384fcfae747395136feef19.
- Generated report SHA-256: b52fb85f23e3a7043b50fcea567ea442d202b1e2fa5c34a977a660977958f331.

Two advisory drafts were distinct, non-empty and relevant, providing one benefit and one downside of a three-step checklist. The report reproduced both drafts with explicit unverified/advisory labels.

## Regression evidence
Eight tests from test_objective_reasoning and test_objectives passed in 18.324 s. Four new stream test fixtures prove cancellation/cleanup and late-output rejection, low-RAM admission deferral, structured receipt/report behavior, and invalid roles/absent model fail closed; those fixtures do not establish genuine model inference. Genuine inference completed separately above.

## Limitations
Both roles share one configured small language model and model admission slot, not separate model weights or independent external tool sandboxes. The model cannot invoke any tools. There is no claim of independently fact-checked reasoning, broad model expertise, autonomous unsupervised external work, native UI acceptance, or 88/88 feature completion.
