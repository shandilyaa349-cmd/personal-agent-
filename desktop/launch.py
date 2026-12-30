"""Free, local-only launcher. Never reads/displays the bearer token."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}/"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def data_dir() -> Path:
    base = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" and "LOCALAPPDATA" in os.environ else Path.home() / ".local" / "share"
    return base / "PersonalAgentOS"


def venv_interpreter(root: Path = ROOT) -> Path:
    portable = root / "runtime" / "python.exe"
    if os.name == "nt" and portable.is_file():
        return portable
    return root / "desktop" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def port_free(port: int = PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((HOST, port))
            return True
        except OSError:
            return False


def readiness(proc: subprocess.Popen, timeout: float = 20.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end and proc.poll() is None:
        try:
            with OPENER.open(URL + "api/health", timeout=1) as res:
                body = json.loads(res.read(8192))
            if body.get("status") == "ok" and body.get("mode") == "deterministic-local":
                # Check the dashboard itself, not just an API.
                with OPENER.open(URL, timeout=2) as res:
                    if res.status == 200 and "text/html" in res.headers.get("Content-Type", ""):
                        return proc.poll() is None
        except (OSError, ValueError, AttributeError):
            pass
        time.sleep(.25)
    return False


def setup() -> None:
    if sys.version_info < (3, 11):
        raise RuntimeError("Python 3.11+ required.")
    if os.name == "nt" and (ROOT / "runtime" / "python.exe").is_file():
        return  # Portable distribution is already provisioned; no network/install.
    if not venv_interpreter().exists():
        import venv  # Not provided by embedded Python; only source setup uses it.
        venv.EnvBuilder(with_pip=True).create(ROOT / "desktop" / ".venv")
    subprocess.run([str(venv_interpreter()), "-m", "pip", "install", "-r", str(ROOT / "local_agent" / "requirements.txt")], cwd=ROOT, check=True)
    if not (ROOT / "web" / "out" / "index.html").is_file():
        npm = "npm.cmd" if os.name == "nt" else "npm"
        web = ROOT / "web"
        if not (web / "package-lock.json").is_file():
            raise RuntimeError("Frontend lockfile missing. Build from the verified frontend source before launching.")
        subprocess.run([npm, "ci"], cwd=web, check=True, shell=False)
        subprocess.run([npm, "run", "build"], cwd=web, check=True, shell=False)


def terminate_owned(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", action="store_true", help="Explicitly install required local dependencies; internet needed once.")
    parser.add_argument("--no-browser", action="store_true", help="Keep the local backend running without launching a browser.")
    args = parser.parse_args()
    try:
        if args.setup:
            setup()
        py = venv_interpreter()
        if not py.is_file():
            raise RuntimeError("Run Setup_Personal_Agent.cmd once (or: python desktop/launch.py --setup).")
        if not (ROOT / "web" / "out" / "index.html").is_file():
            raise RuntimeError("Dashboard build missing. Run the explicit setup step.")
        if not port_free():
            raise RuntimeError("Port 8765 is occupied. Stop your existing server yourself; this launcher will not terminate another process.")
        directory = data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen([str(py), "-m", "local_agent", "--data-dir", str(directory), "--port", str(PORT)], cwd=ROOT)
        try:
            if not readiness(proc):
                raise RuntimeError("Local dashboard was not ready. Read the server's error output; no existing server was stopped.")
            print(f"Dashboard: {URL}")
            print(f"Open the token file yourself: {directory / 'access.token'}")
            print("Keep this console open. Press Ctrl+C to stop the owned server.")
            if not args.no_browser and not webbrowser.open(URL, new=2):
                print("Open the dashboard URL manually.")
            return proc.wait()
        except KeyboardInterrupt:
            return 0
        finally:
            terminate_owned(proc)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Launcher error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
