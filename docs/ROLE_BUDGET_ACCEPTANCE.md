# Role-specific local model routes and bounded task acceptance

Base d2cf18f, isolated Windows candidate. No remote push, stable installation or existing Qwen process change.

- Five independently persisted owner-approved generative role routes select configured llama.cpp/Ollama, auto single configured provider or disabled. Ambiguous auto or unavailable explicit routes fail closed; no remote fallback. Semantic uses local embedding, lexical uses deterministic BM25. Resource role state distinguishes actual role completion from general provider status.
- Nested task limits cannot exceed owner bounds. Provider-reported token counts are validated and displayed; missing counts are unknown. Streaming requests usage and embedding batches sum reported counts only when every batch supplies them.
- Owner-confirmed local draft task supports tokens, character and time caps, zero paid ceiling, and exact optional registered DOCX artifact bytes (0-65536). Too-large output is withheld before file publication, late outputs discarded, no file at zero storage budget. STOP/epoch remains active. Non-interruptible fsync/DB overhead is not a hard OS scheduling promise; late publication is withheld under the registry lock. Database/audit overhead, provider process storage, OS-wide, arbitrary workflows and cumulative monetary/usage billing quotas are not covered.
- Resource panel added role preferences, effective limits, usage and bounded task receipt. No model credentials exposed.

## Actual Windows outcomes

1. Existing Qwen localhost model through app bounded task: 104 prompt + 10 output = 114 provider-reported tokens; 7.0 s; 1033-byte actual registered DOCX verified under 8192-byte storage cap. Request 32 output tokens / 25 seconds / 600 characters; zero paid calls.
2. Existing Qwen actual direct stream: 100+10=110 reported tokens, 34 output chars. Actual role-selected app streaming: 123+4=127 tokens, assistant completed. Actual role-selected planning proposal: 193+9=202 tokens, one validated step returned but not executed.
3. Actual scoped MiniLM semantic app retrieval: two synthetic indexed documents; correct fruit refrigeration source ranked first, 384 dimensions, 4.406 s, owned child exit verified, route receipt displayed. Available physical RAM 1737785344 bytes before run; native model guard unchanged. Subsequent real MiniLM response reported 19 input tokens across one batch, relevant top result and owned child exit.
4. Focused fixture regressions verify owner route confirmation/persistence, disabled stream, invalid/cloud route rejection, no implicit fallback, strict nested limits and token accounting, storage cap, no-artifact mode, zero paid ceiling, and late output withholding. These fixtures are not represented as actual inference. Existing real TCP fixture covers absolute model timeout/cancel.

G05 and I08 are advanced bounded capabilities; no automatic benchmark-ranked multi-model choice because only one authorized text model was configured, no arbitrary remote provider, no global OS storage or cumulative financial quota.

Final combined native Windows regression: 46 tests, 45 passed, 1 opt-in native fixture skipped, zero failures, 44.992 seconds. Actual MiniLM inference independently passed above. Non-emitting TypeScript typecheck passed (exit 0) using existing dependencies.
