"""Deterministic-archive Windows candidate from exact tracked source and a verified prior runtime.

Only runtime/ bytes from the pinned prior archive are reused. No private data,
credentials, model weights, old application code or already-installed server is read.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parent.parent
PRIOR_SHA="64cefe30d403b0faed5c629ff8ce512d6247cb5ac72e2f8620f54712d5377c2f"
PRIOR_PREFIX="PersonalAgentOS-v04/runtime/"
CANDIDATE_PREFIX="PersonalAgentOS-v13-Preview/"
PREVIEW_PORT=8783
FIXED_TIMESTAMP=(2020,1,1,0,0,0)
PRIVATE_SUFFIXES=(".gguf",".sqlite",".sqlite3",".db",".key",".pem",".p12",".jks",".keystore")
PRIVATE_NAMES={"access.token","memory.key","model.access","private","credentials.json"}
LOCK_PATH="desktop/portable-runtime-lock.txt"


def sha_bytes(data):return hashlib.sha256(data).hexdigest()
def sha_file(path):
    with Path(path).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def git(*args,capture=True):
    command=["git","-c","safe.directory="+str(ROOT),"-C",str(ROOT),*args]
    return subprocess.check_output(command) if capture else subprocess.run(command,check=True)


def safe_path(name):
    path=PurePosixPath(name)
    if not name or path.is_absolute() or "\\" in name or any(part in ("",".","..") or ":" in part or part.endswith((".", " ")) for part in name.split("/")):
        raise ValueError("Unsafe archive path")
    for part in path.parts:
        if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part):
            raise ValueError("Windows reserved archive name")
    return path.as_posix()


def private_path(name):
    parts=PurePosixPath(name).parts
    lower=name.lower()
    return any(part.lower() in PRIVATE_NAMES or part.lower().startswith(".env") or part.lower() in {"mail_inbox","models","generated_files","__pycache__"} for part in parts) or lower.endswith(PRIVATE_SUFFIXES) or ".sqlite-" in lower or ".db-" in lower


def tracked_source(name):
    if name.startswith("local_agent/"):
        return "/tests/" not in name and name.endswith((".py",".md",".txt"))
    if name.startswith(("web/app/","web/public/")):
        return True
    if name.startswith("web/"):
        return name in {"web/package.json","web/package-lock.json","web/next.config.ts","web/next-env.d.ts","web/tsconfig.json","web/postcss.config.mjs","web/scripts/prepare-pdf-worker.mjs","web/README.md"}
    if name.startswith("desktop/"):
        return name in {"desktop/launch.py","desktop/launch_local_ai.py","desktop/preview_launch.py","desktop/candidate_acceptance.py","desktop/windows_acceptance.py","desktop/windows_editor_acceptance.py","desktop/portable-runtime-lock.txt","desktop/README.md","desktop/build_windows_candidate.py","desktop/pdf_parser_wheel.py"}
    return name in {"README.md","FEATURE_STATUS.md","SPEC.md","QA_REPORT.md"}


def runtime_entries(prior):
    if sha_file(prior)!=PRIOR_SHA:raise RuntimeError("Prior runtime archive SHA-256 mismatch")
    with zipfile.ZipFile(prior) as archive:
        if archive.testzip() is not None:raise RuntimeError("Prior archive CRC invalid")
        result={};seen=set()
        for info in archive.infolist():
            if not info.filename.startswith(PRIOR_PREFIX) or info.is_dir():continue
            name=safe_path(info.filename[len(PRIOR_PREFIX):])
            key=name.casefold()
            if key in seen or stat.S_ISLNK(info.external_attr>>16):raise RuntimeError("Unsafe prior runtime archive entry")
            seen.add(key);result["runtime/"+name]=archive.read(info)
        for name in ("python.exe","_ctypes.pyd","_ssl.pyd"):
            if result.get("runtime/"+name,b"")[:2]!=b"MZ":raise RuntimeError("Native Windows runtime binary missing")
        if not any(path.endswith(".pyd") and "site-packages/" in path for path in result):raise RuntimeError("Native runtime dependencies missing")
        return result


def source_entries():
    files={}
    for raw in git("ls-files","-z").split(b"\0"):
        if not raw:continue
        name=raw.decode("utf-8")
        if not tracked_source(name):continue
        safe_path(name)
        if private_path(name):raise RuntimeError("Private path in tracked source allowlist")
        files[name]=git("show","HEAD:"+name)
    for required in ("local_agent/app.py","desktop/preview_launch.py",LOCK_PATH,"web/app/page.tsx","web/package-lock.json","desktop/candidate_acceptance.py"):
        if required not in files:raise RuntimeError("Missing tracked candidate source "+required)
    return files


def build_web(sha,source):
    # Stage only exact tracked web source in a fresh directory: ignored .env,
    # old node_modules, old out/ and untracked routes cannot enter the build.
    with tempfile.TemporaryDirectory(prefix="personal-agent-web-build-") as temporary:
        web=Path(temporary)/"web";web.mkdir()
        for name,data in source.items():
            if not name.startswith("web/"):continue
            target=Path(temporary).joinpath(*PurePosixPath(name).parts)
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(("NEXT_PUBLIC_","PERSONAL_AGENT_","ANSU_"))}
        env.update(PERSONAL_AGENT_BUILD_ID=sha,NEXT_TELEMETRY_DISABLED="1")
        if not shutil.which("npm.cmd" if os.name=="nt" else "npm"):
            raise RuntimeError("Node/npm is required only to build the candidate")
        commands=(("ci","--prefer-offline","--no-audit","--no-fund"),("run","build"),("run","typecheck"))
        for command in commands:
            if os.name=="nt":
                subprocess.run(["cmd.exe","/d","/c","npm.cmd",*command],cwd=web,env=env,check=True)
            else:
                subprocess.run(["npm",*command],cwd=web,env=env,check=True)
        out=web/"out"
        if not (out/"index.html").is_file():raise RuntimeError("Static export missing")
        entries={}
        for file in sorted(out.rglob("*")):
            if file.is_symlink():raise RuntimeError("Symlink in static export")
            if not file.is_file():continue
            name="web/out/"+file.relative_to(out).as_posix();safe_path(name)
            if private_path(name):raise RuntimeError("Unexpected private path in static export")
            entries[name]=file.read_bytes()
        return entries


def zip_info(name):
    info=zipfile.ZipInfo(CANDIDATE_PREFIX+safe_path(name),date_time=FIXED_TIMESTAMP)
    info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=(stat.S_IFREG|0o644)<<16
    return info


def validate_zip(path,expected):
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:raise RuntimeError("Candidate ZIP CRC invalid")
        names=archive.namelist()
        if len(names)!=len(expected) or len({name.casefold() for name in names})!=len(names):raise RuntimeError("ZIP entry mismatch or case collision")
        for name,data in expected.items():
            if archive.read(CANDIDATE_PREFIX+name)!=data:raise RuntimeError("Candidate entry byte mismatch: "+name)
    return sha_file(path)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior-archive",type=Path,required=True)
    parser.add_argument("--pypdf-wheel",type=Path,help="Exact reviewed pypdf wheel for ordinary text PDF import")
    parser.add_argument("--expect-source",required=True,help="Exact clean Git HEAD SHA (40 hex chars)")
    parser.add_argument("--output-dir",type=Path,default=ROOT/"desktop"/"dist")
    args=parser.parse_args()
    sha=git("rev-parse","HEAD").decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40}",args.expect_source) or args.expect_source!=sha:raise RuntimeError("Source SHA mismatch")
    if git("status","--porcelain","--untracked-files=no").strip():raise RuntimeError("Tracked source is not clean")
    runtime=runtime_entries(args.prior_archive.resolve())
    pdf_parser=None
    if args.pypdf_wheel is not None:
        from desktop.pdf_parser_wheel import runtime_entries as pdf_entries,WHEEL_SHA256
        extra=pdf_entries(args.pypdf_wheel)
        if {p.casefold() for p in runtime}&{p.casefold() for p in extra}:raise RuntimeError("PDF wheel path collision")
        runtime.update(extra)
        pdf_parser={"version":"7.4.2","wheel_sha256":WHEEL_SHA256,"members":len(extra)}
    source=source_entries()
    # Runtime dependency lock must still match the immutable prior package.
    with zipfile.ZipFile(args.prior_archive) as prior:
        if prior.read("PersonalAgentOS-v04/"+LOCK_PATH)!=source[LOCK_PATH]:raise RuntimeError("Runtime dependency lock changed; rebuild verified runtime first")
    web=build_web(sha,source)
    if git("status","--porcelain","--untracked-files=no").strip():raise RuntimeError("Build changed tracked source")
    entries={**runtime,**source,**web}
    entries["Start_Personal_Agent.cmd"]=b'@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\n"%~dp0runtime\\python.exe" -m desktop.preview_launch\r\nif errorlevel 1 pause\r\n'
    entries["Start_Local_AI.cmd"]=b'@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\n"%~dp0runtime\\python.exe" -m desktop.launch_local_ai --preview\r\nif errorlevel 1 pause\r\n'
    entries["Start_Phone_Bridge.cmd"]=entries["Start_Personal_Agent.cmd"].replace(b"desktop.preview_launch",b"desktop.preview_launch --phone-bridge")
    entries["Start_Local_AI_Phone_Bridge.cmd"]=entries["Start_Local_AI.cmd"].replace(b"--preview",b"--preview --phone-bridge")
    entries["README_FIRST.txt"]=(
      "PERSONAL AGENT OS v1.2 - ISOLATED WINDOWS PREVIEW CANDIDATE\r\n"
      "Extract the entire ZIP to a new folder. Do not copy over your current installation.\r\n"
      "Double-click Start_Personal_Agent.cmd. No Python or Node installation is needed to launch.\r\n"
      "Dashboard: http://127.0.0.1:8783/; candidate data: LocalAppData/PersonalAgentOS-preview-v13.\r\n"
      "Open only the candidate access.token path printed in the console, then paste into this local dashboard.\r\n"
      "Keep the console open; Ctrl+C stops the candidate. Existing stable port 8765 and its data are untouched.\r\n"
      "Optional Start_Local_AI.cmd explicitly asks before any download, uses the candidate model cache, and refuses occupied model/backend ports. It is not required.\r\n"
      "Optional Start_Phone_Bridge.cmd enables only private TLS loopback port 18787; authorized USB ADB reverse required on a real phone. Start_Local_AI_Phone_Bridge.cmd additionally follows explicit local model setup. No public/LAN bind.\r\n"
      "No model files, credentials or existing account data are bundled. Browser lab optional dependencies are not bundled.\r\n"
      "This is a portable Python/HTML application, not a signed MSI or Tauri executable. No public service or paid API.\r\n"
      "Synthetic native acceptance: runtime\\python.exe -m desktop.candidate_acceptance --confirm-synthetic\r\n"
    ).encode("utf-8")
    if len({name.casefold() for name in entries})!=len(entries):raise RuntimeError("Case-insensitive path collision")
    manifest={"format":1,"candidate":"v1.2-windows-x64-portable-preview","source_sha":sha,"runtime_prior_archive_sha256":PRIOR_SHA,
              "runtime_origin":"Verified v0.4 runtime plus exact separately verified optional pypdf wheel","pdf_parser":pdf_parser,"preview_port":PREVIEW_PORT,
              "preview_data_dir":"LocalAppData/PersonalAgentOS-preview-v13","model_bundled":False,
              "status":"Candidate archive; actual Windows acceptance tracked separately",
              "source_files":{name:sha_bytes(data) for name,data in sorted(source.items())},
              "static_files":{name:sha_bytes(data) for name,data in sorted(web.items())},
              "runtime_files":{name:sha_bytes(data) for name,data in sorted(runtime.items())},
              "frontend_lock_sha256":sha_bytes(source["web/package-lock.json"]),"build_id":sha,
              "entry_sha256":{name:sha_bytes(data) for name,data in sorted(entries.items())}}
    entries["PORTABLE_MANIFEST.json"]=(json.dumps(manifest,indent=2,sort_keys=True)+"\n").encode("utf-8")
    output=args.output_dir.resolve();output.mkdir(parents=True,exist_ok=True)
    name=f"Personal_Agent_OS_Windows_x64_v1.2_Preview_{sha[:12]}.zip"
    target=output/name;checksum=output/(name+".sha256")
    if target.exists() or checksum.exists():raise RuntimeError("Candidate output already exists; use a new output directory")
    fd,temp=tempfile.mkstemp(prefix=name+".",suffix=".part",dir=output);os.close(fd);temp=Path(temp)
    try:
        with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for path,data in sorted(entries.items()):archive.writestr(zip_info(path),data,compresslevel=6)
        digest=validate_zip(temp,entries)
        temp.replace(target)
        checksum.write_text(digest+"  "+name+"\n",encoding="ascii")
        print(json.dumps({"source_sha":sha,"zip":str(target),"sha256":digest,"entries":len(entries),"bytes":target.stat().st_size,"verified":True}))
    finally:temp.unlink(missing_ok=True)


if __name__=="__main__":main()
