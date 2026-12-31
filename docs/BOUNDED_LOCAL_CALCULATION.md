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

## Date, scheduling and data extension (31 December 2026)

Detached baseline 7290c6e96138e0d52a9310d77c5a7a894a090d72, same display-only route. New forms include:

- Add 2 days to 2028-02-28; 3 weeks before 2031-01-10; Days between 2028-02-28 and 2028-03-04; Weekday of 2027-01-01. These use Gregorian 1900-2100 dates, absolute day differences (not inclusive counts), bounded offsets of at most 3660 days.
- Minutes between 09:17 and 14:09 same day; Duration from 22:43 to 01:05 next day; Add 2 hours 37 minutes to 22:49; A meeting begins at 18:19 and lasts 43 minutes. End time HH:MM only. Earlier final clock without an explicit next-day interval is refused. Durations are at most 24 hours.
- Latest start for 07:15 deadline with 1 hour 35 minutes of travel; Event at 17:42 UTC; local offset UTC+02:30. Local time HH:MM?; 12th occurrence starting 10:00 every 15 minutes; Finish time starting 20:05 after sequential durations 35 minutes, 2 hours, 15 minutes; Overlap minutes between 09:12-11:47 and 10:45-13:50. These operate on explicit clock arithmetic, not actual calendar events; UTC offsets are explicit, not inferred from a timezone label or DST; recurrence returns the time-of-day for that occurrence, not a date. Overlap requires two same-day intervals.
- Sort descending values 8, -12.4, 1009, 8.2, 0; Unique values 4, 4.0, 3, -8, 4.0, 3; Count distinct values -9, 0, -9, 2, 0; Range values -32, 17, 4.5; Filter values 3, -1, 812.5, 10, 7 where value >= 10. Numeric data is exact, sorted numerically, deduplicated by value with first order retained; maximum 20 elements. Empty filters return EMPTY.
- Sort ascending labels Cedar, Birch, Cedar, Alder; Unique labels East, West, East, South; Count distinct labels Alpha, beta, Alpha, Beta; Select IDs where status is ready from R2:ready, R8:waiting, R4:Ready. Labels are short ASCII identifiers, sorted and deduplicated case-sensitively; statuses match case-insensitively, duplicate row IDs are refused. Label and ID input must pass the ordinary sensitive-text guard (including normalized hyphen/underscore variants).
- Extract field active from JSON {"id":"A2","active":true,"score":7}; Record {"office":"Pune","status":"ready"}. Return JSON with only status key, compact. Only short explicitly supplied flat JSON objects, unique keys and simple bounded string/integer/boolean/null values; no escapes, nested records or arbitrary object paths; ordinary secret guard remains active.

Actual Windows focused test run: 11/11 unittest methods passed in 14.997s: six calculation methods including **35 new independent held-out exact HTTP vectors**, the 13 earlier exact HTTP vectors, authentication/approval, STOP, malformed, oversized, ambiguous, sensitive and persistence refusal, and the five unchanged role-budget methods. First label guard run exposed private_key as a sensitive-looking label; normalized separators are now checked as well and the same refusal assertion passed. Every successful tool result was independently checked for exact answer, action receipt, model null, zero token usage, no artifact, no paid requests and no external actions.

Frozen original 100-case synthetic corpus: prior calculator supported one exact response (data_08). The extended calculator gave seven actual exact HTTP responses without model use: scheduling_01, scheduling_02, scheduling_04, scheduling_05, scheduling_07, data_03, data_08. All seven matched their expected answer; 93 unsupported cases were deliberately not dispatched, 0 deterministic mismatches or parse errors. This is a tool-route coverage result, NOT a rerun or improvement claim for the frozen model-only grade and not proof of calendar connector activity. Hosted browser/CI acceptance pending.
