# v1.0 reviewed linked-source discovery and additional DOCX reports

## Internet boundary

This adds a real safe discovery step, not a general web search engine, browser automation or arbitrary crawl. The owner specifies one exact simple public HTTPS seed URL and a non-sensitive local question. Preview performs no network; a one-use exact project/URL/question approval authorizes only that GET through the existing DNS-validated, numeric-IP-pinned, certificate-verified bounded HTTPS transport. The HTML is inert. Anchor capture is capped at 128 entries and ignores scripts, styles, hidden/head content and base URL override. Candidate paths must resolve to the **same exact public hostname** with simple HTTPS path; query/fragment, malformed/encoded/dot paths, credentials, protocol-relative, mailto/javascript and off-host destinations are not accepted. Return at most 16 deduplicated candidates ranked by local lexical label/path terms.

Every candidate is **unfetched, unverified, needs_new_approval:true**. Discovery never follows any link, executes scripts, sends an external message, claims a company match or contacts a business. Seed result includes actual fetch status/time, exact URL, raw bounded HTTP response body SHA-256, normalized retained excerpt SHA-256 and untrusted link labels. A raw-body digest identifies received bytes; the raw page itself is not archived. Seed and candidate history is encrypted and associated with one project, limit 30 records per project; interrupted work is marked interrupted rather than retried. STOP discards source results.

## Owner API

Prefix /api/projects/{pid}/source-discoveries:
- POST /preview with {url,question}; returns exact scope, approval_id, expiry; network_used:false.
- POST /run with identical url/question, returned approval_id and JSON boolean confirm:true; returns discovery ID, seed provenance, status, candidate array, followed_links:false.
- GET prefix/history and GET /{id}: exact project records only. Other project IDs cannot read them.

To use selected links, make a separate /api/projects/{pid}/research-reports/preview with company label, question/prompt, exact URLs and optional discovery_id. If a discovery_id is included, its seed/candidates must belong to that same project; all selected URLs must match the saved seed or candidate set exactly. The ordinary report approval is still required and binds every exact URL, project, lexical question and selected output formats. No discovery approval can be reused for a report. Source links can fail when actually fetched; record status honestly. Direct explicitly owner-selected report URLs remain supported without a discovery link.

## Formats and provenance

Report inputs optionally select one or more formats from xlsx / pdf / docx; default xlsx + pdf remains unchanged. New normalized requests include report_version:2. Existing saved version 1 reports retain their original exact render format for read-back. The report database adds nullable docx_id; existing artifact IDs preserved.

New reports record actual raw bounded HTTP body SHA-256 and size when transport supplies it, separate from normalized excerpt SHA-256, plus exact literal offsets. No invented hash for missing data. The real DOCX uses the existing local deterministic generated Word writer, preserves supported Unicode that a WinAnsi PDF cannot render, and is independently parsed back into exact paragraph text. The report download and preview routes validate registry identity, byte digest, exact cell/literal/paragraph content. PDF/DOCX text read-back is not a visual layout or print acceptance test. Unsupported controls are explicitly omitted and exact retained evidence remains in the encrypted report record. All report artifacts including new DOCX are project-associated; other projects cannot retrieve/download/index them by guessing ID. No arbitrary file access.

Existing ProjectResearchReportPanel now includes seed preview/approval, saved discovery history, unfetched candidate selection (up to four), separate selected-source report review, DOCX/XLSX/PDF selection and verified local preview/download. No hidden automatic network on mount or candidate selection.

## Evidence: 30 December 2026

Actual public HTTPS QA through the reviewed existing production transport, no network mock:
- Exact approved seed [IANA reserved domains](https://www.iana.org/domains/reserved) fetched, raw body SHA-256 90365b3e1cba9c15ddaf7ffe4336afcc5b78f7a5131817dc4f33186999246d9f.
- 16 same-host candidate links returned, followed_links:false; included [IANA about](https://www.iana.org/about).
- Separate report review/approval of the seed and discovered /about URL: **2/2 actual public HTTPS fetched**. /about raw body SHA-256 b0438bbc66cb862cd0f002c30330fb8b8e6a25209030dbd56cbccccc6696c04a.
- Real local XLSX content read-back verified, SHA-256 ec67674e74634e8e93296fce9e43121ecdb31515d0165d118a7f7229b36bb747.
- Real local PDF content read-back verified, SHA-256 a408ee4fac56b1b3b00d3cddf66b646981141f0f14a278afce51bffe9ef68cfe.
- Real local DOCX exact paragraph content read-back verified, SHA-256 733c26670463f7602f1c7d3f040e5ec5440b81a1e5b89c8c8742f73829e467a9.

IANA is a real public organization used for isolated temporary project QA, not a verified client/company buyer. No outreach, contact delivery verification or unsupported buyer promises. Automated tests use explicitly synthetic source fixtures for exact approval, candidate filtering, cross-project denial, STOP/replay, source membership, DOCX Unicode read-back, legacy format and inert HTML anchor parsing. UI build/physical-device project sync are separately verified by integration; this document is evidence of server-side source discovery and report artifacts only.
