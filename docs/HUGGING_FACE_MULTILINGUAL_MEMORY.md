# Optional Hugging Face multilingual project-memory profile

Default remains the existing verified minilm native path (Mozilla all-MiniLM-L6-v2 Q8_0, 384 dimensions, 25,282,528 bytes). The new opt-in qwen3-embedding-0.6b is intended for cross-lingual project retrieval, including Hinglish queries. Do not select it automatically or claim improved quality until the opt-in real acceptance passes.

Official model card: https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF (Apache-2.0, 0.6B parameters, 100+ languages, up to 1024 dimensions, last-token pooling). The official repository offers Q8_0 and f16, not an official Q4. Use the exact pinned Q8_0 below; no unofficial quantization installed.

## Immutable model asset

- Repository: Qwen/Qwen3-Embedding-0.6B-GGUF
- Commit: d20cf9c16f82914a21dbd9c645f56895fb1d7750
- Filename: Qwen3-Embedding-0.6B-Q8_0.gguf
- Bytes: 639150592
- SHA-256: 06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439
- Pinned pointer proof: https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/raw/d20cf9c16f82914a21dbd9c645f56895fb1d7750/Qwen3-Embedding-0.6B-Q8_0.gguf
- Pinned manual download: https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/resolve/d20cf9c16f82914a21dbd9c645f56895fb1d7750/Qwen3-Embedding-0.6B-Q8_0.gguf

Download only if owner wants the optional 639 MB file and resource guards permit a separate test. Place it alongside the existing verified runtime zip llama-b13815-bin-win-cpu-x64.zip in the sibling app cache PersonalAgentOS-semantic-model; do not overwrite the MiniLM asset. Before selection verify exact bytes and SHA above (PowerShell Get-Item -LiteralPath and Get-FileHash -Algorithm SHA256 -LiteralPath). No automatic download or paid/remote API is added. Runtime archive identity and safe extraction checks are unchanged.

Set PERSONAL_AGENT_NATIVE_EMBED_PROFILE=qwen3-embedding-0.6b in the isolated candidate process environment and leave PERSONAL_AGENT_EMBED_MODEL unset. The explicit profile and Ollama configuration conflict fails closed. Removing the native profile variable restores default MiniLM. Missing asset, insufficient RAM, invalid alias, wrong vector dimension or unexpected provider fail without hidden lexical/model fallback. The lexical method remains available separately.

## Compatibility and privacy

The project index stores verified text snapshots and citations, not cached embedding vectors. One selected profile embeds the query and all eligible verified project chunks within the same batch sequence. Fixed alias/digest/dimension checks are mandatory, and a MiniLM receipt cannot certify the Qwen profile. No vector cache migration or cross-model similarity occurs; source citations remain unchanged. Qwen uses the fixed 1024-dimensional last-token profile; query gets a fixed English retrieval instruction, chunks are unchanged. The bounded context is 1024; Qwen fails rather than truncating text above the conservative UTF-8 byte bound. The Windows worker starts only with at least 2.5 GiB measured available physical RAM, a 1.5 GiB owned-process job cap, one authenticated private loopback worker, one CPU thread, batch size one, 90-second bounded deadline, and actual process-exit verification. No private text in command arguments or files. Original MiniLM and OCR cap remain 256 MiB.

## Acceptance

test_native_embedding_profiles.py verifies immutable pin, selection/conflict/no fallback, exact model and vector identity, bounded inputs, low-RAM no process launch, same-index source readback and cross-project isolation using a synthetic provider fixture, and no stale cross-profile receipt. This is protocol/source-integrity evidence, not Qwen quality. Opt-in RealQwen3ProfileTests uses actual downloaded assets and PERSONAL_AGENT_NATIVE_QWEN3_DIR pointing to their directory; checks a fixed Hinglish finance-internship query against synthetic relevant/misleading docs and real worker cleanup. Skipped without actual fixture or enough RAM. The real Qwen download/inference is deferred here because publisher Q8_0 asset is 639 MB and the laptop has active local generation; do not start a second large model just to pass a test. Runtime compatibility and real quality require actual acceptance.
