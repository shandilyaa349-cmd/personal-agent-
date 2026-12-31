# Reviewed bounded code generation (native terminal)

Run from the trusted source checkout:

    python -m local_agent.reviewed_codegen

Paste an exact declarative program, for example:

    {"id":"invoice_math","steps":[{"op":"add","value":3},{"op":"multiply","value":2}],"tests":[{"input":2,"expected":10},{"input":-2,"expected":2}]}

The terminal displays generated Python, exact unified source diff, SHA-256 and
the fixed command scope. Paste the displayed review SHA-256 to approve the
build within three minutes. A separate approval of that exact digest enables the passing candidate
within this terminal session only. Enter a bounded integer to test it on a
fresh dedicated child. Type stop to discard all pending and active registration.

The child really runs Python -I -S -B and compiles the source in a newly created,
disposable scratch directory. The source is regenerated from the strict
integer-expression schema and compared byte-for-byte before execution. The
parent independently interprets every fixture and verifies the child PID,
challenge, source hash, fixture results, output, exit status and scratch
cleanup. Failed fixtures exit 3 and cannot register; a revised program
requires a fresh exact code review. No arbitrary shell command, executable,
filesystem path, network address, environment secret, import, script body,
loops, subprocess or unrestricted expression can be supplied. The interpreter
is a bounded trust boundary, **not** a general OS sandbox. No project or
external repo is modified. There is no persistent tool registration or remote
access through this standalone experiment. Existing persistent reviewed tools
remain separate.

This is narrow execution evidence for C02/C06/G06 only; general repository
development, arbitrary generated-code sandbox, persistent registration of the
new grammar, integration into the chat planner, and remote-auth client remain
unverified. Existing CLI is unchanged.
