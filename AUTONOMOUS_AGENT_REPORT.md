# v0.8 autonomous task execution
Exact local agent implementation a7eb6e94bc8e883b3d0517ad904bc5db53689d34 integrated f4ddc25. User request -> typed deterministic/local-model proposal -> validation of tool args, DAG references, max 8 steps, no cycles -> encrypted durable plan -> explicit plan HMAC/hash approval -> one local step claim -> verified note/checklist/artifact receipt -> dependency advance -> completion/failure/cancel. Bounded max two read retries, write exact immutable receipt path and readback, restart lease recovery, STOP latches cancellation. Model is a proposal source only; no arbitrary command/external action, context retrieval/goal-directed open-ended planning not complete. Four focused tests and actual Windows HTTP process restart before approval and between dependent steps passed, exact one generated note; invalid/missing/cyclic dependency, wrong approval, unapproved action, failure cancellation, resume rejection tested. Actual new local model test later passed below; fixture test remains distinct. Owner dashboard and combined CI pending in this record. See docs/AUTONOMOUS_EXECUTION.md.

## Actual isolated local model evidence
Actual isolated Qwen 2.5 0.5B Q4_K_M llama.cpp model proposal on loopback 18082 produced two typed dependent steps; no action before approved exact plan, both verified completed once. Measured startup 3.078s, plan 3.344s, reviewed execution 0.797s. Note 43 bytes digest verified; checklist returned Read/Review rather than requested Review/Water: structural execution PASS, semantic adherence partial, not general intelligence. Separate process stopped; existing stable 8081 remained listening. See qa-evidence/v08-model-acceptance.json.

## Corrective acceptance evidence
Integrated actual owner browser approved typed DAG, both dependent steps completed and exact note file once. Real isolated local Qwen actual proposal chain separately passed as above; no automatic unscoped tool calls.

## v1.1 production-hardening update

Measured shared resource admissions for local objective/autonomous/specialist/model slots, exact 15-stage benchmark. Independent local child checklist/artifact worker, verified PID and challenge, actual closed-browser schedule and restart lease recovery. No arbitrary general-purpose prompt execution or remote host.


## Expanded v1.2 native and autonomous acceptance

Actual reviewed conditional dependency DAG, independent static specialist child receipts, exact branch skip and DOCX join; exact public source recurring monitor across real 5-minute schedule and restart; signed local webhook creates notification. General unrestricted autonomous one-prompt orchestration, arbitrary LLM specialists and external mutations still partial.
