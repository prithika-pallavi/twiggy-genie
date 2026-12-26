"""Start the backend. In PyCharm, right click this file and choose Run.

    python run.py            normal
    python run.py --reload   restarts by itself when you change the code
"""

import sys

import uvicorn

from app.config import settings
from app.genie.llm import providers

if __name__ == "__main__":
    llm = ", ".join(p.name for p in providers()) if settings.genie_mode != "rules" else ""
    print(f"\n  Twiggy API   {settings.base_url}/docs\n  MCP server   {settings.base_url}/mcp\n  LLM          {llm or 'none, rules only'}\n", flush=True)
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload="--reload" in sys.argv,
        proxy_headers=True,
        forwarded_allow_ips="*",
        timeout_graceful_shutdown=3,  # live streams never end by themselves, so do not wait for them
    )
