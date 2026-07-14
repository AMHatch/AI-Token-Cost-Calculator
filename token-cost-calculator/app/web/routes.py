"""Server-rendered UI (Jinja2 + vanilla JS calling the JSON API).

Kept deliberately dependency-free on the frontend: no CDN scripts, so the app
works fully offline once installed.
"""
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from ..config import settings
from ..db import get_session
from ..pricing import store

router = APIRouter(tags=["web"])
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


@router.get("/", response_class=HTMLResponse)
def index(request: Request, session: Session = Depends(get_session)):
    prices = store.list_prices(session)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "prices": prices,
            "currency": settings.currency,
            "symbol": settings.currency_symbol,
        },
    )
