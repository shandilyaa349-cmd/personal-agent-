# Bounded local calculation acceptance

This is a small deterministic calculation tool exposed through the existing owner-confirmed Local resources panel and POST /api/resources/bounded-draft. It does not change the model, the general sensitive-text policy, conversation storage, or the tool/approval system.

## Use

Set artifact byte budget to **0**, enter one explicit calculation, and approve the request. Examples:

- Calculate (145 - 23) * 3
- What is 12.5% of 6400?
- Median of 31, 11, 27, 19
- Add 35 minutes to 23:42
- Convert 22:13 UTC to UTC+05:30

Exact fractions are preserved when they do not have a short terminating decimal representation. Clock calculations are 24-hour, wrap midnight and use an explicit fixed UTC offset, not a timezone database or actual calendar event. Natural-language questions outside the exact grammar use the existing guarded model path; this tool does not claim general word-problem understanding.

The deterministic response reports provider deterministic-local, model null, execution_kind local_calculation, no_model_inference token usage zero, no artifact, no external execution and no paid requests. It is not an LLM answer. Existing artifact requests retain existing policy and model path. The grammar fully matches short ASCII calculation-only input, rejects the existing secret policy keywords/account-like patterns, bounds operations and operands (no eval, shell, code generation, network, or file access), and only displays the result to the authenticated and explicitly confirming owner. No prompt or result is persisted by this route.

## Actual Windows acceptance, 31 December 2026

Baseline source: 3686006353cedd491b929a4ffed0ef21605c618b. Baseline TestClient with the local draft provider disabled returned HTTP 400 for "Calculate 1750 + 225" (ordinary sensitive-text policy), HTTP 503 for "Calculate 42 / 7", and HTTP 503 for "Median of 31, 11, 27, 19". These are real endpoint results, not a simulated model. The separate 100-question model benchmark remains unchanged and must not score deterministic results as model-generated answers.

Candidate Windows Python runtime: 9/9 unittest methods passed in 13.155 seconds (4 new plus 5 existing role-budget). The 13 held-out calculation HTTP requests checked exact outputs and zero model calls, zero paid requests, no artifact registration and no external action. Negative tests preserved authentication, explicit confirmation, STOP, sensitive digit rejection for artifact requests, malformed calculation rejection, excessive magnitude/nesting and ordinary model fallback. Existing role-budget checks preserved model routing and generated DOCX behavior. No new browser, model or external connector was launched. Hosted web/CI acceptance remains pending. This adds a verified narrow deterministic calculation path, not a claim that the original 100 varied questions were all solved.
