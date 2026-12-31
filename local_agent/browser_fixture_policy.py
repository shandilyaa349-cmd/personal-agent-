"""Immutable synthetic browser fixtures and exact one-time approval policy.

No arbitrary URL, external domain, real-account form or filesystem target.
"""
from __future__ import annotations
import hashlib
import secrets
import time
from dataclasses import dataclass
from urllib.parse import parse_qs

ORIGIN="https://fixture.personal-agent.invalid"
FORBIDDEN="https://forbidden.personal-agent.invalid/"
HOME=ORIGIN+"/"
DETAIL=ORIGIN+"/clicked"
RECEIPT=ORIGIN+"/receipt"
DOWNLOAD=ORIGIN+"/download"
DOWNLOAD_NAME="synthetic-browser-report.txt"
DOWNLOAD_BYTES=b"Personal Agent synthetic browser report\nNo external content or account data.\n"
DOWNLOAD_SHA=hashlib.sha256(DOWNLOAD_BYTES).hexdigest()
FRAME="""<!doctype html><html><head><title>Owned synthetic browser</title></head>
<body><h1>Owned synthetic browser</h1>
<form method="post" action="/receipt"><label for="fixture-text">Synthetic text</label>
<input id="fixture-text" name="text" maxlength="120" required>
<button type="submit">Submit synthetic form</button></form>
<a href="/clicked">Open fixture detail</a> <a href="/redirect">Try forbidden redirect</a>
<a href="/download">Download fixture report</a>
<label for="fixture-choice">Fixture choice</label><select id="fixture-choice"><option value="alpha">Alpha</option><option value="beta">Beta</option></select>
<section aria-label="Scroll exercise"><p>Owned fixture scroll row 1</p><p>Owned fixture scroll row 2</p><p>Owned fixture scroll row 3</p><p>Owned fixture scroll row 4</p><p>Owned fixture scroll row 5</p><p>Owned fixture scroll row 6</p><p>Owned fixture scroll row 7</p><p>Owned fixture scroll row 8</p><p>Owned fixture scroll row 9</p><p>Owned fixture scroll row 10</p><p>Owned fixture scroll row 11</p><p>Owned fixture scroll row 12</p><p>Owned fixture scroll row 13</p><p>Owned fixture scroll row 14</p><p>Owned fixture scroll row 15</p><p>Owned fixture scroll row 16</p><p>Owned fixture scroll row 17</p><p>Owned fixture scroll row 18</p><p>Owned fixture scroll row 19</p><p>Owned fixture scroll row 20</p><p>Owned fixture scroll row 21</p><p>Owned fixture scroll row 22</p><p>Owned fixture scroll row 23</p><p>Owned fixture scroll row 24</p><p>Owned fixture scroll row 25</p><p>Owned fixture scroll row 26</p><p>Owned fixture scroll row 27</p><p>Owned fixture scroll row 28</p><p>Owned fixture scroll row 29</p><p>Owned fixture scroll row 30</p></section>
</body></html>"""
DETAIL_HTML="""<!doctype html><html><head><title>Fixture detail</title></head>
<body><h1>Fixture detail</h1><a href="/">Return</a></body></html>"""
CSP={"Content-Security-Policy":"default-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
     "Cache-Control":"no-store"}


def receipt_html(receipt):
    if len(receipt)!=32 or any(c not in "0123456789abcdef" for c in receipt):raise ValueError("Invalid fixture receipt")
    return ("<!doctype html><html><head><title>Fixture receipt</title></head><body>"
            "<h1>Fixture receipt</h1><output id='receipt'>"+receipt+"</output><a href='/'>Return</a></body></html>")


def exact_form_body(body,expected):
    try:return bool(body is not None and parse_qs(body,strict_parsing=True,max_num_fields=1)=={"text":[expected]})
    except ValueError:return False


@dataclass(frozen=True)
class Grant:
    token:str
    action:str
    tab_id:str
    field:str|None
    expires:float


class ApprovalGate:
    """A worker-local, single pending approval. Tab/field changes invalidate it."""
    def __init__(self):
        self.pending:Grant|None=None

    def invalidate(self):
        self.pending=None

    def preview(self,action,tab_id,field=None):
        if action not in ("form","download"):raise ValueError("Unknown fixture approval")
        if action=="form" and (not isinstance(field,str) or not field.strip() or len(field)>120):
            raise ValueError("Fill the synthetic form first")
        if action=="download":field=None
        grant=Grant(secrets.token_urlsafe(32),action,tab_id,field,time.monotonic()+90)
        self.pending=grant
        return {"approval_token":grant.token,"action":action,"tab_id":tab_id,"expires_seconds":90,
                "method":"POST" if action=="form" else "GET","url":RECEIPT if action=="form" else DOWNLOAD,
                "synthetic_value":field,"filename":DOWNLOAD_NAME if action=="download" else None,
                "size":len(DOWNLOAD_BYTES) if action=="download" else None,
                "sha256":DOWNLOAD_SHA if action=="download" else None,"executed":False}

    def consume(self,token,action,tab_id,field=None):
        grant=self.pending
        if not grant or grant.expires<=time.monotonic():
            self.pending=None;raise ValueError("Fixture approval expired or already used")
        if action=="download":field=None
        if not token or not secrets.compare_digest(grant.token,token) or (grant.action,grant.tab_id,grant.field)!=(action,tab_id,field):
            raise ValueError("Fixture approval does not match exact tab/action/value")
        self.pending=None
        return grant
