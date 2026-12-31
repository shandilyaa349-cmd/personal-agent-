"""Create local document and email-draft artifacts without contacting services."""
from email.message import EmailMessage
from email.policy import SMTP
from io import BytesIO
import os
from pathlib import Path
import re
import stat
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


_WORD = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
_XML = 'http://www.w3.org/XML/1998/namespace'
ET.register_namespace('w', _WORD)
_KINDS = {
    'document': ('.docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    'email_draft': ('.eml', 'message/rfc822'),
    'pdf': ('.pdf', 'application/pdf'),
    'spreadsheet': ('.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
    'presentation': ('.pptx', 'application/vnd.openxmlformats-officedocument.presentationml.presentation'),
}


def _text(value: str, field: str, limit: int, multiline: bool = False) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f'{field} must be nonempty and at most {limit} characters')
    for ch in value:
        point = ord(ch)
        if (point < 32 or 127 <= point <= 159) and not (multiline and ch in '\r\n\t'):
            raise ValueError(f'{field} contains an unsafe control character')
        if 0xD800 <= point <= 0xDFFF or point in (0xFFFE, 0xFFFF):
            raise ValueError(f'{field} contains an invalid Unicode character')
    if not multiline and any(ch in value for ch in ('\u2028', '\u2029')):
        raise ValueError(f'{field} contains an unsafe line separator')
    return value


def _docx(title: str, body: str) -> bytes:
    document = ET.Element(f'{{{_WORD}}}document')
    content = ET.SubElement(document, f'{{{_WORD}}}body')
    for index, line in enumerate([title] + body.splitlines()):
        paragraph = ET.SubElement(content, f'{{{_WORD}}}p')
        run = ET.SubElement(paragraph, f'{{{_WORD}}}r')
        if index == 0:
            fmt = ET.SubElement(run, f'{{{_WORD}}}rPr')
            ET.SubElement(fmt, f'{{{_WORD}}}b')
            ET.SubElement(fmt, f'{{{_WORD}}}sz', {f'{{{_WORD}}}val': '36'})
        for segment_index, segment in enumerate(line.split('\t')):
            if segment_index:
                ET.SubElement(run, f'{{{_WORD}}}tab')
            text = ET.SubElement(run, f'{{{_WORD}}}t', {f'{{{_XML}}}space': 'preserve'})
            text.text = segment
    sections = ET.SubElement(content, f'{{{_WORD}}}sectPr')
    ET.SubElement(sections, f'{{{_WORD}}}pgSz', {f'{{{_WORD}}}w': '12240', f'{{{_WORD}}}h': '15840'})
    ET.SubElement(sections, f'{{{_WORD}}}pgMar', {
        f'{{{_WORD}}}{edge}': amount
        for edge, amount in [('top', '1440'), ('right', '1440'), ('bottom', '1440'), ('left', '1440'),
                             ('header', '720'), ('footer', '720'), ('gutter', '0')]
    })
    entries = {
        '[Content_Types].xml': b'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        '_rels/.rels': b'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        'word/document.xml': ET.tostring(document, encoding='UTF-8', xml_declaration=True),
    }
    out = BytesIO()
    with ZipFile(out, 'w', compression=ZIP_DEFLATED) as archive:
        for name, contents in entries.items():
            # Fixed timestamps make the same request reproducible across retries.
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, contents)
    return out.getvalue()


def _email(title: str, body: str) -> bytes:
    draft = EmailMessage(policy=SMTP)
    draft['Subject'] = title
    draft['X-Unsent'] = '1'
    # No recipient/from/date fields, attachments, SMTP configuration or sending.
    draft.set_content(body, charset='utf-8')
    return draft.as_bytes()


def _directory(path: Path) -> None:
    if path.is_symlink() or not path.is_dir() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400 or path.resolve(strict=True) != path:
        raise ValueError('artifact directory is not a real app-owned directory')


def _assert_exact(path: Path, expected: bytes, linked: Path | None = None) -> None:
    if path.is_symlink():
        raise ValueError('artifact symlink rejected')
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError('artifact is not a regular file')
    if linked is None:
        if info.st_nlink != 1:
            raise ValueError('artifact hardlink rejected')
    else:
        temporary = linked.lstat()
        if info.st_nlink != 2 or (info.st_dev,info.st_ino)!=(temporary.st_dev,temporary.st_ino):
            raise ValueError('artifact publication link mismatch')
    flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
             | getattr(os, 'O_NONBLOCK', 0))
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise ValueError('artifact cannot be read safely') from exc
    with os.fdopen(descriptor, 'rb') as existing:
        actual=os.fstat(existing.fileno())
        if not stat.S_ISREG(actual.st_mode) or actual.st_nlink!=info.st_nlink or (actual.st_dev,actual.st_ino)!=(info.st_dev,info.st_ino):
            raise ValueError('artifact identity changed')
        if existing.read(len(expected) + 1) != expected:
            raise ValueError('artifact exists with different content')


def create_artifact(root: Path, artifact_id: str, kind: str, title: str, body: str, *, max_bytes: int | None = None) -> dict:
    """Return a verified, local-only artifact; identical retries never overwrite.

    The caller owns and restricts access to root. Names derive only from IDs,
    and content is never treated as XML markup, paths, or MIME headers.
    """
    if not isinstance(artifact_id, str) or re.fullmatch('[0-9a-f]{32}', artifact_id) is None:
        raise ValueError('artifact ID must be a lowercase UUID hex string')
    if not isinstance(kind, str) or kind not in _KINDS:
        raise ValueError('unsupported artifact kind')
    title = _text(title, 'title', 200)
    body = _text(body, 'body', 100_000, multiline=True)
    root = Path(root).absolute()
    _directory(root)
    folder = root / 'artifacts'
    folder.mkdir(mode=0o700, exist_ok=True)
    _directory(folder)
    extension, mime_type = _KINDS[kind]
    name = f'{artifact_id}{extension}'
    target = folder / name
    if kind == 'document':
        payload = _docx(title, body)
    elif kind == 'email_draft':
        payload = _email(title, body)
    else:
        from .office_formats import create
        payload = create(kind, title, body)
    if max_bytes is not None and (type(max_bytes) is not int or max_bytes<0 or len(payload)>max_bytes):
        raise ValueError("Generated artifact exceeds explicit storage budget")
    if target.is_symlink():
        raise ValueError('artifact symlink rejected')
    if target.exists():
        _assert_exact(target, payload)
    else:
        descriptor, temp_name = tempfile.mkstemp(prefix='.artifact-', dir=folder)
        temp = Path(temp_name)
        try:
            with os.fdopen(descriptor, 'wb') as output:
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())
            _directory(folder)
            # Atomic publication without replacing a concurrently created file.
            try:
                os.link(temp, target)
            except FileExistsError:
                _assert_exact(target, payload)
            else:
                _assert_exact(target, payload, linked=temp)
        finally:
            temp.unlink(missing_ok=True)
        _assert_exact(target, payload)
    _directory(folder)
    return {'path': target, 'name': name, 'mime_type': mime_type, 'size': len(payload)}
