# Natural-language objective gap closure

Baseline: exact commit 3686006353cedd491b929a4ffed0ef21605c618b. Work tested in a detached Windows candidate; no deployed UI or external accounts modified.

## Reproduced gaps and acceptance scope

- A literal quoted note containing ", and then" or ". Then" could be split into executable-looking clauses, returning a ValueError instead of preserving data. Quoted note syntax now isolates literal text with explicit end and validates any real following step. Malformed/missing closure and unsupported action suffixes fail closed.
- A declared three-item checklist containing a compound action such as "verify user and role" could be split into four items and rejected. When count and comma separation are explicit, preserve compound phrases. Keep existing uncounted behavior and reject count mismatches.
- Independently reproduced W10 with a project selected: "Read the public page https://www.iana.org/help/example-domains, extract why these domains are reserved, then prepare a cited Word report for me." was HTTP 400 on baseline. Existing exact explicit research command worked. Narrow single-public-source evidence grammar now routes the exact URL and query to the existing reviewed research stage and cited DOCX report stage. Missing project scope yields a clear HTTP 400; no fetch during planning or creation. Existing public URL validation, pending plan hash, scope checks, read-only exact HTTPS worker, cancellation and evidence labeling remain intact. No broad search, arbitrary calls, login, sending, or unrestricted actions added.

## Actual evidence (Windows, 2026-12-31)

Focused tests local_agent.tests.test_natural_objective_planner, local_agent.tests.test_objective_public_research: nine passed, no skipped/failures, 9.247 s before final count-ambiguity tightening (final broader objective regression: 13/13 passed, 22.450 s, no skips or failures). The existing public research unit test supplies a fixture; the real network run below is independent.

Real synthetic app through actual FastAPI TestClient:
- Preview exact natural prompt -> two deterministic steps with exact scoped URL/query and report dependency.
- Created durable objective awaiting approval, supplied exact plan hash, waited for actual scheduler.
- Real public IANA GET, title Example Domains, receipt network_used=true and raw source SHA256 f246a3bf2c5ec26b342f4c1b8a220d42321cef8b981210a660bb33dd32626d4f.
- Evidence returned: "These domains may be used as illustrative examples in documents without prior coordination with us."
- Actual generated Word report downloaded (1316 bytes), SHA256 a5896d1e746d471a5499c757bed959684887739f09a15f81edacfe1f19fa85a6, independently parsed exact approved public URL from DOCX.
- Both steps completed. Report distinguishes source evidence from independent fact verification. No local LLM started and no private account access.

## Residual limits

This fixes specific deterministic natural prompts, not unrestricted open-ended natural-language tasks, autonomous external publication, arbitrary browser control, or arbitrary research. Full hosted CI and installed release acceptance still belong to the integrated branch. No capability ledger status upgraded solely from this work.
