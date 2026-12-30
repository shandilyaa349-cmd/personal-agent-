import argparse
import os
from pathlib import Path
import uvicorn
from .app import create_app
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default=os.getenv("PERSONAL_AGENT_DATA_DIR",str(Path.home()/".personal-agent-os")))
    p.add_argument("--port",type=int,default=8765)
    args=p.parse_args()
    app=create_app(Path(args.data_dir))
    print("Local agent token stored in the data directory as access.token; enter it in the dashboard.",flush=True)
    uvicorn.run(app,host="127.0.0.1",port=args.port,log_level="warning",access_log=False,proxy_headers=False)
if __name__=="__main__": main()
