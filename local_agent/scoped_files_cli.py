import base64,json
from .scoped_files import ScopedFiles,RIGHTS,MAX_BYTES

def main():
    """Private, interactive owner UI. Never accepts an automatic arbitrary command."""
    service=ScopedFiles()
    root=input("Exact local directory (not a drive root/user profile): ").strip()
    rights=input("Rights, comma-separated (read,write,search,organize): ").split(",")
    rights=[r.strip() for r in rights]
    print("Directory:",root,"Rights:",rights,"Grant expires in 15 minutes.")
    if input("Type GRANT to authorize: ")!="GRANT":print("No access granted");return
    print(json.dumps(service.grant_directory(root,rights,True)))
    while True:
        op=input("Operation (read/write/search/organize, exit or revoke): ").strip()
        if op in {"exit","revoke"}:service.revoke();return
        if op not in RIGHTS:print("Unsupported operation");continue
        try:
            path=input("Relative path (empty for search root): ").strip()
            extras={}
            if op=="write":
                extras["content_base64"]=base64.b64encode(input("Exact UTF-8 text to write: ").encode()).decode()
            if op=="organize":extras["destination"]=input("Relative new destination (must not exist): ").strip()
            if op=="search":extras["query"]=input("Filename contains: ")
            review=service.preview(op,path,**extras)
            token=review.pop("approval_token");print(json.dumps(review,ensure_ascii=False))
            if input("Type EXECUTE to approve this exact operation: ")!="EXECUTE":print("Cancelled; no action");continue
            output=service.execute(token,True)
            if op=="read":output["content_base64"]=str(output["content_base64"])
            print(json.dumps(output,ensure_ascii=False))
        except (ValueError,RuntimeError,OSError) as error:print("Refused:",str(error))

if __name__=="__main__":main()
