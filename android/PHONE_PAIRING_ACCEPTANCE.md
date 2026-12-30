# v0.7 Android private phone link — release-candidate acceptance gate

This is an offline-first Android client plus an explicitly authorized **USB-only**
desktop link. No public server, local LAN bind, cloud relay, browser control, terminal,
phone notification upload, background sync or owner access token is part of this link.

## Candidate installation

The debug variant uses Android application ID com.aman.personalagent.candidate,
display label Personal Agent Candidate, versionCode 7, versionName 0.7.0-candidate.
This is intentionally separate from com.aman.personalagent (stable/previous APK).
Do not uninstall the existing app. The candidate has a separate app sandbox, Android
Keystore namespace, Room database and app-specific preferences. No literal provider
authority was added; dependencies using the applicationId placeholder resolve under
the candidate ID. Confirm both packages exist independently with package inspection
on the physical device before claiming side-by-side acceptance. GitHub debug signing
keys can differ between builds; if updating the candidate, do not uninstall the
stable application. No physical-device install was performed for this report.

## Explicit owner pairing flow

1. Enable USB debugging only on your owner-controlled Android phone and authorize
   the corresponding trusted laptop via the Android system USB prompt.
2. Start the separately approved desktop TLS phone bridge. The laptop listener
   remains 127.0.0.1:18787; never expose it to LAN/public networking. With the
   single authorized phone attached, run adb reverse tcp:18787 tcp:18787 only
   after reviewing the exact ADB serial and phone. The Android client cannot
   enable debugging, start reverse forwarding, or bypass permissions.
3. Candidate Setup > Private desktop link > Create phone identity. The key is
   non-exportable AndroidKeyStore P-256; hardware-backed protection depends on
   the device. Copy only the displayed public X.509 SPKI key and compare the
   SHA-256 phone fingerprint on the trusted desktop. The owner selects the
   exact approved read scopes and creates a short-lived desktop offer.
4. Transfer the desktop offer JSON safely. Either paste the QR's JSON text
   manually or use Choose QR image (only a user-selected content URI; maximum
   2 MiB, 1600x1600 and 2,560,000 pixels). QR decoding is local with ZXing Core
   3.5.3, published under Apache-2.0:
   https://github.com/zxing/zxing/releases/tag/zxing-3.5.3 and
   https://github.com/zxing/zxing/blob/zxing-3.5.3/LICENSE.
   No camera permission, storage permission, automatic scanner or QR network lookup.
5. Press Review pasted offer. Review does no network work. Verify the exact
   scopes, endpoint and phone fingerprint, then independently copy and compare
   the desktop's full TLS certificate SHA-256 with the displayed value. Press
   Authorize this exact paired device only after the two devices agree.
6. Each scope button now requests a fresh signed nonce from the paired
   desktop. The phone validates the canonical exact challenge, certificate pin,
   resource scope, one-use ID and UTC expiry, then signs with its local
   AndroidKeyStore key. Only the exact pre-approved read result is shown:
   status; one conversation's latest 20 messages; one job's metadata; or one
   activity/notification metadata item. Nothing is sent or acted on.
7. On STOP, focus loss, backgrounding or cancelling, local request generation
   is invalidated immediately and any connection is closed; ephemeral displayed
   snapshots are cleared on STOP/backgrounding. The desktop's own STOP and
   revocation checks must also reject fresh or previously issued proofs.
   A request already sent before cancellation may complete on the desktop;
   its result is discarded, with no automatic retry.
8. To remove access, revoke the grant on the trusted desktop. Remove local
   pairing identity deletes the app's grant metadata and the AndroidKeyStore
   key after explicit confirmation. A rotated/expired bridge cert needs a new
   out-of-band verified offer and fresh enrollment; no silent trust fallback.

## Security implementation

- Fixed URL https://127.0.0.1:18787 and three fixed read-only pairing paths; no
  redirects, proxies, plaintext HTTP, configurable host, cookies, bearer
  owner credential or automatic request loop.
- Internet permission is needed for the loopback TLS socket; cleartext
  traffic is disabled. It is **not** an OS-enforced host-level network sandbox:
  source-level fixed origin/path and pinned TLS are the controls. Existing
  external browser handoff remains a deliberate system-browser action,
  not agent-controlled web browsing.
- Trust manager requires exact DER certificate SHA-256, valid not-before and
  not-after period, explicit loopback IP SAN, self-signature and permitted TLS
  server usage. The paired certificate alone is the temporary trust anchor,
  standard HTTPS hostname verification remains enabled. Wrong cert, expired
  cert, different origin and validation failures have no trust-all fallback.
- Signed canonical JSON binds protocol version, offer/challenge ID, exact
  device fingerprint/ID, sorted concrete scopes, nonce, expiry and certificate
  SHA-256; enrollment also binds the fixed endpoint. Private key stays
  AndroidKeyStore and is never serialized or transmitted.
- Device grant metadata (non-secret ID, public fingerprint, cert pin, exact
  scopes) is persisted in app-private preferences; no access token, credentials,
  offer, snapshot content or real phone notification is persisted by this client.
- Bounded request/response sizes and connect/read timeouts; no background mic,
  hidden recording or direct calling changes. Existing explicit on-device speech,
  call-screening role and ACTION_DIAL remain unchanged.

## Test evidence and outstanding acceptance

Source base: green v0.6 commit 2a25eecb8ce6ffb7edaa7107ce890f9e70c9a4d8.

Actual Windows adb devices -l again returned zero entries. No unauthorized scan,
pair, reverse forwarding, installation, connection to physical phone, speech,
real calls or private notification read. The local Android build command
gradlew.bat testDebugUnitTest lintDebug assembleDebug assembleDebugAndroidTest
--offline was actually attempted and blocked before Gradle because JAVA_HOME
is unset and no Java command exists in PATH. No local test pass is claimed.

Added JVM tests for exact canonical signatures, changed certificate/resource/nonce
or expiry, strict scope/encoding, actual ZXing synthetic QR decoding and bounds,
and trusted-pin/expired/wrong-IP TLS certificate validation. Public test PEM
certificates contain no private key, are not used for the bridge. Added Android
instrumentation that generates an isolated non-exportable Keystore fixture key,
verifies ECDSA signature against its SPKI and deletes it. **Hosted Gradle CI
must compile and execute JVM tests and compile instrumentation; physical device
acceptance is mandatory to validate actual Android Keystore, TLS, QR picker,
USB reverse and calling/speech behavior**. These are not proven by server-only
TLS simulation.

Release checks after owner authorizes real phone: verify candidate side-by-side,
debugging prompt/adb devices serial, explicit reverse and loopback listener,
correct QR image/text import, wrong pin denied, expiry denied, exact scoped
read, cross-scope refusal, revocation, desktop STOP, phone STOP, foreground loss
and replay refusal. Remove USB reverse at end. Verify existing voice and
dialer controls using synthetic inputs only, no real call. No public port.
