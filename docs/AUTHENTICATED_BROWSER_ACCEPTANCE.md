# Real loopback authenticated browser acceptance (B06 scoped)

The browser lab now includes a separate owner-operated Chromium profile, opened only after owner approval. A real disposable localhost HTTP portal authenticates one fixed synthetic account and issues an expiring HttpOnly/SameSite cookie; an exact loopback-only proxy forwards the permitted paths to the socket and rejects all other destinations and methods. The browser additionally blocks non-main-frame requests, unapproved paths, cross-origin requests, WebSockets, downloads, scripts and service workers. No OS-level network sandbox or real external accounts are claimed. HTTP is used only for disposable loopback lab data; never use a real password or third-party login.

The owner sees the native window and manually enters the synthetic credential, without app credential input or screenshots. Explicit handback verifies the authenticated page, followed by separate approvals to close and restart the same product-created profile. Cookie state persists across browser relaunch within the five-minute lab lease, not across backend restarts. Browser password manager is disabled in the product-created profile; sandbox account cookie is browser-managed, not exported by the app. No user's existing browser profile is used. Session status reports only scope, state and counters. One worker slot and 768 MiB minimum available memory are enforced. Global STOP, explicit revoke or lease expiry closes the owned context and removes its exact private scratch profile. Cleanup is reported as unconfirmed on failure; STOP then refuses resume until cleanup is verified.

## Native test evidence

Two tests passed in 18.370 seconds with the bundled Windows Python + Playwright browser add-on and actual installed Google Chrome. The test drove the actual isolated Chromium login controls in a headless native context, not a fake HTTP response or an application-side credential endpoint:
- one rejected wrong synthetic credential;
- one successful login to the actual loopback server;
- three explicitly blocked Chromium navigations (unapproved route on same portal, another loopback port, external HTTPS hostname);
- independent real proxy-denial test (CONNECT, unapproved loopback port, unapproved route, PUT);
- owner auth, initial approval and exact scope checks, stale start token denial;
- authenticated page read after handback; browser context closed, scoped profile retained; separately authorized new context reused the Chromium cookie and authenticated again;
- exactly one successful login, two authenticated portal reads, 29 aggregate network denials (including browser background traffic);
- STOP revoked scope and removed scratch profile; resume did not restore stale lease; no synthetic password stored in agent.sqlite.

Physical headed manual login by an actual owner, real private third-party account navigation, durable authenticated profile across app restart, and OS-level network/proxy bypass enforcement have **not** been independently accepted. B06 stays partial rather than misrepresenting the synthetic test as a real authenticated account integration. No real account, actual user browser, payment or purchase used.


## B10 disposable approved mock reservation

The same isolated authenticated local portal now offers an exact quantity (1–5), fixed synthetic crate price, USD total and canonical SHA-256 digest. The approved quote is read from the actual Chromium-rendered portal, not merely returned by the API. A second independent owner approval must match that exact immutable quote within one minute. The portal only permits the exact mock reservation POST for the owned browser phase, requires the authenticated cookie and per-quote nonce, consumes approval before recording an in-memory mock receipt and then independently reads the actual receipt page. Replay and wrong digest/false confirmation are rejected.

Second native run: two tests passed in 12.036 seconds. Real Chromium entered synthetic login, verified cookie persistence across relaunch, rendered three crates at 1,250 cents each (3,750 cents total), rejected wrong digest and false approval, sent one exact disposable localhost mock POST and read the actual receipt independently. Receipt ID 859c93b2e4891bf929650748cae12233, approved digest 15fbc13de33d12504ace6bc2a4c3b08c8c6f003678f6af0316580148ef9a919b. Counters: 1 mock reservation, 1 independent mock receipt read, 33 aggregate blocked network events. Replay denied. Scope revoked and scratch profile cleaned. No actual merchant, external order, real payment or account used, and no real transaction endpoint exists. B10 scoped transaction approval is demonstrated; genuine external account transaction assistance remains partial and requires separate owner authorization, provider and security acceptance.
