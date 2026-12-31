# Project-owned document imports and portable parser

The existing project retrieval API now supports one file explicitly selected by the owner. It stores encrypted exact original bytes (256 KiB per item, 16 records / 3 MiB aggregate) and an authenticated, project-bound extracted-text receipt. Registration and search indexing are separate exact-digest approvals. Imported files may be downloaded as attachments with checksum verification, removed after index removal, and restored through the existing encrypted backup. There is no arbitrary host directory traversal, automatic remote upload, browser rendering or execution. Text, Markdown/CSV/JSON, bounded XML-only DOCX, and text-layer PDF are supported. Graphics/OCR, arbitrary PDF interactive features, embedded files and semantic model acceptance remain outside this verified lane.

Text PDFs are parsed by a fixed isolated child with exact PID and input digest receipt, 192 MiB memory ceiling, 12-page and 60,000-character text caps, 256 KiB input/output caps, 8-second deadline, STOP polling, and actual process exit. It rejects encrypted PDFs, annotation/interactive roots, attachments, and PDFs without a text layer. Windows uses a job object; Linux uses resource limits. This is bounded processing, not a general hostile-document sandbox or malware scanner.

## Optional portable PDF parser assembly

The pinned official pure-Python wheel for the candidate runtime is:

- file: `pypdf-7.4.2-py3-none-any.whl`
- SHA-256: `50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7`
- wheel distribution: PyPI pypdf 7.4.2, BSD-3-Clause, no native extension or paid dependency
- direct acquisition: `python -m pip download --only-binary=:all: --no-deps --index-url https://pypi.org/simple pypdf==7.4.2`

`desktop/pdf_parser_wheel.py` verifies the exact wheel digest and validates all 65 members, paths, metadata and individual RECORD hashes before returning a map of `runtime/site-packages/...` bytes. The candidate assembler may merge that verified map into its pinned prior runtime only after verifying no existing key collides. It must not read other installed packages or arbitrary Python paths for the portable output. The wheel itself is not committed. Source installations install the pinned requirement normally. An old portable runtime without the parser fails PDF imports closed rather than fabricating text; TXT/DOCX imports remain available.

Package acceptance must use the exact newly assembled portable Python runtime and demonstrate a compressed multi-page PDF upload, exact owner approval, separately approved index, page citation and original hash download. Source-environment test passes are not a substitute for private portable acceptance.
