"""Assemble a Windows x64 portable ZIP without executing Windows binaries."""
from __future__ import annotations
import hashlib, json, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "desktop" / ".portable-build"
OUTPUT = ROOT / "desktop" / "dist" / "Personal_Agent_Windows_x64_v04_portable.zip"
PY_ZIP = CACHE / "python-embed.zip"
EXPECTED = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
SOURCE = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip"

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def extract_wheel(wheel, dest):
    with zipfile.ZipFile(wheel) as z:
        assert z.testzip() is None
        for entry in z.infolist():
            parts=Path(entry.filename).parts
            if any(p==".." for p in parts) or Path(entry.filename).is_absolute():
                raise RuntimeError("Unsafe wheel path")
            if entry.is_dir():
                continue
            if len(parts)>2 and parts[0].endswith(".data"):
                if parts[1] not in ("purelib","platlib"):
                    continue # no console scripts, headers or system paths
                parts=parts[2:]
            target=dest.joinpath(*parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            if target.exists(): raise RuntimeError(f"Overlapping wheel file: {target.name}")
            target.write_bytes(z.read(entry))

def main():
    CACHE.mkdir(parents=True,exist_ok=True)
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    if not (ROOT/"web/out/index.html").is_file():
        raise RuntimeError("Build static frontend first.")
    if not PY_ZIP.exists():
        subprocess.run(["curl","-fsSL",SOURCE,"-o",str(PY_ZIP)],check=True)
    if sha(PY_ZIP)!=EXPECTED:
        raise RuntimeError("Official Python release SHA-256 mismatch.")
    wheels=sorted((CACHE/"verified-wheels").glob("*.whl"))
    if not wheels:
        subprocess.run([sys.executable,"-m","pip","download","--only-binary=:all:","--platform","win_amd64","--python-version","3.13","--implementation","cp","--abi","cp313","--dest",str(CACHE/"verified-wheels"),"-r",str(ROOT/"desktop/portable-runtime-lock.txt")],check=True)
        wheels=sorted((CACHE/"verified-wheels").glob("*.whl"))

    locked = [line.strip().split("==") for line in (ROOT/"desktop/portable-runtime-lock.txt").read_text().splitlines() if line.strip() and not line.startswith("#")]
    expected_names = {name.lower().replace("-", "_")+"-"+version for name,version in locked}
    actual_names = {"-".join(w.name.split("-")[:2]).lower() for w in wheels}
    if actual_names != expected_names:
        raise RuntimeError("Portable dependency lock mismatch.")
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        dst=Path(tmp)/"PersonalAgentOS-v04"
        runtime=dst/"runtime"; runtime.mkdir(parents=True)
        with zipfile.ZipFile(PY_ZIP) as z:
            assert z.testzip() is None
            z.extractall(runtime)
        (runtime/"python313._pth").write_text("python313.zip\n.\nsite-packages\n..\n",encoding="utf-8")
        site=runtime/"site-packages"; site.mkdir()
        for w in wheels: extract_wheel(w,site)
        for required in ["fastapi","uvicorn","cryptography","pydantic_core","starlette","cffi","colorama"]:
            if not (site/required).exists(): raise RuntimeError(f"Missing {required}")
        if not list(site.rglob("*.pyd")): raise RuntimeError("Missing Windows native dependency binaries.")
        shutil.copytree(ROOT/"local_agent",dst/"local_agent",ignore=shutil.ignore_patterns("__pycache__","tests","*.pyc","*.sqlite*","access.token","*.key"))
        shutil.copytree(ROOT/"web/out",dst/"web/out")
        (dst/"desktop").mkdir()
        shutil.copy2(ROOT/"desktop/launch.py",dst/"desktop/launch.py")
        shutil.copy2(ROOT/"desktop/launch_local_ai.py",dst/"desktop/launch_local_ai.py")
        shutil.copy2(ROOT/"desktop/windows_acceptance.py",dst/"desktop/windows_acceptance.py")
        shutil.copy2(ROOT/"desktop/portable-runtime-lock.txt",dst/"desktop/portable-runtime-lock.txt")
        (dst/"Start_Personal_Agent.cmd").write_text('@echo off\nsetlocal\ncd /d "%~dp0"\n"%~dp0runtime\\python.exe" "%~dp0desktop\\launch.py"\nif errorlevel 1 pause\n',encoding="ascii")
        (dst/"Start_Local_AI.cmd").write_text('@echo off\nsetlocal\ncd /d "%~dp0"\n"%~dp0runtime\\python.exe" -m desktop.launch_local_ai\nif errorlevel 1 pause\n',encoding="ascii")
        (dst/"README_FIRST.txt").write_text(
            "PERSONAL AGENT v0.4 - Windows x64 portable preview\nClose any previous Personal Agent version if running. Extract the entire ZIP to a separate folder. Double-click Start_Personal_Agent.cmd. No Python/Node installation is needed.\n"
            "Keep the console open while reminders run. The dashboard opens in your default browser at http://127.0.0.1:8765/.\n"
            "Open the private access.token file yourself at the printed path and paste it only into that local dashboard. Ctrl+C stops the owned server.\n"
            "Windows 10/11 x64 required. This v0.4 package needs separate native acceptance; v0.3.1 was verified on Windows. Not a native Tauri executable.\n"
            "Optional AI: close the standard launcher, then double-click Start_Local_AI.cmd. Confirm the one-time approximately 520 MB download of verified llama.cpp and Qwen weights. No paid API or account. Reuse the already verified model if downloaded.\n"
            "Data is stored separately in your LocalAppData PersonalAgentOS folder, shared with the prior version. Back up your data before upgrading. No paid API or public server.\n"
            "Optional approved Windows actions: enter open app: notepad, open app: calculator, open app: workspace (only generated artifacts folder), open app: paint, open app: charmap, or open app: files (only private text workspace). Approve the proposal in the dashboard. Dispatched is not verified app-window completion. Arbitrary commands, hidden OS control and external communication are unsupported.\n"
            "Browser Lab is optional and requires Playwright and Chromium configured separately; not bundled. See source docs.\nNative acceptance (only explicitly authorized synthetic launches): runtime\\python.exe -m desktop.windows_acceptance --confirm-synthetic. No existing user data accessed.\n",
            encoding="utf-8")
        manifest={"python_version":"3.13.17","python_source":SOURCE,"python_sha256":EXPECTED,"wheels":[{"file":w.name,"sha256":sha(w)} for w in wheels],"status":"archive validated; Windows runtime NOT TESTED", "dependencies":"Exact package versions used by Linux backend tests, plus Windows colorama; platform-specific wheel binaries not executed."}
        (dst/"PORTABLE_MANIFEST.json").write_text(json.dumps(manifest,indent=2))
        with zipfile.ZipFile(OUTPUT,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as out:
            for file in sorted(dst.rglob("*")):
                if file.is_file(): out.write(file,file.relative_to(dst.parent))
    with zipfile.ZipFile(OUTPUT) as z:
        assert z.testzip() is None
        prefix="PersonalAgentOS-v04/"
        for binary in ("python.exe","_ctypes.pyd","_ssl.pyd"):
            assert z.read(prefix+"runtime/"+binary)[:2]==b"MZ"
        current=[*ROOT.glob("local_agent/*.py"), *ROOT.glob("web/out/**/*"),
                 ROOT/"desktop/launch.py", ROOT/"desktop/launch_local_ai.py", ROOT/"desktop/windows_acceptance.py"]
        for file in current:
            if file.is_file():
                assert z.read(prefix+file.relative_to(ROOT).as_posix())==file.read_bytes(), file.name
        for name in z.namelist():
            if not name.startswith(prefix+"runtime/"):
                if Path(name).name in (".env","access.token","memory.key","model.access") or name.endswith((".gguf",".key",".sqlite",".db",".sqlite3")):
                    raise RuntimeError("Unexpected private data in portable bundle")
        cmd=z.read(prefix+"Start_Local_AI.cmd").decode("ascii")
        assert '"%~dp0runtime\\python.exe" -m desktop.launch_local_ai' in cmd
        print(f"{len(z.namelist())} entries, {OUTPUT.stat().st_size} bytes, SHA256 {sha(OUTPUT)}")

if __name__=="__main__": main()
