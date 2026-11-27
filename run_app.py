"""
run_app.py -- start LedgerBrain Tools locally (dev).

Production runs under NSSM with the explicit uvicorn command in README.md.
Always ONE worker: the Daily Reco scheduler must run exactly once.
"""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "lb_tools.main:app",
        host=os.environ.get("LB_TOOLS_HOST", "127.0.0.1"),
        port=int(os.environ.get("LB_TOOLS_PORT", "8001")),
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
    )
