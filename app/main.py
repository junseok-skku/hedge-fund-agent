"""FastAPI 엔트리포인트.  실행:  uvicorn app.main:app --reload"""
import logging
from pathlib import Path

import base64
import secrets

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import config as C
from . import service as S
from .cache import clear_all

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Hedge Fund Agent — Agency S&T Desk")


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """DASH_PASSWORD 가 설정돼 있고 외부(다른 기기)에서 접속하면 로그인 요구. PC 본인(localhost)은 통과."""
    if C.DASH_PASSWORD and request.client and request.client.host not in ("127.0.0.1", "::1"):
        auth = request.headers.get("authorization", "")
        ok = False
        if auth.startswith("Basic "):
            try:
                _, pw = base64.b64decode(auth[6:]).decode().split(":", 1)
                ok = secrets.compare_digest(pw, C.DASH_PASSWORD)
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="HF Agent"'})
    return await call_next(request)


STATIC = Path(__file__).resolve().parent.parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    return {
        "llm": C.llm_provider() != "none", "llm_provider": C.llm_provider(),
        "llm_model": C.LLM_MODEL if C.llm_provider() == "claude" else C.OLLAMA_MODEL,
        "krx_login": bool(C.KRX_ID), "krx_openapi": bool(C.KRX_OPENAPI_KEY),
    }


# Module 1 — Overnight feed
@app.get("/api/brief/overnight")
def brief_overnight():
    return S.overnight_brief()


@app.get("/api/news/us")
def news_us(hours: int = 18):
    return S.us_news(hours)


# Module 2 — US market
@app.get("/api/us/overview")
def us_overview():
    return S.us_overview()


@app.get("/api/us/watchlist")
def us_watchlist(symbols: str | None = Query(None, description="콤마 구분 티커")):
    return S.us_watchlist(tuple(symbols.split(",")) if symbols else None)


@app.get("/api/us/ticker/{symbol}")
def us_ticker(symbol: str):
    return S.us_ticker(symbol)


# Module 3 — Korea market
@app.get("/api/kr/overview")
def kr_overview():
    return S.kr_overview()


@app.get("/api/kr/watchlist")
def kr_watchlist():
    return S.kr_watchlist()


@app.get("/api/kr/brief")
def kr_brief():
    return S.kr_brief()


@app.get("/api/news/kr")
def news_kr(hours: int = 24):
    return S.kr_news(hours)


@app.get("/api/us/chart/{symbol}")
def us_chart(symbol: str, period: str = "6mo"):
    return S.chart(symbol, period)


@app.get("/api/street")
def street(days: int = 30):
    return S.street(days)


# Module 4 — Market Color
@app.get("/api/color")
def color():
    return S.market_color_note()


@app.post("/api/refresh")
def refresh():
    clear_all()
    return {"ok": True}
