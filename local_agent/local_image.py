"""Optional owner-configured, loopback-only ComfyUI image generation.

No model download or process launch. Fixed built-in graph; no caller URL,
workflow, filename, arbitrary nodes, credential, or external API.
"""
from __future__ import annotations
import hashlib,http.client,json,os,re,secrets,struct,threading,time,uuid,zlib
from urllib.parse import urlencode
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .engine import now,safe_text
from .resource_report import system_memory
from .resource_policy import ResourceDeferred
from .artifacts import _directory,_assert_exact

_LIMIT=8*1024*1024
_DIM=512
_MIN_RAM=4*1024**3
_SIGNATURE=b"\x89PNG\r\n\x1a\n"

class ImageInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    prompt:str=Field(min_length=1,max_length=600)
    seed:int=Field(ge=0,le=2**31-1)
class ApprovedImage(ImageInput):
    approval_token:str=Field(min_length=32,max_length=80)

def _chunk(name,data):
    return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data)&0xffffffff)

def sanitize_png(data):
    """Verify exact bounded static RGB(A) raster and remove all metadata."""
    if not isinstance(data,bytes) or len(data)>_LIMIT or not data.startswith(_SIGNATURE):
        raise ValueError("Expected bounded PNG")
    offset=8; header=None; segments=[]; end=False; idat_ended=False
    while offset+12<=len(data):
        size=struct.unpack_from(">I",data,offset)[0]; name=data[offset+4:offset+8]
        if size>_LIMIT or offset+12+size>len(data):raise ValueError("Invalid PNG chunk")
        part=data[offset+8:offset+8+size]
        if zlib.crc32(name+part)&0xffffffff!=struct.unpack_from(">I",data,offset+8+size)[0]:raise ValueError("PNG CRC mismatch")
        offset+=12+size
        if header is None and name!=b"IHDR":raise ValueError("Missing PNG header")
        if name==b"IHDR":
            if header is not None or size!=13:raise ValueError("Invalid PNG header")
            w,h,depth,color,comp,filt,interlace=struct.unpack(">IIBBBBB",part)
            if (w,h)!=(_DIM,_DIM) or depth!=8 or color not in (2,6) or (comp,filt,interlace)!=(0,0,0):raise ValueError("Unexpected PNG raster format")
            header=part
        elif name==b"IDAT":
            if idat_ended:raise ValueError("Noncontiguous raster data")
            segments.append(part)
        elif name==b"IEND":
            if size or offset!=len(data):raise ValueError("Invalid PNG ending")
            end=True;break
        else:
            if segments:idat_ended=True
            if not name[0]&32 or name in (b"acTL",b"fcTL",b"fdAT"):raise ValueError("Unsupported PNG chunk")
    if not end or not header or not segments:raise ValueError("Incomplete PNG")
    stride=1+_DIM*(3 if header[9]==2 else 4);expected=_DIM*stride
    decoder=zlib.decompressobj()
    try: raster=decoder.decompress(b"".join(segments),expected+1)
    except zlib.error:raise ValueError("Invalid PNG raster") from None
    if len(raster)!=expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail or any(raster[i]>4 for i in range(0,expected,stride)):
        raise ValueError("PNG raster mismatch")
    return _SIGNATURE+_chunk(b"IHDR",header)+_chunk(b"IDAT",zlib.compress(raster,6))+_chunk(b"IEND",b"")

def graph(checkpoint,prompt,seed,prefix):
    return {
      "1":{"class_type":"CheckpointLoaderSimple","inputs":{"ckpt_name":checkpoint}},
      "2":{"class_type":"CLIPTextEncode","inputs":{"text":prompt,"clip":["1",1]}},
      "3":{"class_type":"CLIPTextEncode","inputs":{"text":"blurry, low quality","clip":["1",1]}},
      "4":{"class_type":"EmptyLatentImage","inputs":{"width":512,"height":512,"batch_size":1}},
      "5":{"class_type":"KSampler","inputs":{"model":["1",0],"positive":["2",0],"negative":["3",0],"latent_image":["4",0],"seed":seed,"steps":12,"cfg":7.0,"sampler_name":"euler","scheduler":"normal","denoise":1.0}},
      "6":{"class_type":"VAEDecode","inputs":{"samples":["5",0],"vae":["1",2]}},
      "7":{"class_type":"SaveImage","inputs":{"images":["6",0],"filename_prefix":prefix}}}

class LoopbackComfy:
    def __init__(self,port=8188):self.port=port
    def request(self,method,path,body=None,limit=1024*1024):
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        try:
            raw=json.dumps(body).encode() if body is not None else None
            conn.request(method,path,body=raw,headers={"Content-Type":"application/json","Accept":"application/json,image/png"})
            response=conn.getresponse()
            if response.status!=200:raise OSError("Local provider rejected request")
            data=response.read(limit+1)
            if len(data)>limit:raise OSError("Local provider response exceeds limit")
            return data
        finally:conn.close()
    def get_json(self,path):return json.loads(self.request("GET",path))
    def post_json(self,path,body):return json.loads(self.request("POST",path,body))
    def image(self,filename):return self.request("GET","/view?"+urlencode({"filename":filename,"subfolder":"","type":"output"}),limit=_LIMIT)

class LocalImageService:
    def __init__(self,engine,*,provider=None,policy=None,clock=time.monotonic,memory=system_memory,wait=time.sleep):
        self.engine=engine;self.policy=policy;self.provider=provider or LoopbackComfy();self.clock=clock;self.memory=memory;self.wait=wait
        self.lock=threading.RLock();self.slot=threading.BoundedSemaphore(1);self.pending={};self.generation=0
        self.router=APIRouter()
        self.router.add_api_route("/api/local-image/status",self.status,methods=["GET"])
        self.router.add_api_route("/api/local-image/preview",self.preview,methods=["POST"])
        self.router.add_api_route("/api/local-image/run",self.run,methods=["POST"])
    def config(self):
        checkpoint=os.environ.get("PERSONAL_AGENT_IMAGE_CHECKPOINT","")
        if os.environ.get("PERSONAL_AGENT_IMAGE_ENABLED")!="1" or os.environ.get("PERSONAL_AGENT_IMAGE_LICENSE_ACK")!="1":return None
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.safetensors",checkpoint):return None
        return checkpoint
    def status(self):
        checkpoint=self.config();available=self.memory().get("available_bytes")
        return {"configured":checkpoint is not None,"model_loaded_verified":False,"checkpoint":checkpoint,
                "ram_available_bytes":available,"minimum_available_bytes":_MIN_RAM,"memory_ready":type(available) is int and available>=_MIN_RAM,
                "provider":"owner_configured_local_ComfyUI","endpoint":"http://127.0.0.1:8188","paid_api":False,"auto_download":False}
    def _active(self,generation):
        if self.engine.stopped() or self.generation!=generation:raise HTTPException(409,"Image execution cancelled; no artifact published")
    def invalidate(self):
        with self.lock:self.generation+=1;self.pending.clear()
    def _spec(self,req):
        check=self.config()
        if not check:raise HTTPException(503,"Configure an explicitly licensed local safetensors checkpoint; no paid/download fallback")
        if not self.status()["memory_ready"]:raise HTTPException(503,"Insufficient available physical RAM for image inference")
        try: prompt=safe_text(req.prompt)
        except ValueError:raise HTTPException(422,"Use non-sensitive text") from None
        return (check,prompt,req.seed)
    def preview(self,req:ImageInput):
        with self.lock:
            self._active(self.generation); spec=self._spec(req);t=self.clock()
            self.pending={k:v for k,v in self.pending.items() if v[1]>t}
            if len(self.pending)>=16:raise HTTPException(429,"Too many pending image approvals")
            token=secrets.token_urlsafe(32);self.pending[token]=(spec,t+90,self.generation)
        return {"approval_token":token,"checkpoint":spec[0],"prompt":spec[1],"seed":spec[2],
                "image_count":1,"dimensions":[512,512],"steps":12,"destination":"local-only 127.0.0.1:8188",
                "note":"Runs only exact reviewed graph; no download or cloud. Local provider may finish an already-started job after STOP; no artifact is published."}
    def run(self,req:ApprovedImage):
        with self.lock:
            spec=self._spec(req);self._active(self.generation)
            entry=self.pending.get(req.approval_token)
            if not entry or entry[0]!=spec or entry[1]<=self.clock() or entry[2]!=self.generation:raise HTTPException(403,"Exact fresh image approval required")
            if not self.slot.acquire(False):raise HTTPException(409,"Image generation already active")
            reservation=None
            try:
                if self.policy is not None:reservation=self.policy.try_model()
            except ResourceDeferred:
                self.slot.release()
                raise HTTPException(503, 'Shared local model admission deferred') from None
            self.pending.pop(req.approval_token);generation=self.generation
        prompt_id=None;published=None
        artifact_id=uuid.uuid4().hex;prefix="personal_agent_"+artifact_id
        try:
            self._active(generation)
            info=self.provider.get_json("/object_info/CheckpointLoaderSimple")
            names=info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
            if not isinstance(names,list) or spec[0] not in names:raise OSError("Approved checkpoint not available")
            self._active(generation)
            reply=self.provider.post_json("/prompt",{"prompt":graph(*spec,prefix), "client_id":artifact_id})
            prompt_id=reply.get("prompt_id")
            if not isinstance(prompt_id,str) or not re.fullmatch(r"[0-9a-fA-F-]{32,36}",prompt_id):raise OSError("Provider receipt invalid")
            deadline=self.clock()+90
            while self.clock()<deadline:
                self._active(generation); history=self.provider.get_json("/history/"+prompt_id)
                if prompt_id in history:
                    result=history[prompt_id]; images=result["outputs"]["7"]["images"]
                    if result.get("status",{}).get("status_str")!="success" or not isinstance(images,list) or len(images)!=1:raise OSError("Image inference did not succeed")
                    image=images[0]; name=image.get("filename")
                    if image.get("type")!="output" or image.get("subfolder")!="" or not isinstance(name,str) or not re.fullmatch(re.escape(prefix)+r"_[0-9]{5}_\.png",name):raise OSError("Unexpected image receipt")
                    png=sanitize_png(self.provider.image(name));self._active(generation)
                    with self.lock,self.engine.tx() as c:
                        if self.generation!=generation or self.engine._stopped(c):raise HTTPException(409,"Image execution cancelled; no artifact published")
                        folder=self.engine.artifact_root;_directory(folder);target=folder/(artifact_id+".png")
                        fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,"O_BINARY",0),0o600)
                        published=target
                        with os.fdopen(fd,"wb") as f:f.write(png);f.flush();os.fsync(f.fileno())
                        _assert_exact(target,png);digest=hashlib.sha256(png).hexdigest()
                        descriptor=self.engine.enc("Local image generation: approved fixed graph")
                        c.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",(artifact_id,descriptor,descriptor,"local_image","completed",self.engine.enc("Verified local PNG artifact"),now(),None,None,digest))
                        self.engine._store_artifact(c,artifact_id,target,target.name,"image/png")
                        self.engine._event(c,"local_image","Registered verified local PNG artifact")
                    published=None
                    return {"artifact_id":artifact_id,"sha256":digest,"bytes":len(png),"provider_receipt":prompt_id,"model":spec[0],"metadata_removed":True,"image_generated_by_configured_provider":True}
                self.wait(.4)
            raise HTTPException(504,"Local model timeout; no artifact registered")
        except HTTPException:raise
        except (OSError,ValueError,KeyError,TypeError,AttributeError,IndexError,http.client.HTTPException):
            raise HTTPException(503,"Local image provider unavailable or invalid response; no artifact registered") from None
        finally:
            if published is not None:published.unlink(missing_ok=True)
            if self.policy is not None and reservation is not None:self.policy.release(reservation)
            self.slot.release()
