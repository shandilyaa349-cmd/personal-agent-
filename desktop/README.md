# Personal Agent on Windows

This is a local application launcher, not a prebuilt Windows installer. The browser dashboard and the optional Tauri shell use the same local backend. Nothing binds to your network, exposes a public URL, or needs an account or paid AI API.

## Start (Windows 10/11)

1. Extract the **whole project** into a normal user-owned folder (do not extract only desktop). Install Python 3.11+ from https://python.org/downloads/windows/ if not installed.
2. Double-click `Setup_Personal_Agent.cmd` once. This installs pinned Python libraries in a project-private virtual environment. If `web/out/index.html` is absent, install Node.js and npm first (https://nodejs.org/) so setup can compile the static dashboard from its lockfile. Internet is only needed for package installation. `Start_Personal_Agent.cmd` does not install anything or require internet.
3. The launcher starts the agent at `http://127.0.0.1:8765/` and opens that address after both the API and dashboard respond. Manually open the **local** token file path printed in the console and paste its content into the dashboard's token prompt. Never share the token or paste it into a third-party page. No token is passed in a URL or printed by the launcher.
4. Keep the terminal open to allow reminders to run. Ctrl+C stops only the backend that was started by this launch. If port 8765 is busy, the launcher refuses to start instead of terminating any existing process.
5. Subsequent use: double-click `Start_Personal_Agent.cmd`.

Your new project's data lives in `%LOCALAPPDATA%\PersonalAgentOS` on Windows (or `~/.local/share/PersonalAgentOS` on Linux). It is distinct from ANSU. Uninstall is reversible: stop the program and delete the extracted workspace. Data is retained until you intentionally remove its private data directory. Do not delete it if you need your saved tasks and memories.

## Optional Tauri native window

This source is deliberately a minimal local-window wrapper. No shell, filesystem, updater or remote capability is enabled; all actions use the normal authenticated localhost HTTP API. Navigations outside the exact local origin are refused and new WebView windows denied. Do not grant IPC access to remote URLs.

Install Rust stable, Visual Studio C++ Build Tools, and WebView2 as described in [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/). In PowerShell run:

```powershell
cd desktop
.\Start_Personal_Agent.ps1 -NoBrowser
# Leave that process running; open a separate PowerShell in the same project.
cd desktop\src-tauri
cargo test
cargo run
# Optional Windows desktop executable:
cargo build --release
```

The release executable should be under `target/release/personal-agent-desktop.exe` **only after a successful Windows build**. It is a shell and still requires the separately running local backend. No Windows native binary or installer has been verified in this environment. To verify Windows CI, use a `windows-latest` worker and execute `cargo test --manifest-path desktop/src-tauri/Cargo.toml`, then `cargo build --release --manifest-path desktop/src-tauri/Cargo.toml` with Rust and WebView2 prerequisites. Review dependencies and generate a Cargo.lock before production distribution.

## Checks

Run `python -m unittest discover -s desktop/tests -v` from the project root. The portable launcher tests validate fixed loopback binding, origin checks, data path and owned-process cleanup. Windows-specific execution and native shell compilation require a Windows test machine. Backend and web integration status is documented separately. No background system service or paid subscription is installed.

## Portable Windows x64 ZIP (no Python or Node installation)

The optional portable distribution bundles official CPython 3.13.17 Windows x64 embeddable runtime, its published release SHA-256 verified, target-specific Windows wheels for twenty exact pinned package versions, the static dashboard, and local agent source. Extract the whole portable ZIP and double-click the top-level `Start_Personal_Agent.cmd`. Do not launch from inside a ZIP viewer. It starts an owned loopback-only Python process and opens your ordinary browser. Windows 10/11 x64 and a browser are required. This is an archive-validated portable preview, not an independently executed Windows binary or Tauri package. Windows runtime, DPAPI/ACL behavior, and installation have not been tested.

For developers: from project root with a completed `web/out`, run `python desktop/build_windows_portable.py`. The build downloads the official runtime and exact pinned target wheels if missing, verifies the interpreter archive checksum, then produces `desktop/dist/Personal_Agent_Windows_x64_v03_portable.zip`. The distribution manifest records every wheel hash. Its runtime contains no user token, encryption key or database; they are created in the new private data directory at first launch. Full Windows runtime smoke is still required. Optional locally hosted models require their own explicitly configured local model servers and weights; none are bundled.

## Optional offline AI on Windows (separate launcher)

1. Close the standard launcher if it is running.
2. Double-click **Start_Local_AI.cmd** (top level of portable ZIP, or desktop folder in source checkout after setup).
3. Confirm the approximately 520 MB one-time download of the official llama.cpp CPU release and pinned Qwen2.5 0.5B Instruct Q4_K_M model. Both files are SHA-256 verified and stored under LocalAppData/PersonalAgentOS/models. Qwen weights are Apache-2.0 licensed; no billing account.
4. The launcher's local model uses fixed loopback 127.0.0.1:8081, waits for its health endpoint with a freshly generated per-run API key (private key file, removed at exit) and starts the agent with the qwen-local alias. It refuses occupied ports rather than killing existing services.
5. Stop using Ctrl+C. On subsequent launches the previously downloaded files are integrity-checked; no internet is necessary. Standard Start_Personal_Agent.cmd remains usable without any model.

This optional launcher ships as source and is not yet Windows-tested. Model quality, CPU speed and Windows system runtime dependencies are unverified. A 0.5B model has limited reasoning and language ability; verify all its drafts. Sensitive replies still require approval. No weights or llama.cpp binaries are embedded in the portable ZIP.

## Approved Windows app launches (v0.2)

The dashboard can propose one of three actions: open Notepad, open Calculator, or open the app-owned generated-artifacts folder at `%LOCALAPPDATA%\PersonalAgentOS\artifacts` (see the main project data-path documentation if using a different data directory). The backend requires a separate explicit approval before dispatch. Only fixed Windows system executables and the fixed generated-artifacts path (never the token/database parent data folder) are supported. Arbitrary commands, arbitrary files, scripts, keyboard/mouse automation, credential actions and external communication are not supported.

"Dispatched" means the operating system accepted the process launch, not that an app window was independently observed, or that a task inside that app completed. A nonzero immediate exit or missing executable reports failure. Non-Windows systems report unsupported. The launcher does not terminate these owner-approved desktop apps when Personal Agent exits.

Windows CI should run `python -m unittest discover -s desktop/tests -v` using the same source checkout; these app-dispatch tests mock Windows processes and do not constitute a live desktop test. To complete live acceptance on your Windows machine, open Personal Agent and propose each action from the dashboard, check that it opens only after approval, observe the expected window/app-owned folder yourself, then reject a fresh action and verify no new window is launched. Try unsupported arbitrary commands and confirm they cannot launch. Never enter sensitive content during these tests.

## v0.3 approved desktop scope and native acceptance

The exact command `open app: files` opens only the private app-owned text workspace at `%LOCALAPPDATA%\PersonalAgentOS\workspace` after approval; both Explorer targets reject reparse points and never open the private data parent. In addition to Notepad, Calculator and the app-owned generated artifacts folder, the exact commands `open app: paint` and `open app: charmap` dispatch Windows Paint and Character Map only when their fixed system executables exist. No executable is searched through PATH, no arbitrary URLs, scripts, shell arguments, global mouse/keyboard actions, screenshots or hidden posting are performed. Approve the exact target in the dashboard; this does not grant general computer control. A dispatch result is not proof of a visible app window or completed work inside it.

The model launcher now starts as `python -m desktop.launch_local_ai` from the project root, and resolves its own trusted module directory explicitly even when Python is isolated by an embedded `._pth` file. Windows native command execution itself still needs acceptance testing.

After extracting the portable ZIP, open PowerShell **in the extracted root** and run (only if you want the selected benign apps to open):

```powershell
.\runtime\python.exe -m desktop.windows_acceptance --confirm-synthetic --actions notepad calculator workspace paint charmap files
```

This starts a separate temporary synthetic backend on a random loopback port (no existing user data), asserts cancellation and unsupported command rejection, waits to verify each action remains awaiting approval, explicitly approves the listed actions, then reports backend dispatch status. It does not forcibly close any app windows. You should observe the expected windows yourself and close them normally. If a system binary is missing, the script reports failure; no fallback shell or URI is used. The automated Linux unit suite validates the import-path regression and mocked Windows dispatch; this native acceptance script is not yet executed on Windows in the build environment.

## Isolated v0.7 Windows candidate build (verified prior runtime)
Run from a clean release checkout on Windows with Git, Node/npm and Python available to the builder:
```powershell
$sha = git rev-parse HEAD
python desktop/build_windows_candidate.py --prior-archive "C:\Users\shand\PersonalAgentOS-v0.4-QA\Personal_Agent_OS_Windows_x64_v0.4_Portable.zip" --expect-source $sha
```
The builder first verifies the prior full ZIP SHA-256 (64cefe30d403b0faed5c629ff8ce512d6247cb5ac72e2f8620f54712d5377c2f), reuses only its runtime/ bytes, checks the unchanged runtime lock, and builds static UI from an exact Git-source staging area. Archive entry timestamps/order are fixed; source, web and runtime file hashes, source SHA and build ID are recorded in PORTABLE_MANIFEST.json. Source compilation inputs are pinned; byte-identical builds across different Node/toolchain versions are not asserted. No old application source, models, device grants, credentials, database, browser caches or local tokens are copied.

Extract the complete candidate ZIP into a new folder, not over the stable installation. Start_Personal_Agent.cmd launches the candidate only at 127.0.0.1:8777 using LocalAppData/PersonalAgentOS-preview-v07; it refuses busy ports, does not kill another process and never reads/displays the token value. Start_Local_AI.cmd is optional, prompts before downloading and uses the isolated candidate cache. It refuses occupied 8081/8777 ports. This is not a signed installer or native Tauri build.

Native acceptance of the extracted artifact (explicitly authorized synthetic only):
```powershell
runtime\python.exe -m desktop.candidate_acceptance --confirm-synthetic
```
It verifies the packaged file manifest, runs the actual embedded Windows interpreter and candidate launcher on a disposable port/data directory, tests local dashboard, authentication, confirmed workflow and DOCX download, STOP/resume, and then requests owned-process shutdown. It does not run live model inference or launch third-party apps.


## Optional Hugging Face model selection

The default remains the tested Qwen2.5-0.5B-Instruct Q4_K_M. The optional official Qwen3 text-only Q8_0 choices use immutable repository revision, exact byte length and SHA-256 validation before activation. Select one model only; the launcher will never terminate another occupied instance or switch an active service behind your back.

From an extracted candidate root, run:
```powershell
.\runtime\python.exe -m desktop.launch_local_ai --list-models
.\runtime\python.exe -m desktop.launch_local_ai --preview --model qwen3-0.6b --install-only
.\runtime\python.exe -m desktop.launch_local_ai --preview --model qwen3-0.6b
```
For a source checkout with Python installed, replace `.\runtime\python.exe` with `python`. Use the original start command or `--model qwen2.5-0.5b` to return to the default. A download is always separately confirmed; `--install-only` performs verification without starting any model or backend. The selected model is launched only after selected backend and known model ports are vacant and physical RAM admission passes twice. Qwen3 uses the pinned llama.cpp Jinja non-thinking template and zero reasoning-budget to support bounded, low-latency drafting; all tool permissions remain outside the model. Nothing binds publicly and no inference-service account or subscription is required. Alternative model quality/live Windows inference must be accepted separately; this is not proof of Dot parity.

| Model | Official immutable artifact | Bytes | Conservative free RAM admission |
|---|---|---:|---:|
| Qwen2.5-0.5B | [Qwen official pin](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) | 491400032 | 1.5 GiB |
| Qwen3-0.6B | [Qwen official pin](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/tree/23749fefcc72300e3a2ad315e1317431b06b590a) | 639446688 | 2.25 GiB |
| Qwen3-1.7B | [Qwen official pin](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/tree/90862c4b9d2787eaed51d12237eafdfe7c5f6077) | 1834426016 | 4.5 GiB |

All are Apache-2.0. Free RAM thresholds are conservative project policy, not vendor memory claims or benchmark results. Qwen3.5-0.8B GGUF (ggml-org converter) also exists but is multimodal research/prototyping-oriented and not selected until actual runtime compatibility and task quality are tested. The 1.7B option is for a quieter/larger-memory system, not this laptop's current live session. Existing MiniLM semantic retrieval remains independent; do not load a second model concurrently on low RAM. Models and API keys are not bundled or committed.

Reference: [pinned llama.cpp b13815 server flags](https://github.com/ggml-org/llama.cpp/blob/b13815/tools/server/README.md).
