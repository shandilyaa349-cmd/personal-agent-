# Project-owned document imports and portable parser

The existing project retrieval API now supports one file explicitly selected by the owner. It stores encrypted exact original bytes (256 KiB per item, 16 records / 3 MiB aggregate) and an authenticated, project-bound extracted-text receipt. Registration and search indexing are separate exact-digest approvals. Imported files may be downloaded as attachments with checksum verification, removed after index removal, and restored through the existing encrypted backup. There is no arbitrary host directory traversal, automatic remote upload, browser rendering or execution. Text, Markdown/CSV/JSON, bounded XML-only DOCX, text-layer PDF and supported PNG/JPEG are accepted. PNG/JPEG text understanding invokes the actual installed Windows en-US OCR provider; image content is never passed as an instruction. Arbitrary PDF interactive features, embedded files, non-Windows vision and semantic model acceptance remain outside this verified lane.

Text PDFs are parsed by a fixed isolated child with exact PID and input digest receipt, 192 MiB memory ceiling, 12-page and 60,000-character text caps, 256 KiB input/output caps, 8-second deadline, STOP polling, and actual process exit. It rejects encrypted PDFs, annotation/interactive roots, attachments, and PDFs without a text layer. Windows uses a job object; Linux uses resource limits. This is bounded processing, not a general hostile-document sandbox or malware scanner.

## Optional portable PDF parser assembly

The pinned official pure-Python wheel for the candidate runtime is:

- file: `pypdf-7.4.2-py3-none-any.whl`
- SHA-256: `50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7`
- wheel distribution: PyPI pypdf 7.4.2, BSD-3-Clause, no native extension or paid dependency
- direct acquisition: `python -m pip download --only-binary=:all: --no-deps --index-url https://pypi.org/simple pypdf==7.4.2`

`desktop/pdf_parser_wheel.py` verifies the exact wheel digest and validates all 65 members, paths, metadata and individual RECORD hashes before returning a map of `runtime/site-packages/...` bytes. The candidate assembler may merge that verified map into its pinned prior runtime only after verifying no existing key collides. It must not read other installed packages or arbitrary Python paths for the portable output. The wheel itself is not committed. Source installations install the pinned requirement normally. An old portable runtime without the parser fails PDF imports closed rather than fabricating text; TXT/DOCX imports remain available.

Package acceptance must use the exact newly assembled portable Python runtime and demonstrate a compressed multi-page PDF upload, exact owner approval, separately approved index, page citation and original hash download. Source-environment test passes are not a substitute for private portable acceptance.


## Windows native OCR acceptance

A PNG/JPEG import uses the installed Windows.Media.Ocr en-US recognizer. The app validates source bytes, PNG chunk CRC/structure or bounded JPEG frame structure and maximum 2,048-pixel dimensions / 2.5-million-pixel area before launching one fixed trusted system process. The parent assigns an actual Windows job with a 256 MiB process-memory cap, one-child limit and kill-on-close before supplying private-pipe image bytes. It enforces a 512 MiB physical-memory admission floor, 15-second deadline, STOP polling, and exact digest/PID/dimensions/language readback. No arbitrary PowerShell command, file path, disk extraction, network or microphone input is exposed to the owner or model. Unsupported platforms or absent language packs fail closed; only en-US is currently supported. OCR text is machine-derived and may contain errors, and no general image understanding, object recognition or scanned-PDF OCR is claimed.

Native tests use synthetic printed text images, not user data. Run the optional Windows acceptance with `$env:PERSONAL_AGENT_NATIVE_OCR_TEST='1'` and `python -m unittest local_agent.tests.test_windows_ocr -v` on an authorized Windows environment with the en-US recognizer installed. Other hosts run input, policy and explicit unavailable-provider tests and skip the two hardware/native acceptance cases. The exact native acceptance must recognize both synthetic image formats, register and index each with explicit approval, cite page 1/source digest/offsets, verify original download bytes, deny cross-project retrieval, and confirm an actual child exits after cancellation.
