# Main branch CI remediation

The first hosted run 52758928413 passed Linux core and web, but Windows local inbox enumeration failed because Windows DirEntry.stat may report link count zero even for regular files. Direct Path.lstat preserves link/reparse safety and permits valid files. An independent Windows test reproduced zero vs one and confirmed the exact fix.

Android setup used a retired `tools` package. Check runner-installed required SDK components instead. The Gradle wrapper had mode 100644 after ZIP assembly; restore executable mode and invoke with bash. This keeps actual unit tests, lint and APK build enabled. The v0.4 branch demonstrated the SDK check succeeds; a new hosted run is needed to verify the complete Android build.

No application features were removed, tests weakened, CI failures ignored or the live application modified.

Actual native Windows regression on patched checkout: 80 backend run (77 passed, 3 platform-specific skipped), 24 desktop run (20 passed, 4 skipped), zero failures. Hosted CI result pending.
