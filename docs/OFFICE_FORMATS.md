# Structured local office generation (v0.8)

These outputs are generated entirely from the exact owner-provided text. No model invention, network generation, macros, arbitrary destination paths or external transmissions. Existing DOCX (`document:`) and local unsent EML (`email draft:`) remain supported. New formats are approval-gated: submitting a task previews its exact title and source content; creation happens only after owner approval. Emergency STOP and cancellation prevent unapproved creation; task idempotency and artifact SHA-256 download verification prevent duplicate/altered output. The file name is an app-owned generated ID, not a user path.

## Commands

```text
pdf: Report title
First exact body line
Second exact body line
```

PDF is a real paginated PDF 1.4, fixed A4-like letter page layout, safe literal strings and internally verified cross references. Standard built-in font encoding supports WinAnsi Latin text (English and Roman Hinglish), not arbitrary Devanagari/CJK/emoji. Unsupported characters are rejected rather than garbled; use DOCX/PPTX for Unicode text where the real office application's fonts can render it. Up to 12 pages in the format writer, subject to the existing command text limits.

```text
xlsx: Data title
Item,Count
Apples,12
Oranges,8
```

Alias: `spreadsheet:`. A real XLSX workbook with title in A1, a header on row 3 and data from row 4; rectangular CSV with unique nonblank headers, at most 50 rows and 12 columns, bounded cell lengths. Safe simple decimals use numeric cell type; everything else remains a literal text cell. A formula-looking string such as =SUM(A1:A2) is text, never a spreadsheet formula. Existing conservative credential-like input restrictions still apply.

```text
pptx: Deck title
## Slide title
- Exact bullet
- Another exact bullet
## Next slide
- Exact content
```

Alias: `presentation:`. A real PPTX package with 1-8 slides, 1-5 exact bullets per slide, local navy/mint design, and bounded/wrapped text. Dense slides must be split; no fabricated images or claims. Standard Unicode text is stored in valid XML. Actual office font/rendering can vary.

## Evidence and limitations

- Actual Windows portable-runtime focused tests: 14 run, 11 pass, 3 platform/optional-dependency skips, 0 failures. Includes approval gating, unapproved file absence, STOP/cancel, authenticated download, duplicate retry, altered file rejection, hardlink rejection, encrypted backup/restore and existing DOCX/EML.
- Separate installed QA Python (not required by the portable runtime) ran all five format tests successfully, including **independent parser reopening** using pypdf, openpyxl and python-pptx. It extracted PDF text/page count, XLSX numeric cell and formula-like literal string type, and exact two-slide PPTX titles/bullets.
- Runtime packaging remains standard-library-only. Actual Microsoft Office desktop rendering, complex charts/formulas, arbitrary PDFs, multilingual PDF font embedding and accessibility tagging are not claimed. The local files are genuine structured artifacts, not screenshots or demo placeholders.
