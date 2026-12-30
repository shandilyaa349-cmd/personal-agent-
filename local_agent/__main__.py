import argparse
import os
from pathlib import Path
import uvicorn
from .app import create_app
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default=os.getenv("PERSONAL_AGENT_DATA_DIR",str(Path.home()/".personal-agent-os")))
    p.add_argument("--port",type=int,default=8765)
    p.add_argument("--phone-bridge",action="store_true",help="Explicitly enable private USB-only loopback TLS bridge on port 18787; no ADB or network changes")
    args=p.parse_args()
    from .maintenance import runtime_guard, MaintenanceError
    try:
        with runtime_guard(Path(args.data_dir)) as root:
            app=create_app(root,enable_phone_bridge=args.phone_bridge)
            print("Local agent token stored in the data directory as access.token; enter it in the dashboard.",flush=True)
            uvicorn.run(app,host="127.0.0.1",port=args.port,log_level="warning",access_log=False,proxy_headers=False)
    except MaintenanceError as exc:
        p.exit(1, str(exc)+"\n")
if __name__=="__main__": main()
