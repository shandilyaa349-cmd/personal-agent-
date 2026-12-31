"""Role-scoped local model routing. No dynamic remote destinations or paid fallback."""
from . import ollama,llama,local_embedding
from .minilm_embedding import RUNTIME_NAME,RUNTIME_BYTES,configured_profile
from pathlib import Path
import os

ROLES=("draft","planning","stream","model_analyst","model_critic")
OPTIONS=("auto","ollama","llama.cpp","disabled")

class ModelRoutes:
    def __init__(self,engine):
        self.engine=engine;self.semantic_receipt=None
    def preferences(self):
        with self.engine.tx() as c:
            rows={row[0]:row[1] for row in c.execute("SELECT key,value FROM settings WHERE key LIKE 'model_route_%'")}
            result={}
            for role in ROLES:
                value=rows.get("model_route_"+role,0)
                if type(value) is not int or not 0<=value<len(OPTIONS):raise ValueError("Invalid stored local model route")
                result[role]=OPTIONS[value]
            return result
    def save(self,role,provider):
        if role not in ROLES or provider not in OPTIONS:raise ValueError("Unsupported role or model route")
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",("model_route_"+role,OPTIONS.index(provider)))
        return self.preferences()
    def choice(self,role="draft"):
        if role not in ROLES:raise ValueError("Unsupported model role")
        selected=self.preferences()[role]
        if selected=="disabled":return None
        if selected=="auto":
            a,b=ollama.configured_model(),llama.configured_model()
            if a and b:raise ValueError("Select one configured local provider for this role")
            if a:return "ollama",a,ollama.draft
            if b:return "llama.cpp",b,llama.draft
            return None
        adapter=ollama if selected=="ollama" else llama
        model=adapter.configured_model()
        if not model:raise ValueError("Selected local provider not configured")
        return selected,model,adapter.draft
    def record_semantic(self,receipt):
        self.semantic_receipt={key:receipt[key] for key in ("provider","profile","model","digest","dimensions","source_chunks","offline_inference","worker_exit_verified","token_usage") if key in receipt}
    def report(self,model_state):
        preferences=self.preferences();result={}
        for role in ROLES:
            row={"selected":preferences[role],"provider":None,"model":None,"status":"disabled","fallback":"none"}
            try:
                choice=self.choice(role)
                if choice:
                    provider,model,_=choice
                    row.update(provider=provider,model=model,status="not_run",provider_status=model_state.get((provider,model),"not_checked"))
            except (ValueError,RuntimeError):row["status"]="invalid_configuration"
            result[role]=row
        profile=None
        try:
            embedding=local_embedding.configured_model()
            if embedding:
                result["semantic"]={"selected":"fixed_embedding","provider":"ollama_embeddings","model":embedding,"status":"configured_not_checked","fallback":"none"}
            else:
                profile=configured_profile()
                root=self.engine.root.parent/"PersonalAgentOS-semantic-model"
                present=os.name=="nt" and all((root/name).is_file() and (root/name).stat().st_size==size for name,size in ((profile.filename,profile.size),(RUNTIME_NAME,RUNTIME_BYTES)))
                result["semantic"]={"selected":"fixed_embedding","provider":profile.provider,"profile":profile.name,"model":profile.filename,"dimensions":profile.dimensions,"status":"assets_present_not_checked" if present else "unavailable","fallback":"none"}
        except (OSError,RuntimeError,ValueError):result["semantic"]={"selected":"fixed_embedding","status":"invalid_configuration","provider":None,"model":None,"fallback":"none"}
        if self.semantic_receipt:
            receipt=self.semantic_receipt
            row=result["semantic"]
            matches=(profile is not None and row["provider"]==profile.provider and row["status"]=="assets_present_not_checked" and receipt.get("provider")==profile.provider and receipt.get("digest")==profile.digest and receipt.get("dimensions")==profile.dimensions and receipt.get("worker_exit_verified") is True) or (row["provider"]=="ollama_embeddings" and receipt.get("provider") is None and receipt.get("model")==row["model"])
            if matches:row.update(status="responded",last_receipt=receipt)
        result["lexical"]={"selected":"fixed_deterministic","provider":"local_bm25","model":None,"status":"available","fallback":"none"}
        return result
