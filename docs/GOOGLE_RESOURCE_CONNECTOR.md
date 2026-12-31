# Exact Google resource metadata

This extension reuses the existing local Windows DPAPI vault and owner-only HTTP
authorization. No new secrets or persistence schema. Each request must use an
existing exact account, provider and single read grant, then approve a one-time
90-second token bound to that account, grant, provider, and exact resource ID.

- GET /api/connectors/google/resources/health: local grant counts only; never
  represents remote authentication success.
- POST /api/connectors/google/resources/preview: provider, grant_id, account,
  resource_id.
- POST /api/connectors/google/resources/read: same fields plus approval_token.

Preview shows two fixed official GET destinations: identity verification and exact
resource metadata. Gmail returns ID/thread/labels/time; Calendar returns exact
primary calendar event ID/status/start/end/update; Drive returns exact file ID,
name/MIME/size/modified/trashed. Provider replies are untrusted, projected to
explicit fields, limited to 16 KiB, and never forwarded to models. No messages
or attachments, file download, event lists, titles or attendees, arbitrary URLs,
provider writes or social publishing. Scope, STOP and revocation must pass
before dispatch and publication. No credentials accepted by API.

OAuth access tokens must be provisioned by owner using local CLI; recommended
scope(s) per operation are shown at preview. Calendar requires both the read
scope for primary identity and calendar.events.readonly. The adapter restricts
local operations independently of remote token privileges; remote token scope
is not introspected, refreshed or automatically provisioned. The exact resource
is not fetched until the remote account matches.

Official API docs:
- https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get
- https://developers.google.com/workspace/calendar/api/v3/reference/events/get
- https://developers.google.com/workspace/drive/api/reference/rest/v3/files/get

Credential and successful API responses in tests are synthetic. Remote account
acceptance is blocked until an authorized account and narrow OAuth credential
are provided; no private account data accessed.

Actual Windows live unauthenticated HTTPS probes with fabricated non-account resource ID: Gmail 401, Calendar 403, Drive 403. No credentials or account identifier sent. This is denial evidence only. Native targeted suite: 23 cases, 22 pass and one unsupported platform skip, including 7 new exact-resource tests.
