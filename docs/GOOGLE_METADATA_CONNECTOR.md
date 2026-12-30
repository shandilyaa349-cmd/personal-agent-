# Google Workspace read-only connector boundary

This candidate adds fixed, owner-approved account metadata verification for
Gmail, Calendar and Drive. Each request requires a separate local Windows DPAPI
grant and a fresh, 90-second, single-use approval bound to provider, grant and
exact case-sensitive account identifier. Only bearer access tokens provisioned
through the existing interactive local vault CLI are accepted; no HTTP token
entry, OAuth refresh, account linking wizard, message/event/file content, or
external writes. Local grant scope constrains the adapter, but does not verify
the full scope of the remote OAuth token; the owner must obtain the narrow token
through their own authorized Google OAuth project. Never paste tokens into chat.

Owner-only endpoints:

- GET /api/connectors/google/capabilities (no network)
- POST /api/connectors/google/preview {provider, grant_id, account}
- POST /api/connectors/google/read {provider, grant_id, account, approval_token}

The preview reveals exact fixed GET destination and projected fields, not a
remote response. The read returns only account_matched=true after validating
the provider's response, not the email, body or credential. No configurable
host or scope, arbitrary connectors, redirects, proxies, retries, list traversal,
account mutation, social publishing or outreach.

Official provider method references:
- https://developers.google.com/workspace/gmail/api/reference/rest/v1/users/getProfile
- https://developers.google.com/workspace/calendar/api/v3/reference/calendarList/get
- https://developers.google.com/workspace/drive/api/reference/rest/v3/about/get
- https://developers.google.com/workspace/calendar/api/auth

Fixture tests substitute a synthetic transport and synthetic vault; successful
responses are not authenticated live Google account acceptance. Actual owner
credentials were not accessed. Real Gmail, Calendar and Drive account
verification remains blocked until the user configures approved narrow OAuth
access tokens. Social connectors are unsupported. No paid APIs are required by
this implementation, but provider availability, quotas, verification and
account eligibility remain external conditions.

Actual Windows live unauthenticated HTTPS probe against all three fixed endpoints: Gmail 401, Calendar 401, Drive 401. No bearer token, account identifier, or private user data sent. This verifies denial only, not authenticated success. Native targeted suite: 16 cases, 15 passed, one unsupported-platform skip, including actual Windows DPAPI roundtrip and six new Google boundary tests.
