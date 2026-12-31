# Exact local Git review publication (C02/C06/C07)

Only an existing registered, clean, generated `workbench-review` branch with a
committed diff against its fixed workbench base is accepted. Preview validates
the actual Git HEAD, base ancestry, both generated commit file bytes against the
registered spec, and exact diff, with no source changes. The 90-second one-use
approval binds workspace generation, base/head SHA and reviewed diff digest.
Approval reruns the actual fixed isolated Python test, then creates a new
disposable app-owned bare Git remote using the trusted Git executable.
All network protocols are denied; local file protocol is enabled only for the
internally constructed fixed Git operations. Hooks, credential helper, external
configuration and user commands are not accepted. The exact reviewed SHA is
pushed to the fixed review ref in the temporary remote; independent Git ref
and file byte checks confirm the exact received commit, and source manifest
is reverified. The temporary remote is removed. Source workspace is not
configured with any remote. This prepares the local PR comparison; no actual
GitHub/external PR is prepared or submitted by this operation.

Actual Windows tests: two new focused tests passed in 20.008 seconds.
Complete scaffold->branch->edit->isolated test->verified local commit->review
preview->actual local bare Git push->remote ref and source bytes readback->
destination cleanup. Real child test actual 4*7=28. Replay, caller-supplied
remote, uncommitted/stale review and STOP/resume approval denied. The new
review panel requires an explicit owner-selected registered workspace and
exact approval. Integrated browser test remains separate. Existing C02/C06
support only deterministic generated arithmetic workspaces and fixed trusted
commands; arbitrary repo inspection/build, general terminal and external
GitHub push remain outside scope.
