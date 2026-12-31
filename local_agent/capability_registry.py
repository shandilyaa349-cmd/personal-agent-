"""Local capability and reviewed declarative workflow registry.

No installation, arbitrary generated code, credentials, connector mutations or
external actions. The existing workflow engine must still preview/approve each
instantiated skill before executing it.
"""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import os
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from .engine import safe_text, plan, commands_from_text

router = APIRouter()

_BUILTIN = (
    {"id":"workspace","name":"Workspace files","status":"available_local","scope":"App-owned registered files only","operations":["workspace list","workspace create","workspace read"],"approval":"Exact workflow or file target","external":False},
    {"id":"document","name":"Office artifacts","status":"available_local","scope":"Generated private DOCX, bounded PDF/XLSX/PPTX and unsent EML","operations":["document","pdf","xlsx","pptx","email draft"],"approval":"Exact owner review for new formats; no sending","external":False},
    {"id":"scheduler","name":"Local tasks and goals","status":"available_local","scope":"Durable tasks, local reminders and bounded recurring goals","operations":["goal","reminder","daily briefing"],"approval":"Approved exact goal; emergency STOP","external":False},
    {"id":"research","name":"Public website research","status":"available_local","scope":"Explicit public HTTPS read-only; no arbitrary browser or login","operations":["research","research sources"],"approval":"Exact public URLs","external":True},
    {"id":"imported_mail","name":"Imported local mail","status":"available_local","scope":"Owner-imported plain-text EML; not Gmail or other accounts","operations":["mail inbox","mail read"],"approval":"Exact local inbox/file; no external send","external":False},
    {"id":"desktop","name":"Windows app handoff","status":"platform_dependent","scope":"Allowlisted apps on Windows; no arbitrary keyboard or mouse","operations":["open app"],"approval":"Exact approved app target","external":False},
)
_EXTERNAL = (
    ("gmail","Gmail"),("calendar","Google Calendar"),("drive","Google Drive"),
    ("github","GitHub"),("mcp","MCP client"),("rest","Generic REST"),
    ("whatsapp","WhatsApp official API"),("tinyfish","TinyFish API"),
)

_SKILLS = (
    {"id":"meeting_brief","title":"Meeting brief","version":"1.0.0","description":"Create a Word agenda and an unsent follow-up email.","required_tools":["document"],"inputs":["title","body"],"permissions":"Local artifact generation only; explicit workflow approval; no outbound email"},
    {"id":"workspace_checklist","title":"Workspace checklist","version":"1.0.0","description":"Create a new registered Markdown checklist and read it back.","required_tools":["workspace"],"inputs":["title","body"],"permissions":"Create-only within app-owned workspace; no overwrites; explicit workflow approval"},
    {"id":"review_reminder","title":"Review reminder","version":"1.0.0","description":"Create a note and schedule a short local review reminder.","required_tools":["scheduler"],"inputs":["title","body"],"permissions":"Local note and reminder; explicit workflow approval; no third-party notification"},
)

class SkillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=700)

@router.get("/api/registry")
def registry() -> dict:
    items=deepcopy(list(_BUILTIN))
    items.append({"id":"generated_local_tools","name":"Reviewed generated local tools","status":"available_local","scope":"Bounded declarative unique lines, sort, word count and checklist; tested disabled registry, no arbitrary code/network/file access","operations":["review manifest","actual test and register","separate enable","exact input review and execution","disable"],"approval":"Explicit one-time exact review for registration, enable and each execution","external":False})
    # Report opt-in configuration, never credentials, never falsely claim provider
    # or account health without the separate actual runtime test.
    items.append({"id":"model","name":"Local AI providers","status":"configured_unverified" if os.getenv("PERSONAL_AGENT_LLAMA_MODEL") or os.getenv("PERSONAL_AGENT_OLLAMA_MODEL") else "not_configured","scope":"Authenticated loopback inference; optional configured provider","operations":["chat","plan"],"approval":"Model output is not permission; workflows separately approved","external":False})
    items.append({"id":"browser_lab","name":"Synthetic browser lab","status":"dependency_present_unverified" if importlib.util.find_spec("playwright") else "not_configured","scope":"Owned synthetic tabs, exact approved form/download, observation receipts; no arbitrary external interaction","operations":["browser lab"],"approval":"Explicit exact synthetic submission/download only","external":False})
    items.append({"id":"desktop_editor","name":"Owned Windows editor","status":"platform_dependent","scope":"One visible native app-owned edit control; no global input or arbitrary target","operations":["preview","approve exact text","manual takeover","close"],"approval":"Exact one-time text and local process/window identity; STOP closes preview","external":False})
    items.append({"id":"scoped_navigation","name":"Scoped website reader","status":"available_local","scope":"Exact public HTTPS URL; inert text only; pinned DNS/IP and TLS","operations":["preview URL","approved GET"],"approval":"Exact one-time URL approval","external":True})
    items.append({"id":"device_pairing","name":"Local device permissions","status":"loopback_protocol_only","scope":"Read-only status or one explicitly scoped session; no remote transport","operations":["offer","signed proof","revoke"],"approval":"Owner-verified public key fingerprint and exact grant","external":False})
    items.append({"id":"mcp_local","name":"Bundled local MCP","status":"available_local_reviewed","scope":"Fixed stdio server, synthetic read-only fixtures and exact owner-approved text integrity computation; no external servers","operations":["discover","review exact tool","approved tool call"],"approval":"One-time exact tool and arguments; emergency STOP","external":False})
    items.append({"id":"mcp_reviewed_connectors","name":"Reviewed local MCP connectors","status":"available_local_scoped","scope":"Owner-defined bounded records and exact read-only tool schemas; fixed source-pinned stdio server profile, no external server or executable registration","operations":["review manifest","install disabled","approved live discovery and test","separate enable","approved exact call","disable"],"approval":"Single-use owner review bound to manifest identity, state revision and exact tool arguments","external":False})
    items.append({"id":"phone_bridge","name":"Private USB phone bridge","status":"opt_in_local_tls_physical_device_unverified","scope":"P-256 device proof; exact read-only session/task/activity scope and owner-granted delta sync over pinned loopback TLS; disabled by default; actual phone acceptance separate","operations":["owner offer","signed phone read","signed exact-scope delta sync","owner revoke"],"approval":"Owner-verified public-key fingerprint and exact grants; private USB transport only","external":False})
    items.append({"id":"workspace_revisions","name":"Registered file revisions","status":"available_local","scope":"Digest-verified app-owned text; copy-on-write history and scoped search","operations":["history","search","preview","approved copy","restore as copy"],"approval":"Exact one-time revision; never overwrites original","external":False})
    items.append({"id":"projects","name":"Project-scoped memory and workflows","status":"available_local","scope":"Single-owner projects; no automatic cross-project model context","operations":["project notes","session link","reviewed template","normal workflow approval"],"approval":"Explicit project scope and existing workflow approval","external":False})
    items.append({"id":"autonomous_dag","name":"Reviewed autonomous local task execution","status":"available_local","scope":"Bounded 1Ã¢â‚¬â€œ8 typed DAG steps, exact approval, verified note/checklist/artifact receipts; local model proposes only","operations":["plan preview","queue","approve","cancel","inspect receipt"],"approval":"Exact plan hash; no unreviewed model dispatch","external":False})
    items.append({"id":"computer_fixture","name":"Observed owned native application","status":"platform_dependent","scope":"App-owned Win32 client screenshot, dedicated Scratch Note process, semantic controls and create-only registered export","operations":["observe","plan","approve click/type/scroll/navigation/export","verify","takeover","stop"],"approval":"Fresh observed nonce and exact one-time plan; no general desktop input","external":False})
    items.append({"id":"project_retrieval","name":"Project document retrieval","status":"available_local_lexical_embedding_optional","scope":"Exact owner-approved registered project TXT/CSV/MD/JSON and generated DOCX/PDF, encrypted chunk index; lexical BM25; separately configured local embeddings only","operations":["review exact source","index approved version","retrieve with exact citations"],"approval":"One-time exact owner review for index; project-only retrieval; content always untrusted","external":False})
    items.append({"id":"project_facts","name":"Project fact revisions","status":"available_local_explicit","scope":"Explicit project-only owner facts, source excerpts, visible contradictions and revision-checked corrections; no global merging or automatic truth claims","operations":["assert","inspect conflict","correct exact revision","remove fact history"],"approval":"Explicit owner confirmation; correction requires current revision and reason","external":False})
    items.append({"id":"project_research_report","name":"Project company source evidence reports","status":"approved_local_report_public_network_conditional","scope":"Owner-reviewed exact public HTTPS seed and same-host unfetched candidates; separately approved report reads, raw-body/literal source evidence, local validated XLSX/PDF/DOCX with project isolation; no verified buyer demand or email delivery claims","operations":["review seed and discover links","separately approve exact report sources","approved source fetch and report","verified readback preview"],"approval":"One-use owner review of exact project/source/output scope; STOP","external":True})
    for identifier,name in _EXTERNAL:
        if identifier=="github":
            items.append({"id":"github","name":name,"status":"adapter_present_account_unverified","scope":"One exact repository public metadata/issues/PR summaries without credentials, or authorized private metadata only via Windows OS vault; no account implied","operations":["preview exact read","approved metadata GET","approved public issue/PR summary GET"],"approval":"Fresh exact one-time read approval; authenticated use additionally requires interactive local vault provisioning","external":True})
        elif identifier=="rest":
            items.append({"id":"rest","name":name,"status":"adapter_present_account_unverified","scope":"Exact owner-provisioned pinned loopback HTTPS structured JSON GET, API key or Bearer in DPAPI; no external URLs or writes","operations":["review exact local REST read","approved local JSON GET"],"approval":"Fresh one-time exact URL, certificate, credential grant and response schema","external":False})
        elif identifier in {"gmail","calendar","drive"}:
            items.append({"id":identifier,"name":name,"status":"adapter_present_account_unverified","scope":"Fixed exact account/resource metadata only; owner-provisioned OS vault, no live credential health implied","operations":["review exact owner account read","review exact resource metadata"],"approval":"Fresh exact one-time read approval; local credential grant required","external":True})
        else:
            items.append({"id":identifier,"name":name,"status":"not_implemented","scope":"No account connected or action enabled","operations":[],"approval":"Future integration requires separate configuration and authorized action","external":True})
    return {"connectors":items,"note":"Registry distinguishes available local capabilities, platform dependencies and unimplemented external integrations. It does not imply live account access."}

@router.get("/api/skills")
def skills() -> dict:
    return {"skills":deepcopy(list(_SKILLS)),"note":"Reviewed built-in declarative templates; no arbitrary code, automatic tool invocation or remote skill installation."}

def skill_preview(skill_id: str, request: SkillInput) -> dict:
    template=next((s for s in _SKILLS if s["id"]==skill_id),None)
    if not template:
        raise HTTPException(404,"Unknown built-in skill")
    try:
        title=safe_text(request.title)
        body=safe_text(request.body)
        if any(c in title for c in "\n\r\t"): raise ValueError("Title must be one line")
        if skill_id=="meeting_brief":
            steps=["document: "+title+"\n"+body,"email draft: "+title+"\n"+body]
        elif skill_id=="workspace_checklist":
            # Deterministic slug, app-owned relative path; never trust a user file path.
            import re
            slug=re.sub(r"[^a-z0-9]+","-",title.casefold()).strip("-")[:40]
            if not slug:raise ValueError("Checklist title needs a letter or digit")
            path="skills/"+slug+".md"
            steps=["workspace create: "+path+"\n"+body,"workspace read: "+path]
        else:
            steps=["note: "+title+"\n"+body,"remind me in 1 minute: Review "+title]
        for step in steps:
            parsed=commands_from_text(step)
            if len(parsed)!=1:raise ValueError("Template fields must not introduce extra actions")
            plan(parsed[0])
    except ValueError as exc:
        raise HTTPException(400,"Invalid or unsafe skill input") from exc
    return {"skill_id":skill_id,"version":template["version"],"title":title,"steps":[{"text":text,"kind":plan(text)[0]} for text in steps],"approval_required":True,"executed":False,"notice":"Review exact steps and submit through the existing workflow approval UI."}

@router.post("/api/skills/{skill_id}/preview")
def preview(skill_id:str, request:SkillInput):
    return skill_preview(skill_id,request)
