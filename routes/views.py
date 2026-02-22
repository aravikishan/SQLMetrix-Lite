"""View routes -- serves the React SPA frontend."""

import os

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["views"])


@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Serve the SPA entry point."""
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    index_path = os.path.join(base, "frontend", "index.html")
    with open(index_path, "r", encoding="utf-8") as fh:
        return HTMLResponse(content=fh.read(), status_code=200)
