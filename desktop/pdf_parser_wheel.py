"""Validate one exact reviewed pure-Python pypdf wheel before portable assembly."""
from __future__ import annotations
import base64,csv,hashlib,io,re,stat
from pathlib import Path,PurePosixPath
from zipfile import ZipFile

WHEEL_NAME="pypdf-7.4.2-py3-none-any.whl"
WHEEL_SHA256="50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7"
DIST="pypdf-7.4.2.dist-info"
MAX_WHEEL=512*1024
MAX_UNPACKED=2*1024*1024

def runtime_entries(wheel):
    path=Path(wheel)
    if path.name!=WHEEL_NAME or not path.is_file() or path.is_symlink() or getattr(path.lstat(),"st_file_attributes",0)&0x400:
        raise ValueError("Expected the exact reviewed pypdf wheel")
    if path.stat().st_size>MAX_WHEEL:raise ValueError("Unexpected pypdf wheel size")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=WHEEL_SHA256:raise ValueError("Pinned pypdf wheel digest mismatch")
    with ZipFile(io.BytesIO(raw)) as archive:
        entries=archive.infolist()
        if len(entries)!=65 or sum(i.file_size for i in entries)>MAX_UNPACKED:raise ValueError("Unexpected pypdf contents")
        names={};folded=set()
        for i in entries:
            name=i.filename;parts=name.split("/")
            if (i.is_dir() or stat.S_ISLNK(i.external_attr>>16) or i.flag_bits&1 or
                not all(re.fullmatch(r"[A-Za-z0-9._-]+",p) and p not in (".","..") for p in parts) or
                parts[0] not in {"pypdf",DIST} or name.casefold() in folded):
                raise ValueError("Unsafe wheel member")
            folded.add(name.casefold());names[name]=archive.read(i)
    required={"pypdf/__init__.py",DIST+"/METADATA",DIST+"/WHEEL",DIST+"/RECORD"}
    if not required<=names.keys() or b"Name: pypdf\nVersion: 7.4.2\n" not in names[DIST+"/METADATA"] or b"Root-Is-Purelib: true\nTag: py3-none-any\n" not in names[DIST+"/WHEEL"]:
        raise ValueError("Unexpected PDF parser metadata")
    checked=set()
    for name,digest,size in csv.reader(io.StringIO(names[DIST+"/RECORD"].decode("utf-8"))):
        if name not in names or name in checked:raise ValueError("Invalid wheel RECORD entry")
        checked.add(name)
        if name==DIST+"/RECORD":
            if digest or size:raise ValueError("Unexpected RECORD self hash")
            continue
        expected="sha256="+base64.urlsafe_b64encode(hashlib.sha256(names[name]).digest()).decode("ascii").rstrip("=")
        if digest!=expected or size!=str(len(names[name])):raise ValueError("Wheel member integrity mismatch")
    if checked!=set(names):raise ValueError("Unrecorded wheel member")
    return {"runtime/site-packages/"+name:body for name,body in names.items()}

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument("wheel");args=parser.parse_args()
    files=runtime_entries(args.wheel);print(f"Verified pinned pypdf wheel: {len(files)} members, {sum(map(len,files.values()))} bytes.")
