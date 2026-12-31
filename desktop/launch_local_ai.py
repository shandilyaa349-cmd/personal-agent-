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
import shutil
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
PREVIEW_MODEL_PORT = 18087
KNOWN_MODEL_PORTS = (PORT, PREVIEW_MODEL_PORT, 18089)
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


DEFAULT_MODEL = "qwen2.5-0.5b"
# Publisher-owned, immutable GGUF artifacts only. The default and its alias
# are unchanged; alternative checkpoints must be explicitly selected.
MODEL_CHOICES = {
    DEFAULT_MODEL: {
        "spec": MODEL, "alias": ALIAS, "minimum_mib": 1536,
        "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "extra_args": (),
    },
    "qwen3-0.6b": {
        "spec": (
            "https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/23749fefcc72300e3a2ad315e1317431b06b590a/Qwen3-0.6B-Q8_0.gguf",
            "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031",
            639446688,
        ),
        "alias": "qwen3-0.6b-local", "minimum_mib": 2304,
        "filename": "Qwen3-0.6B-Q8_0.gguf",
        "extra_args": ("--jinja", "--chat-template-kwargs", '{"enable_thinking":false}',
                       "--reasoning-budget", "0", "--reasoning-format", "deepseek"),
    },
    "qwen3-1.7b": {
        "spec": (
            "https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/90862c4b9d2787eaed51d12237eafdfe7c5f6077/Qwen3-1.7B-Q8_0.gguf",
            "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a",
            1834426016,
        ),
        "alias": "qwen3-1.7b-local", "minimum_mib": 4608,
        "filename": "Qwen3-1.7B-Q8_0.gguf",
        "extra_args": ("--jinja", "--chat-template-kwargs", '{"enable_thinking":false}',
                       "--reasoning-budget", "0", "--reasoning-format", "deepseek"),
    },
}


def model_choice(model_id=DEFAULT_MODEL):
    try:
        return MODEL_CHOICES[model_id]
    except (KeyError, TypeError):
        raise ValueError("Unknown pinned local model.") from None


def require_available_ports(model_port, backend_port):
    # Also refuse a known active isolated preview model, even if our own
    # selected port is different. No process termination or takeover.
    if not all(launch.port_free(p) for p in sorted(set(KNOWN_MODEL_PORTS + (model_port, backend_port)))):
        raise RuntimeError("Local model or selected backend port is occupied. No other process was stopped.")


def model_server_args(exe, model, key_file, model_port, budget, model_id=DEFAULT_MODEL):
    choice = model_choice(model_id)
    return [str(exe), "--host", "127.0.0.1", "--port", str(model_port),
            "--model", str(model), "--alias", choice["alias"],
            "--ctx-size", str(budget["context"]), "--threads", str(budget["threads"]),
            "--api-key-file", str(key_file), *choice["extra_args"]]


def _reparse(info):
    return bool(getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _identity(info):
    return (info.st_dev, info.st_ino)


def _ordinary_file(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not _reparse(info)


def _directory_identities(path, *, create=False):
    path = Path(path).absolute()
    if ".." in path.parts:
        raise RuntimeError("Unsafe model cache directory.")
    identities = []
    for directory in (*reversed(path.parents), path):
        try:
            info = directory.lstat()
        except FileNotFoundError:
            if not create:
                raise
            directory.mkdir()
            info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or _reparse(info):
            raise RuntimeError("Model cache directory is redirected; installation refused.")
        identities.append(_identity(info))
    return tuple(identities)


def _directory_snapshot(path, *, create=False):
    path = Path(path).absolute()
    original = _directory_identities(path, create=create)
    canonical = path.resolve(strict=True)
    if _directory_identities(canonical) != original:
        raise RuntimeError("Model cache directory is redirected; installation refused.")
    return canonical, original


def _asset_snapshot(path):
    """Canonicalize ordinary aliases; reject links before reading/replacing assets."""
    path = Path(path).absolute()
    if not path.name or ":" in path.name or ".." in path.parts:
        raise RuntimeError("Unsafe model asset path.")
    parent, identities = _directory_snapshot(path.parent)
    try:
        original = path.lstat()
    except FileNotFoundError:
        candidate = parent / path.name
        # Do not silently accept a different, freshly appearing destination.
        try:
            candidate.lstat()
        except FileNotFoundError:
            return candidate, identities, None
        raise RuntimeError("Model asset changed during verification.")
    if not _ordinary_file(original):
        raise RuntimeError("Model file is redirected or linked; installation refused.")
    canonical = path.resolve(strict=True)
    canonical_parent, canonical_identities = _directory_snapshot(canonical.parent)
    resolved = canonical.lstat()
    if (canonical_parent != parent or canonical_identities != identities
            or not _ordinary_file(resolved) or _identity(original) != _identity(resolved)):
        raise RuntimeError("Model file is redirected or linked; installation refused.")
    fingerprint = (*_identity(resolved), resolved.st_size, resolved.st_mtime_ns)
    return canonical, identities, fingerprint


def install_assets(cache, model_id=DEFAULT_MODEL):
    choice = model_choice(model_id)
    cache = Path(cache).absolute()
    if cache.name.casefold() != "models":
        raise RuntimeError("Unsafe model cache directory.")
    # Validate both path spellings by file/directory identity, rather than
    # rejecting an ordinary expanded 8.3 short-name alias on Windows.
    cache, _ = _directory_snapshot(cache, create=True)
    archive = _asset_snapshot(cache / "llama-b13815-bin-win-cpu-x64.zip")[0]
    model = _asset_snapshot(cache / choice["filename"])[0]
    pending = [(path, spec) for path, spec in ((archive, RUNTIME), (model, choice["spec"])) if not verified(path, spec)]
    if pending:
        required = sum(spec[2] if spec[2] is not None else 100_000_000 for _, spec in pending)
        if shutil.disk_usage(cache).free < required + 512 * 1024**2:
            raise RuntimeError("Not enough disk space for verified model download.")
        print(f"Optional one-time internet download: at most {required // 1_000_000 + 1} MB in missing files.")
        print("Official llama.cpp release and Qwen Hugging Face model (Apache-2.0); no account or API fee.")
        if input("Download and verify the files? [y/N]: ").strip().lower() != "y":
            print("Cancelled. Existing models were not changed.")
            return None
        for path, spec in pending:
            download(path, spec)
    if not verified(archive, RUNTIME) or not verified(model, choice["spec"]):
        raise RuntimeError("Local model files did not pass integrity verification.")
    return archive, model


def digest(path):
    before = _asset_snapshot(path)
    if before[2] is None:
        raise FileNotFoundError("Model asset missing.")
    with os.fdopen(os.open(before[0], os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                          | getattr(os, "O_BINARY", 0)), "rb") as handle:
        def check_open():
            info = os.fstat(handle.fileno())
            if (not _ordinary_file(info)
                    or (*_identity(info), info.st_size, info.st_mtime_ns) != before[2]
                    or _asset_snapshot(path) != before):
                raise RuntimeError("Model asset changed during verification.")
        check_open()
        value = hashlib.file_digest(handle, "sha256").hexdigest()
        check_open()
        return value


def verified(path, spec):
    _, expected, size = spec
    before = _asset_snapshot(path)
    if before[2] is None:
        return False
    return ((size is None or before[2][2] == size) and digest(path) == expected
            and _asset_snapshot(path) == before)


def download(path, spec):
    """Verify before promoting a uniquely named temporary download."""
    url, expected, size = spec
    before = _asset_snapshot(path)
    path = before[0]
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
        if _asset_snapshot(path) != before:
            raise RuntimeError("Model asset changed during download; promotion refused.")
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


def model_budget(memory=None, *, model_id=DEFAULT_MODEL):
    """Conservative pre-launch physical RAM decision; no process started here."""
    if memory is None:
        from local_agent.resource_report import system_memory
        memory=system_memory()
    available=memory.get("available_bytes")
    minimum=model_choice(model_id)["minimum_mib"]
    if type(available) is not int or available<minimum*1024**2:
        raise RuntimeError(f"Local model deferred: at least {minimum / 1024:g} GiB available physical RAM is required for {model_id}. Use a smaller model or the standard model-free launcher.")
    return {"threads":2 if available<3*1024**3 else 4,
            "context":768 if available<3*1024**3 else 1024,
            "available_bytes":available}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--preview",action="store_true",help="Use isolated candidate data and backend port.")
    parser.add_argument("--phone-bridge",action="store_true",help="Only with --preview: enable private USB TLS bridge.")
    parser.add_argument("--model", choices=tuple(MODEL_CHOICES), default=DEFAULT_MODEL, help="Select exactly one pinned model; default unchanged.")
    parser.add_argument("--list-models", action="store_true", help="Show pinned local choices and admission thresholds; no launch or download.")
    parser.add_argument("--install-only", action="store_true", help="Explicitly confirm and verify missing assets without starting a model or service.")
    args=parser.parse_args()
    if args.list_models:
        for name, choice in MODEL_CHOICES.items():
            print(f"{name}: {choice['spec'][2]} bytes, {choice['minimum_mib'] / 1024:g} GiB free RAM to launch")
        return 0
    if args.phone_bridge and (not args.preview or args.install_only):parser.error("--phone-bridge requires a preview launch")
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
        if not args.install_only:
            if not launch.venv_interpreter().is_file():
                raise RuntimeError("Run desktop Setup_Personal_Agent.cmd first, or use portable package.")
            require_available_ports(model_port, backend_port)
            model_budget(model_id=args.model)
        cache = cache_root / "models"
        assets = install_assets(cache, args.model)
        if assets is None:
            return 0
        archive, model = assets
        if args.install_only:
            print(f"Verified cached assets for {args.model}. No process was started.")
            return 0
        with tempfile.TemporaryDirectory(prefix="llama-runtime-", dir=cache) as temp:
            exe = extract_runtime(archive, Path(temp) / "bin")
            key = secrets.token_urlsafe(32)
            key_file = Path(temp) / "model.access"
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(key + "\n")
            require_available_ports(model_port, backend_port)
            budget=model_budget(model_id=args.model)  # re-sample immediately before process launch
            proc = subprocess.Popen(model_server_args(exe, model, key_file, model_port, budget, args.model),
                                    cwd=exe.parent, env=os.environ.copy())
            try:
                print("Waiting for local CPU model to load...")
                if not wait_for_model(proc, key, port=model_port):
                    raise RuntimeError("Local model failed to become ready. Standard launcher still works.")
                print("Local AI is ready. Opening Personal Agent...")
                env = os.environ.copy()
                env.pop("PERSONAL_AGENT_OLLAMA_MODEL", None)
                env["PERSONAL_AGENT_LLAMA_MODEL"] = model_choice(args.model)["alias"]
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
