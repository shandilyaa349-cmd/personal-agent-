# Reviewed conditional and independent objective workflows

The owner can enter this original bounded one-prompt workflow:

```text
workflow: independent security scan: import os; if stage_1 findings present: note: Review flagged constructs; if stage_1 findings absent: note: No flagged constructs; report: Static review evidence
```

The owner sees each exact role, arguments, reviewed condition, dependencies and execution mode before approving its HMAC-bound plan. No actions occur during planning. The fixed static security inspector evaluates Python AST syntax without importing or executing the supplied source. It runs in an owned private-pipe child on explicit independent mode. The parent validates the child's challenge, actual process identity, exit code and exact result. The app then executes only the matching branch. The other branch receives a persisted **skipped** decision with actual observed finding count, zero attempts, and no file effect. The join report records selected and skipped stages without claiming skipped actions completed. Invalid findings receipts fail closed. A skipped stage propagates through dependent non-report stages; report joins may describe skipped dependencies.

Supported exact conditions are findings present/absent on a directly approved security stage only. Owners may also request parallel: independent inspect code: SOURCE, parallel: independent check syntax: SOURCE, or independent checklist: ITEM|ITEM. The reviewed DAG can schedule independent read stages concurrently, but one private-pipe child slot is enforced in this store. No arbitrary source execution, shell access, network permission, LLM reasoning, unrestricted dynamic expressions, arbitrary trigger or external side effects are introduced. The actual worker uses resource admission; if memory is insufficient it waits, rather than silently reverting to an in-process execution. Cancellation and STOP revoke the stage lease and terminate the owned child; backup/reset preserves historical skipped decisions while cancelling unfinished objectives. Phone wire protocol remains compatible (total/completed/failed only); desktop reports skipped separately.

## Local Windows evidence

- 8/8 focused conditional-workflow tests passed: both actual predicate outcomes, independent child PID and output integrity, exact generated DOCX readback, authenticated HTTP scheduler path, parallel specialist receipts, syntax failure with no downstream file writes, active owned-child termination, exact approval/denied resource admission, and persisted lease recovery/cancellation. HTTP scheduler test uses a synthetic admission sample only; children, durable execution, endpoints, artifact bytes and outcomes are real.
- 16/16 existing objective, parallel execution, retry, memory reset, public source and independent-worker regression tests passed.
- UI source displays exact condition, execution mode and skipped count. Integrated web build/hosted CI still requires repository-level validation.

D01/A04/G03 improve substantially but remain partial for arbitrary natural-language autonomous task decomposition, broad independent LLM specialists and generalized workflow semantics. No full vendor parity or 88/88 claim.
