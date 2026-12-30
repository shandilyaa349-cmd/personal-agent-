# CI remediation: v0.4 development candidate

Base run: [52758928413](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52758928413), original public main. Core and web passed; Windows and Android failed.

## Windows
[Windows job 163294397198](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52758928413/job/163294397198) reported an empty inbox for three tests. On Windows, Python exposes incomplete DirEntry.stat metadata (including zero link count); previously list_messages rejected all files because _regular requires exactly one link. Direct Path.lstat obtains full metadata without following symlinks. Preserve reparse, hardlink, directory, size and traversal restrictions, plus independent safe-open and fstat checks. Added regression ensuring list_messages does not rely on DirEntry.stat.

## Android
[Android job 163294397614](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52758928413/job/163294397614) stopped before Gradle because sdkmanager could not find obsolete package tools. The action replaced an installed sdkmanager with version 16.0, then invoked sdkmanager tools. Runner log confirms installed cmdline-tools/latest; the [official GitHub runner image manifest](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md) includes SDK platform 36 and build-tools 36.0.0. Remove legacy action and verify these components via direct path, installing only explicit required packages if absent. No blanket license acceptance. Gradle tests, lint and assemble steps are retained.

## Local evidence
Linux inbox suite: 10/10. Linux backend full suite: 80/80; Linux desktop: 24/24, using temporary fixtures. These tests are not hosted CI or physical device tests. Both Windows and Android jobs must run on the new branch to confirm remediation. No code pushed by QA reviewer.

## Actual isolated Windows verification
On the connected Windows laptop with Python 3.12.10, a temporary synthetic file reproduced `DirEntry.stat(follow_symlinks=False).st_nlink == 0` and `Path.lstat().st_nlink == 1`. The fixed inbox suite ran 10 tests: 9 passed, one skipped for Windows symlink-creation privilege, zero failures (0.393 seconds). Hardlink rejection passed. Only the scoped module and inbox tests were copied to an automatically cleaned temporary folder; the live v0.3 installation and its data were not touched. Hosted Windows regression remains pending.
