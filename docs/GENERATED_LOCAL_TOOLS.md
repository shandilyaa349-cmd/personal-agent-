# Reviewed local tool builder v1.0

Generate a versioned declarative manifest from four bounded pure text recipes (unique lines, sort lines, word count, checklist). Explicit review, actual fixture test and disabled registration, separate exact enable approval, per-execution input hash approval, actual output receipt, STOP and disable. No arbitrary code generation or execution, filesystem access, networking, shell, external plugin installation or credentials. No raw execution input/output retained in tool registry. Backups include registered manifests with restored entries disabled.

Two actual API tests verify all four operations, unauthorized access, unsafe input, wrong-payload and replay denial, STOP/disable, restart persistence, and encrypted backup creation. General custom code quarantine remains not implemented.
