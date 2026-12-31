# Permission dashboard, proposal receipts and data management review

Baseline: d2cf18f. Owner dashboard adds a consolidated permission control panel
using existing independently enforced routes. It lists loopback enrolled devices,
active private phone transport grants, local credential grants, reviewed custom
skills, declarative generated tools and reviewed public connectors. Disabled and
revoked entries remain labeled; unavailable inventories appear explicitly, not as
an empty authenticated account. Browser sessions retain their existing separately
scoped owner controls and exact self/master revocation rules.

Each review displays exact target, permission scope, intended revocation and a
60-second UI confirmation window. Skill disable uses a separate server-side
single-use state revision-bound approval, within its existing 120-second
monotonic deadline; direct device/credential/connector/tool revocations remain
the existing immediate owner-authenticated safety operations. UI timeout is a
review convenience, not an assertion that direct revocation endpoints require a
server-side preview. The panel cannot grant or widen permissions. No arbitrary
standing authorization is added. Existing approved local recurring workflows are
not unrestricted external permission. Disabling a grant prevents subsequent use;
in-flight actions or remote credentials are not recalled merely by displaying
a revocation receipt.

The common OwnerReview issue path now returns a review_descriptor containing
the exact scope, digest and byte count of the canonical reviewed payload,
server-display UTC expiration, relative duration and one-use indicator. Existing
outer previews retain the action-specific fields (target/operation/payload);
the descriptor does not contain approval ID, credential, arbitrary payload
text or external destinations. Display UTC is informational; enforced expiry
remains monotonic, exact scope+canonical payload comparison, single use and STOP
epoch. This covers existing OwnerReview consumers, not every separate legacy
approval implementation.

## Actual acceptance

- New disposable loopback HTTP test: explicit skill proposal digest equality,
  authorization denial, exact import, visible enabled state, mismatched state
  rejection, exact disable, replay rejection, valid audit journal, persisted
  disabled state across an actual new app/server instance.
- New deadline boundary test: monotonic expiry rejects a ticket regardless of
  display timestamp. Controlled time is not measured wall-clock expiration.
- 18/19 combined tests passed in 65.575 seconds on Windows; one existing
  SKILL.md process-restart case errored on a Windows venv redirector
  child-maintenance lock after the assertions. Exact case independently
  re-run on the direct Python 3.12 executable with the same installed
  dependencies: passed 12.332 seconds. No process owned by the failed test
  remained. 19 distinct checks passed across recordings, not a single clean
  19-test run. Full isolated TypeScript --noEmit --incremental false passed.
- Browser script tests actual device and custom skill review, cancel, revoke,
  device challenge denial and persisted skill disable. It requires a built
  candidate and real Chromium; not executed in this independent subtask.

## Independent data retention and audit review

The existing tamper-evident journal verifies authenticated HTTP status metadata,
event ciphertext digest and chain; detached checkpoint protects against rollback
if kept externally. It does not protect against a malicious workspace-key holder.
No raw bearer, request body, raw URL or response payload is logged by the journal.
The actual audit suite passed all four checks, including backup roundtrip, rollback
detection, restart and tamper/STOP behavior. The actual owner-reviewed portability
suite passed all five cases: encrypted export/import, source/target/fingerprint
denial, bounded old-disabled-memory deletion and restore, scoped dismissed
notification deletion with ordinary-root read-only policy, and revision/backup/
expiry mismatch denial. Those tests create only disposable synthetic roots.
Real owner workspace remains untouched.

I01 remains partial until every high-impact approval path renders an exact
review and passes full workflow acceptance. I07 includes real consolidated
revocation controls but requires built browser acceptance; real external account
and physical phone grant usage remain prerequisites. I09 remains partial:
logical deletion of selected disposable scope is not secure erasure, production
root application remains blocked, backup/history/cache policy is distinct and
broader retention scheduling is unavailable. See REVIEWED_PORTABILITY_RETENTION.md.
