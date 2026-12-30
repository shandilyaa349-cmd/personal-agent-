# Reviewed one-prompt company source evidence reports

Current v1.0 extension: [reviewed linked-source discovery and additional DOCX reports](PROJECT_SOURCE_DISCOVERY.md). The v0.10 baseline evidence below remains historical.

## Scope and safety

This is an actual bounded owner-approved public-source research workflow. One prompt describes the requested company and exact source URLs; the service does not infer or invent the company, buyer list, emails, phone numbers, search results or current demand. Add "Company: Your label" and the exact public HTTPS URLs in a single prompt (or provide explicit company and URL fields). The label identifies the owner's requested research target; it does not verify that a webpage belongs to that company.

The existing reviewed public HTTPS transport performs direct DNS validation, pinned numeric connection, certificate/hostname validation, GET only, exact approved hostname/path, response byte/time limits, no query parameters, redirects, credentials, cookies, browser JavaScript, subresources or arbitrary URL execution. Up to four exact simple URLs, 280 characters each, 30 seconds total and existing 12-second per-source limit. No automatic search/crawl, following page instructions or sending user data beyond approved exact GET paths. No emails, calls or external posts are sent. STOP prevents further network phases and discards in-flight results; no artifact is registered when cancelled. Unfetched/blocked/failed sources are explicitly labelled with no invented evidence. A no-evidence failure report remains a failure report.

Fetched text is inert, normalized, bounded visible-page excerpt (4,000 characters). Every quote is an exact contiguous substring with codepoint offsets and SHA-256 of the retained excerpt (not raw HTTP bytes). The deterministic lexical selector is not AI-generated market synthesis; no keyword hit is explicitly labelled context only. Public generic role mailboxes and explicitly labelled international-format phone numbers are copied only when actually present in that retained excerpt, with exact offsets, never guessed. These are observed source publications, **not** independent contact ownership/deliverability validation, importer licensing, buyer intent or purchase verification. Missing information stays blank. No hidden extraction from private addresses or obfuscated links.

The encrypted project report record preserves exact owner scope, source outcomes, retained excerpts and evidence. Generated report artifacts are registered in existing local artifacts/tasks, with specific project ownership checks on report download, preview and subsequent project document indexing. Owner global artifact access remains owner-only as before; no cross-project automatic sharing. No new external credential or approval bypass.

## Local owner API

All endpoints require existing local owner bearer auth. Prefix /api/projects/{pid}/research-reports.

1. POST /preview body {prompt:"Company: ... followed by question and exact HTTPS source URLs", company?: "Explicit label", urls?:["https://..."]}. Prompt/source list must agree if both supplied. Returns exact scope:{company,question,sources,formats:["xlsx","pdf"]}, one-time approval_id, expires_in, executed:false, network_used:false. No DNS or HTTP before separate approval.
2. POST /run with **same original inputs**, returned approval_id and confirm:true. One-time scope binds project, company, lexical question and exact URLs. Returns per-source status, actual fetched count, literal excerpts/contacts, report ID and artifact IDs when local read-back verification passes. Status is fetched, partial, failed, cancelled, interrupted or artifact_failed; no hidden retry, no fabricated result when unavailable. If all sources fail, a verified local spreadsheet/PDF can still document failures, never a successful research claim.
3. GET prefix lists only selected project reports, GET /{report_id} reads that exact project record including source details. GET /{report_id}/preview/xlsx re-read exact registered bytes and return validated headers/rows/cells/digest; formulas never active. GET /{report_id}/preview/pdf re-read exact registered bytes and independently parse app-generated literal page text, compare to expected writer layout, return content verification, text/page offsets and digest. Existing PDF writer is WinAnsi/Latin; unsupported Unicode fields are marked in PDF, exact text retained in XLSX/report record, with omissions list. PDF text verification is **not** visual rendering validation.
4. GET /{report_id}/download/xlsx|pdf returns only that project's exact verified file (registry and byte digest verified, content read-back repeated); tampered/missing/wrong-project files rejected.

Reusable UI ProjectResearchReportPanel in web/app/project-research-report-panel.tsx supports project selection via parent props, exact approval, source status and provenance, artifact IDs, validated XLSX table and PDF text read-back plus local Blob PDF preview, scoped downloads. It never sends a bearer to an external URL or automatically sends a report to third parties. Parent integration/browser acceptance remains separate.

## Evidence

Native targeted tests: actual generated XLSX/PDF bytes and independent read-back, synthetic **explicitly mock network** fixtures for positive published contact extraction and partial/no-evidence/Unicode cases, exact scope/replay/STOP and project isolation, source digest/offset validation, actual tamper denial and restart persistence. Fixture contacts are not live leads.

Separate actual public HTTPS QA run (30 December 2026) through real exact owner-review workflow and production research transport (no mock):
- [IANA about](https://www.iana.org/about): fetched, literal evidence present.
- [IANA reserved domains](https://www.iana.org/domains/reserved): fetched, literal evidence present.
- **2/2 fetched**. Both retained excerpts had no generic mailbox or explicitly labelled international phone match; contact fields correctly remained blank. IANA is an organization used for public-source smoke QA, not a verified client or buyer.
- Actual local XLSX read-back content verified, SHA-256 936ab1dc862338d72493bc670dbeba2e072acaed24887692c2c557a0866c466c.
- Actual local PDF literal content read-back verified, SHA-256 1340aef307fb69af71395e342325f9f859924ebe955a0fc9450db12bdd9f6aa6.

These source/result checks are evidence of exact scoped HTTPS reads and artifact generation, **not** blanket company intelligence, live contact delivery, true buyer discovery, full general web search, visual PDF review or successful external outreach.
