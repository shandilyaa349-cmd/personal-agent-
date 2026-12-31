# Optional local LangChain StructuredTool integration

Baseline exact 0cbc484cf8d043f1b4e3e67196690b43f249fc83. This is an optional local framework adapter for one existing deterministic reviewed capability, not a replacement for the durable objective system, and not a new model.

## Primary-source interface and package

- LangChain official StructuredTool API: https://reference.langchain.com/python/langchain-core/tools/structured/StructuredTool
- LangChain official from_function API: https://reference.langchain.com/python/langchain-core/langchain_core/tools/structured/StructuredTool/from_function
- LangSmith official per-operation tracing disable guidance: https://docs.langchain.com/langsmith/conditional-tracing
- Official package release: https://pypi.org/project/langchain-core/1.9.8/ (MIT, Python >=3.11).
- Optional tracing API direct dependency: https://pypi.org/project/langsmith/0.18.4/.

Separate requirements-langchain.txt pins langchain-core 1.9.8 and langsmith 0.18.4. The latter is used only to turn tracing off for the local invocation; no remote LangSmith account, token, server, or hosted feature is enabled. Default installation remains unchanged.

## Enable only in a separately reviewed candidate runtime

Install the optional requirements into the candidate's Python environment, not the stable portable app. For example, from the candidate checkout:

    python -m pip install --only-binary=:all: -r local_agent/requirements-langchain.txt

Before starting the candidate service, set PERSONAL_AGENT_ENABLE_LANGCHAIN=1 explicitly. For PowerShell:

    $env:PERSONAL_AGENT_ENABLE_LANGCHAIN='1'
    $env:LANGSMITH_TRACING='false'

No hosted tracing flags, endpoints or API keys may be configured for this adapter. The adapter refuses disabled, missing, version-mismatched, or hosted-tracing/configured states. Authenticated GET /api/objectives/langchain-status returns availability and the safe reason without revealing environment values. There is no silent fallback from a specifically approved LangChain plan to native execution.

In the existing One-prompt objective field, explicitly request the optional backend:

    workflow: review requirements with langchain: all | exhibit frame=met | inventory seal=unknown; if stage_1 requirements unknown: note: Check missing inventory seal; report: Local requirements evidence

Typed verification args may also set backend="langchain". The exact plan digest binds that backend. The existing approval, stop/cancel, durable task lease, report and artifact readback systems remain the authority. An actual LangChain StructuredTool.from_function with bounded schema invokes only the deterministic prerequisite evaluator; returned result is independently recomputed and compared before accepting the receipt. The result records library versions, exact tool name, tracing disabled, no model and no network operation. Native prerequisite receipts remain compatible, and adapter receipts are validated before any local-only branch. No arbitrary tool discovery, executable SQL/shell, network connector, model API, or private data access is added.

The adapter imports lazily, creates a new context to avoid inherited callback context, explicitly disables LangSmith tracing with its documented context manager, and supplies an empty callback list. Optional adapter provenance is not a fact-verification or authorization claim.

## Actual test evidence (Windows)

Pinned packages were actually installed as official binary wheels from PyPI in an isolated Python 3.12 test environment; pip check reported no broken requirements. No installed production/stable agent was modified.

Actual optional test run: 3/3 passed in 7.201 s.
- Real installed StructuredTool.invoke observed exactly once only after exact plan-hash approval; a different/native plan hash refused. Actual deterministic decision unknown, correct conditional note verified, actual DOCX downloaded and independently parsed, SHA256 checked. Socket connect, connect_ex and DNS were blocked throughout the reviewed workflow, with zero calls. The ASGI test loop was initialized before this instrumentation; its private Windows loopback socketpair is unrelated to the tool.
- Host tracing/config, disabled by default, missing and wrong version, auth and preapproval effects rejected.
- Disable after approval but before execution yielded failed/cancelled stages with no native fallback or artifacts.

Final combined exact candidate suite: 14/14 passed in 20.181 s, no skips or failures (optional adapter, original prerequisite workflow, original natural planner). Default portable runtime without optional dependencies: 1 passed, 2 documented optional-package skips, 0 failures in 2.218 s. This integration does not improve general LLM intelligence, change the fixed 100-prompt benchmark score, or verify additional unrestricted capabilities. No model process was started; no remote API or LangSmith trace was sent during the measured workflow.
