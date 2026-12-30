"""Optional explicit local CPU-model setup for Windows x64. No cloud inference."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import stat
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

# Embedded Windows Python uses an isolated ._pth file and may omit the
# script directory from sys.path. Resolve our own trusted module explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch

PORT = 8081
PREVIEW_MODEL_PORT = 18086
ALIAS = "qwen-local"
RUNTIME = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b13815/llama-b13815-bin-win-cpu-x64.zip",
    "2c92dcb51639d40a952dacadcb2b14f92a65e2521663626fe9dc83024a391f71",
    None,
)
MODEL = (
    "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf",
    "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db",
    491400032,
)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verified(path, spec):
    _, expected, size = spec
    return path.is_file() and (size is None or path.stat().st_size == size) and digest(path) == expected


def download(path, spec):
    """Verify before promoting a uniquely named temporary download."""
    url, expected, size = spec
    if verified(path, spec):
        return
    fd, temp_name = tempfile.mkstemp(suffix=".part", dir=path.parent)
    temp = Path(temp_name)
    try:
        hasher = hashlib.sha256()
        count = 0
        with os.fdopen(fd, "wb") as out:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "PersonalAgentOS/1"}), timeout=30) as response:
                if not response.geturl().startswith("https://"):
                    raise RuntimeError("HTTPS required for downloads.")
                while chunk := response.read(1024 * 1024):
                    count += len(chunk)
                    if count > (size if size is not None else 100_000_000):
                        raise RuntimeError("Unexpected download size.")
                    out.write(chunk)
                    hasher.update(chunk)
                    if count % (25 * 1024 * 1024) < len(chunk):
                        print(f"Downloaded {count // (1024 * 1024)} MiB: {path.name}", flush=True)
        if hasher.hexdigest() != expected or (size is not None and size != count):
            raise RuntimeError("Download checksum/size mismatch. No binary has been executed.")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def extract_runtime(archive, destination):
    """Reject paths that could escape the new temporary runtime folder."""
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            path = PurePosixPath(entry.filename)
            if path.is_absolute() or ".." in path.parts or "\\" in entry.filename or any(":" in p for p in path.parts):
                raise RuntimeError("Unsafe runtime archive path.")
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise RuntimeError("Runtime archive contains symlink.")
        z.extractall(destination)
    executables = list(destination.rglob("llama-server.exe"))
    if len(executables) != 1:
        raise RuntimeError("Expected one llama-server.exe in verified release.")
    return executables[0]


def wait_for_model(proc, key, timeout=120, port=PORT):
    until = time.monotonic() + timeout
    while proc.poll() is None and time.monotonic() < until:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/health", headers={"Authorization": "Bearer " + key})
            with launch.OPENER.open(req, timeout=2) as res:
                if json.loads(res.read(4096)).get("status") == "ok":
                    return proc.poll() is None
        except (OSError, ValueError, AttributeError):
            pass
        time.sleep(1)
    return False


def model_budget(memory=None):
    """Conservative pre-launch physical RAM decision; no process started here."""
    if memory is None:
        from local_agent.resource_report import system_memory
        memory=system_memory()
    available=memory.get("available_bytes")
    if type(available) is not int or available<1536*1024**2:
        raise RuntimeError("Local model deferred: at least 1.5 GiB available physical RAM is required. Use the standard model-free launcher.")
    return {"threads":2 if available<3*1024**3 else 4,
            "context":768 if available<3*1024**3 else 1024,
            "available_bytes":available}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--preview",action="store_true",help="Use isolated candidate data and backend port.")
    parser.add_argument("--phone-bridge",action="store_true",help="Only with --preview: enable private USB TLS bridge.")
    args=parser.parse_args()
    if args.phone_bridge and not args.preview:parser.error("--phone-bridge requires --preview")
    model_port=PREVIEW_MODEL_PORT if args.preview else PORT
    if args.preview:
        from desktop import preview_launch
        backend_port=preview_launch.DEFAULT_PORT
        cache_root=preview_launch.preview_data_dir()
    else:
        backend_port=launch.PORT
        cache_root=launch.data_dir()
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        print("Optional automatic CPU setup supports Windows x64 only.")
        return 1
    try:
        if not launch.venv_interpreter().is_file():
            raise RuntimeError("Run desktop Setup_Personal_Agent.cmd first, or use portable package.")
        if not launch.port_free(model_port) or not launch.port_free(backend_port):
            raise RuntimeError("Local model or selected backend port is occupied. No other process was stopped.")
        model_budget()  # refuse even model setup/download under critical memory
        cache = cache_root / "models"
        cache.mkdir(parents=True, exist_ok=True)
        archive = cache / "llama-b13815-bin-win-cpu-x64.zip"
        model = cache / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
        needed = not (verified(archive, RUNTIME) and verified(model, MODEL))
        if needed:
            print("Optional one-time internet download: approximately 520 MB. No account, API fee, or subscription.")
            print("Files are from official llama.cpp GitHub release and Qwen Hugging Face model (Apache-2.0).")
            if input("Download and verify the files? [y/N]: ").strip().lower() != "y":
                print("Cancelled. Use Start_Personal_Agent.cmd for model-free operation.")
                return 0
            download(archive, RUNTIME)
            download(model, MODEL)
        if not verified(archive, RUNTIME) or not verified(model, MODEL):
            raise RuntimeError("Local model files did not pass integrity verification.")
        with tempfile.TemporaryDirectory(prefix="llama-runtime-", dir=cache) as temp:
            exe = extract_runtime(archive, Path(temp) / "bin")
            key = secrets.token_urlsafe(32)
            key_file = Path(temp) / "model.access"
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(key + "\n")
            if not launch.port_free(model_port) or not launch.port_free(backend_port):
                raise RuntimeError("Port conflict detected before launch.")
            budget=model_budget()  # re-sample immediately before process launch
            proc = subprocess.Popen([str(exe), "--host", "127.0.0.1", "--port", str(model_port),
                                     "--model", str(model), "--alias", ALIAS, "--ctx-size", str(budget["context"]),
                                     "--threads", str(budget["threads"]), "--api-key-file", str(key_file)], cwd=exe.parent, env=os.environ.copy())
            try:
                print("Waiting for local CPU model to load...")
                if not wait_for_model(proc, key, port=model_port):
                    raise RuntimeError("Local model failed to become ready. Standard launcher still works.")
                print("Local AI is ready. Opening Personal Agent...")
                env = os.environ.copy()
                env.pop("PERSONAL_AGENT_OLLAMA_MODEL", None)
                env["PERSONAL_AGENT_LLAMA_MODEL"] = ALIAS
                env["PERSONAL_AGENT_LLAMA_API_KEY_FILE"] = str(key_file)
                env["PERSONAL_AGENT_STREAM_LLAMA_PORT"] = str(model_port)
                child_args=([str(launch.venv_interpreter()),"-m","desktop.preview_launch","--local-model"]+(["--phone-bridge"] if args.phone_bridge else []) if args.preview else [str(launch.venv_interpreter()),str(Path(__file__).with_name("launch.py"))])
                child = subprocess.Popen(child_args,
                                         cwd=launch.ROOT, env=env)
                try:
                    return child.wait()
                finally:
                    launch.terminate_owned(child)
            finally:
                launch.terminate_owned(proc)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        print(f"Optional model launcher error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
