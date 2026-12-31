# Google desktop account authorization (local owner-operated CLI)

This is a **bounded desktop OAuth helper**, not an authenticated-account acceptance claim. It is an optional route to provision the existing scope-exact Windows credential vault. No cloud broker, service subscription, token scraping, Google password, OTP, refresh token, or third-party API key is collected. The app does not grant itself permission and does not send email or mutate Google data.

## One-time prerequisites

1. In the owner's own Google Cloud project, enable only the desired official API (Gmail, Calendar, or Drive). Configure the OAuth consent screen and register the consenting account according to Google's current instructions and restrictions. Create an OAuth client of type **Desktop app**. Download its client JSON locally. Keep it outside source control and app artifacts; do not paste it in chat. Google can require verification or test-user enrollment for sensitive/restricted scopes, particularly Gmail.
2. Use an already initialized Windows Personal Agent OS data directory with DPAPI available and STOP not active. Do not share its owner token. Use the exact candidate data directory, not the stable installation, when testing a candidate.
3. In an interactive terminal at the candidate application root, run (substitute the actual local paths):

       runtime\python.exe -m local_agent.google_oauth --data-dir "<initialized-private-app-data-directory>" --client-config "<owner-desktop-client-json>" --provider gmail

   Replace `gmail` with `calendar` or `drive` for a separate authorization. In a development checkout, use the Python environment containing this project and its dependencies.

4. Enter the **exact** intended Google account email, review the printed scopes, and type AUTHORIZE. The system browser opens the fixed Google consent URL. Sign in and consent yourself. The callback is bound to a random IPv4 loopback port only; there is no public listener and no need to copy an authorization code.
5. After consent, the helper exchanges the one-time code and checks only the exact remote account identity using the existing metadata endpoint. Type STORE only if you wish to persist the grant. The credential is protected using the existing DPAPI CurrentUser vault. A separate per-action review remains mandatory in the application's Google metadata and exact-resource panels.

| Provider | OAuth scopes requested |
|---|---|
| Gmail | `https://www.googleapis.com/auth/gmail.metadata` |
| Calendar | `https://www.googleapis.com/auth/calendar.calendarlist.readonly`, `https://www.googleapis.com/auth/calendar.events.readonly` |
| Drive | `https://www.googleapis.com/auth/drive.metadata.readonly` |

The Calendar helper requests both exact identity and event metadata scopes, because the existing exact-resource reader first checks primary calendar identity. Requested/returned scope sets must match exactly; a broader or incomplete grant fails closed. No message body, calendar attendee list, or Drive file content is exposed by this helper. Provider permissions may be broader than the specific metadata fields selectable by the app; the application additionally restricts fixed destinations and fields.

The helper uses authorization code plus PKCE S256, a random state, a bounded three-minute lifetime, an exact loopback Host/path, bounded callback input and token response, fixed HTTPS token endpoint with redirects and environment proxies disabled, and single-use code exchange. An interrupted or denied flow does not provision a credential. Callback content, codes and tokens are never printed; the fixed callback response contains no credential. The CLI rechecks the durable STOP event and data file identity, including STOP/resume between polls. Secure storage still uses the prior local vault reset/maintenance checks. No refresh token or ID token is retained or accepted; the remote access token expires according to Google's response. A local grant can remain listed after expiry; remote reads will fail and need a new explicit consent and local replacement. Revoke unwanted grants using the existing vault CLI, and use the Google Account security controls to revoke Google's consent if desired. Local revoke alone is not remote revocation.

## Verification status

Windows acceptance: eight actual tests passed on the candidate's existing portable runtime. These include a real local TCP loopback callback with invalid state rejected, one accepted callback, replay rejection, loopback listener closure, PKCE proof, exact scope and one-use exchange, denial and expiry, broader/partial scope/refresh/redirect/cancel/oversize rejection, wrong-account and local storage denial, synthetic identity to actual DPAPI encrypt/reopen/read/revoke, and durable STOP/resume observation. Provider responses are **synthetic HTTP transport fixtures**, not actual Google consent or authenticated metadata. Live F04/F05/F06 acceptance remains blocked without the owner's registered Desktop OAuth client and explicit account consent. No browser login or external real account access was attempted in this QA run. This helper improves F03 infrastructure; it does not establish unrestricted REST connector support.

Official references: [OAuth 2.0 for Desktop Apps](https://developers.google.com/identity/protocols/oauth2/native-app), [Loopback redirect migration](https://developers.google.com/identity/protocols/oauth2/resources/loopback-migration), and [OAuth best practices](https://developers.google.com/identity/protocols/oauth2/resources/best-practices).
