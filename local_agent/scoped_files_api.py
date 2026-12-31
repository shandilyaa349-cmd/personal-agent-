"""Optional local owner API for scoped directory operations (no tools/model exposure)."""
from fastapi import Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .scoped_files import ScopedFiles
class GrantRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    root:str=Field(min_length=3,max_length=260)
    rights:list[str]=Field(min_length=1,max_length=4)
    confirm:bool=Field(strict=True)
class PreviewRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    operation:str=Field(max_length=20)
    path:str=Field(max_length=350)
    destination:str|None=Field(default=None,max_length=350)
    content_base64:str|None=Field(default=None,max_length=349528)
    query:str|None=Field(default=None,max_length=80)
class ExecuteRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    token:str=Field(max_length=100)
    confirm:bool=Field(strict=True)
def install_scoped_files(app,engine,auth):
    service=ScopedFiles(engine.stopped)
    def guarded(function,*args,**kwargs):
        try:return function(*args,**kwargs)
        except ValueError as exc:raise HTTPException(400,str(exc)) from None
        except OSError as exc:raise HTTPException(409,str(exc)) from None
        except RuntimeError as exc:raise HTTPException(409,str(exc)) from None
    @app.post("/api/scoped-files/grant",dependencies=[Depends(auth)])
    def grant(req:GrantRequest):return guarded(service.grant_directory,req.root,req.rights,req.confirm)
    @app.post("/api/scoped-files/preview",dependencies=[Depends(auth)])
    def preview(req:PreviewRequest):
        return guarded(service.preview,req.operation,req.path,destination=req.destination,content_base64=req.content_base64,query=req.query)
    @app.post("/api/scoped-files/execute",dependencies=[Depends(auth)])
    def execute(req:ExecuteRequest):return guarded(service.execute,req.token,req.confirm)
    @app.post("/api/scoped-files/revoke",dependencies=[Depends(auth)])
    def revoke():
        service.revoke();return {"revoked":True}
    return service
