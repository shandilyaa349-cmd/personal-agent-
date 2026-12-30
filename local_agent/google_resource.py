"""Exact single-resource metadata reads, after fresh remote identity verification."""
from __future__ import annotations
import hmac
import json
import re
import time
import httpx
from .google_metadata import GoogleMetadataError, OPERATIONS, GoogleMetadataReader

RESOURCE = {
    "gmail": ("https://gmail.googleapis.com/gmail/v1/users/me/messages/", {"format":"metadata","fields":"id,threadId,labelIds,internalDate"}, ("https://www.googleapis.com/auth/gmail.metadata",)),
    "calendar": ("https://www.googleapis.com/calendar/v3/calendars/primary/events/", {"fields":"id,status,start(date,dateTime),end(date,dateTime),updated"}, ("https://www.googleapis.com/auth/calendar.calendarlist.readonly","https://www.googleapis.com/auth/calendar.events.readonly")),
    "drive": ("https://www.googleapis.com/drive/v3/files/", {"fields":"id,name,mimeType,size,modifiedTime,trashed"}, ("https://www.googleapis.com/auth/drive.metadata.readonly",)),
}
def resource_target(provider, resource_id):
    if provider not in RESOURCE or not isinstance(resource_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}",resource_id) or resource_id in ("root","primary","appDataFolder"):
        raise GoogleMetadataError("Invalid exact resource ID")
    endpoint, params, scopes = RESOURCE[provider]
    return endpoint+resource_id, dict(params), list(scopes)

def clean(value, limit=256):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in value):
        raise GoogleMetadataError("Invalid metadata field")
    return value

def project_fields(provider, obj, resource_id):
    if not isinstance(obj,dict) or obj.get("id") != resource_id:
        raise GoogleMetadataError("Resource identity mismatch")
    result={"id":resource_id}
    if provider=="gmail":
        result["threadId"]=clean(obj["threadId"],200)
        labels=obj.get("labelIds",[])
        if not isinstance(labels,list) or len(labels)>50:
            raise GoogleMetadataError("Invalid labels")
        result["labelIds"]=[clean(label,200) for label in labels]
        if "internalDate" in obj:
            value=clean(obj["internalDate"],20)
            if not value.isascii() or not value.isdecimal():
                raise GoogleMetadataError("Invalid date")
            result["internalDate"]=value
    elif provider=="calendar":
        status=obj["status"]
        if status not in ("confirmed","tentative","cancelled"):
            raise GoogleMetadataError("Invalid event status")
        result["status"]=status
        for key in ("start","end"):
            if key in obj:
                item=obj[key]
                if not isinstance(item,dict) or set(item) not in ({"date"},{"dateTime"}):
                    raise GoogleMetadataError("Invalid event date")
                result[key]={k:clean(v,50) for k,v in item.items()}
        if "updated" in obj:
            result["updated"]=clean(obj["updated"],50)
    else:
        for key in ("name","mimeType","size","modifiedTime"):
            if key in obj:
                result[key]=clean(obj[key])
        if "trashed" in obj:
            if type(obj["trashed"]) is not bool:
                raise GoogleMetadataError("Invalid trashed metadata")
            result["trashed"]=obj["trashed"]
    return result

class GoogleResourceReader(GoogleMetadataReader):
    def read_resource(self, provider, grant_id, account, resource_id, *, should_abort):
        endpoint, params, _=resource_target(provider,resource_id)
        scope=OPERATIONS[provider][0]
        self.read(provider,grant_id,account,should_abort=should_abort)
        if should_abort():
            raise GoogleMetadataError("Cancelled")
        secret=self.vault._read_for_adapter(grant_id,provider,account,scope)
        if not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,4096}=*",secret) or len(secret)>4096:
            raise GoogleMetadataError("Unsupported credential")
        deadline=time.monotonic()+15
        try:
            with httpx.Client(timeout=httpx.Timeout(8,connect=4),follow_redirects=False,trust_env=False,transport=self._transport) as client:
                if should_abort():
                    raise GoogleMetadataError("Cancelled")
                with client.stream("GET",endpoint,params=params,headers={"Authorization":"Bearer "+secret,"Accept":"application/json","Accept-Encoding":"identity"}) as response:
                    if response.status_code!=200 or response.headers.get("Content-Encoding","identity").lower()!="identity" or response.headers.get("Content-Type","").split(";",1)[0].lower()!="application/json":
                        raise GoogleMetadataError("Remote read denied or invalid")
                    raw=bytearray()
                    for chunk in response.iter_bytes():
                        if should_abort() or time.monotonic()>deadline or len(raw)+len(chunk)>16384:
                            raise GoogleMetadataError("Cancelled or response limit")
                        raw.extend(chunk)
            data=project_fields(provider,json.loads(raw),resource_id)
            if secret in json.dumps(data,ensure_ascii=False):
                raise GoogleMetadataError("Credential-like response rejected")
            if should_abort() or not hmac.compare_digest(self.vault._read_for_adapter(grant_id,provider,account,scope),secret):
                raise GoogleMetadataError("Read revoked or cancelled")
            return {"provider":provider,"operation":"exact_resource_metadata","resource_id":resource_id,
                    "account_matched":True,"metadata":data,"source":endpoint,"read_only":True,
                    "status":"fetched","credential_exposed":False,"untrusted_content":True,"network_used":True}
        except (httpx.HTTPError,ValueError,UnicodeError,TypeError,KeyError):
            raise GoogleMetadataError("Provider resource metadata unavailable or invalid") from None
