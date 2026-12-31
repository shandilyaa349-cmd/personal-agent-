# Engineering and quality workflow

Use the existing application and its authorized development branch. Stable Windows and previous verified branches are not edited as part of this work. The local-first design, explicit approval boundary and native acceptance requirements remain mandatory.

## Before implementation
- Write a small change specification: user outcome, exact scope and non-goals, interfaces/state transitions, permission checks, failure cases and measurable acceptance criteria.
- Assign one implementation owner per independent system. Agree shared interfaces before parallel work; use isolated worktrees for independent changes. Do not edit another owner's files.
- Keep coordination, implementation and independent review separate. The coordinator integrates only reviewed diffs and checks exact combined source. Do not claim a test based on a different commit.
- Use a narrowly scoped report of any prerequisites (hardware, account authorization, memory, model availability). Blocked is not passed.

## Merge and release gate
- For Python, run the hash-pinned correctness lint, dependency compatibility validation, and all relevant unit/integration tests. For web, use strict TypeScript, the lockfile and dependency audit, production build, JavaScript tests and real browser acceptance. Android requires actual Gradle lint, unit tests, signed build and emulator acceptance; physical phone verification is separate.
- Make small reviewable changes; a second reviewer or fresh reviewer session checks exact diff, independent acceptance and permission boundary. Treat repeated failures as new test cases or checkable rules. Do not lower checks, suppress failed cases, accept simulated results or weaken a permission guard to make CI green.
- Changes to dependencies must preserve pins, locks and the release's supported platform; independently review any dependency bot PR, including release provenance, security impact and CI. No auto-merge.
- Wait for the owner-authorized merge or release approval; branch-protection enforcement and reviewer availability are repository/operator settings, not guaranteed by a Markdown file.
- Report exact source SHA, pass/fail/skip/block counts, actual artifact readback and unresolved issues. Restore and rollback must be tested on isolated data before replacing any stable installation.

## Free local reproduction

On x86-64 Linux or Windows x64, in an isolated development virtual environment:

```sh
python -m pip install --only-binary=:all: --no-deps --require-hashes -r local_agent/requirements-ci.txt
python -m ruff check --target-version py312 --select F63,F7,F82 local_agent desktop web/tests
python -m pip install -r local_agent/requirements.txt
python -m pip check
python -m unittest discover -s local_agent/tests -v
python -m unittest discover -s desktop/tests -v
```

The lint scope is initially syntax/runtime correctness (undefined names/exports, malformed forward annotations and related invalid Python constructs), not comprehensive style lint or security certification. Android lint and strict TypeScript remain independent checks. For the web app:

```sh
cd web
npm ci
npm audit --package-lock-only --audit-level=high
npm run typecheck
npm run build
node --test tests/chat-stream.test.mjs tests/chat-followup.test.mjs tests/pwa.test.mjs
```

The registry audit checks known vulnerabilities in the public NPM lockfile, including development dependencies. Its failure is actionable, not an instruction to bypass the gate; a registry outage can block an audit. It does not scan Python/Gradle CVEs. `pip check` validates installed dependency compatibility, not vulnerability presence or full lock reproducibility. The existing Python runtime ranges and portable lock require a separate platform-aware lock audit before claiming full reproducible builds.

## Dependency version/security automation

The candidate `.github/dependabot.yml` specifies weekly, bounded version-update PRs only targeting the existing development branch for pip, npm, Gradle and GitHub Actions. [GitHub's Dependabot configuration reference](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference) and [configuration location requirements](https://docs.github.com/en/code-security/concepts/supply-chain-security/about-the-dependabot-yml-file) explain that the file must be present on the default branch to activate. It is staged in this development branch only; no change to default or repository settings is implied. Security update PRs target the default branch irrespective of the version-update target. Enable alerts/security updates or move the reviewed configuration to default only with separate owner authorization; no bot PRs or settings are claimed active from this commit. Review known vulnerabilities promptly, and revalidate platform-sensitive dependencies instead of auto-merging. The custom Windows portable runtime lock is independently reviewed and is not assumed to be discovered by a package manager.

This process applies the guide's quality and security principles without introducing mandatory hosted paid services. Hosted CI must verify the candidate after integration; local checks do not certify physical Android hardware, authenticated provider accounts or general production readiness.

## Local verification for the initial gate change

Baseline source `ece17cadeef2c27838ac6acd7e7184780bbffb84`; isolated Windows Python 3.12.10/Node 26.15.1 environment. Actual checks:

- Ruff 0.17.8 syntax/runtime-correctness scan of local agent, desktop and web Python test sources: pass, zero findings. An independent intentionally undefined-name fixture returned F821 and failed as expected. Both Linux x86-64 and Windows x64 wheel downloads passed pip's require-hashes check against independently obtained official PyPI SHA-256 values.
- The real official NPM advisory audit of the unchanged public lockfile returned zero total vulnerabilities (including zero high and critical). This is a point-in-time result, not proof that every dependency is safe.
- Fresh isolated Windows installation of `local_agent/requirements.txt` succeeded; `pip check` reported no broken requirements. Existing model-boundary and role-budget regression suites: 9/9 passed (9.520 s), no real model or external account dispatch.
- Parsed both workflow and Dependabot YAML with PyYAML 6.0.3. Verified the six existing jobs and every original step remained unchanged and in order, seven added checks, no continue-on-error, and four existing-manifest entries all target the authorized development branch. This is structural validation, not a hosted Dependabot run.
- Hosted CI, default-branch activation of Dependabot, repository merge protection and cross-platform release acceptance remain separately pending.


### Windows CI execution allowance

The existing Windows regression job's wall-clock allowance is raised from 15 to 20 minutes. Previously measured successful Windows runs approached 13–15 minutes, and the additional guide-related regression coverage was observed to add approximately 90 seconds. The modest five-minute margin avoids terminating full tests merely because of setup or runner variability; the full test commands, assertions, conditions, permissions and job count are unchanged. This is a bounded execution timeout, not a skip or retry policy.
