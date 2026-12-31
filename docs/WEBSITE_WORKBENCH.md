# Original offline website workbench

The owner can request a bounded original responsive website without a model or cloud service. Examples:

```
Build a modern business website for Studio North; headline: Thoughtful design for everyday spaces; intro: Explore the studio sample collection; card: Interiors | Calm homes | Warm materials and simple layouts; card: Objects | Desk collection | Practical objects for your workspace
```

Supported kinds: business, portfolio, catalog, landing. Themes: modern, dark, light, minimal. Up to six cards (`category | title | description`); any omitted copy is explicitly sample/placeholder text. No fabricated company facts or client data. The entire exact HTML and generated diff are available before one-use owner approval. User text is literal escaped content, not markup or executable code. The CSS and interaction JS are fixed, SHA-pinned inline source, with deny-all network/socket and restrictive CSP. The site runs locally as a downloaded HTML file, not publicly hosted.

A real installed Chromium browser independently verifies exact rendered brand/headline/content/cards, search, no-match, category and reset behavior, responsive desktop/mobile geometry, and no page errors or external network. The approval result includes an actual browser screenshot and digest-verified artifact. HTML revisions and spec/receipt are encrypted in the local database; each revision is immutable, with exact lineage and backup/restore integrity checks. A subsequent owner-approved revision rerenders the prior website and compares actual content/behavior against the newly requested spec, then renders and validates the new version. This is bounded prior behavior/requirement mismatch detection and verified regeneration, not arbitrary codebase debugging or generic software-agent equivalence.

No account, payment, external form submission, arbitrary JS/CSS, arbitrary site navigation, automatic publishing or remote Git push. STOP invalidates approvals and prevents result registration. Local Playwright and existing Chrome/Edge are required for real acceptance. No browser available means no success receipt.

Acceptance: `python -m unittest local_agent.tests.test_website_workbench -v` with optional Chromium configured. Policy tests run without actual browser. The actual test creates a synthetic website, revises headline/theme/cards, verifies the prior real rendered mismatch and the corrected current actual result, downloads exact HTML, confirms restart persistence and encrypted backup restoration, and denies ciphertext tampering. Set `PERSONAL_AGENT_WEBSITE_QA_EVIDENCE=1` for the actual synthetic screenshot and downloadable HTML evidence.

## Reproduced and corrected real responsive regression

With a synthetic 63-character unbroken brand and 105-character unbroken heading, the initial v1 site at a 390px mobile viewport measured 1,838px document scroll width (heading content 1,796px within a 306px box). Wrapping the headline and brand narrowed the remaining overflow to 452px; actual DOM inspection identified the footer's long brand literal. The v2 template wraps all affected text and uses flexible card sizing. The same approved synthetic site then rendered at exactly 390px document width, heading 306px content/306px box, zero network requests. Actual before/after screenshots and width observations are in the local QA evidence. Historical v1 output remains byte-identical and verifiable; v2 is a distinct exact template revision. Regression test exercises actual owner approval, real responsive browser render and artifact digest.
