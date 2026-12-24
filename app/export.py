"""정적 스냅샷 생성기 — 대시보드 전체(4개 탭 + 종목 상세 + 차트)를 site/ 폴더의 정적 웹페이지로 만든다.

실행:  python -m app.export            → site/ 생성 (GitHub Pages 등에 그대로 업로드)
프론트엔드는 STATIC_MODE 에서 /api/... 대신 data/<key>.json 을 읽는다.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import shutil
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from . import config as C
from .main import app

log = logging.getLogger("export")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site"
KST = dt.timezone(dt.timedelta(hours=9))

US_CHARTS = ["^GSPC", "^NDX", "^IXIC", "^DJI", "^RUT", "^SOX", "^VIX"]
KR_CHARTS = ["^KS11", "^KQ11", "^KS200", "KRW=X", "EWY"]
PERIODS = ["1mo", "3mo", "6mo", "1y", "5y"]


LLM_PATHS = ("/api/brief/overnight", "/api/kr/brief", "/api/color")  # LLM 이 쓰는 노트
NOTES = ROOT / "archive" / "notes"


def _note(p: str, data: dict) -> dict:
    """LLM 노트 처리: LLM 이 쓴 노트는 저장, LLM 없이 돌 때(30분 갱신)는 18시간 이내 저장본을 재사용."""
    f = NOTES / f"{key(p)}.json"
    eng = str(data.get("engine", ""))
    if eng and not eng.startswith("rule"):
        NOTES.mkdir(parents=True, exist_ok=True)
        saved = {**data, "_saved": dt.datetime.now(KST).isoformat(timespec="minutes")}
        f.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        return data
    try:
        saved = json.loads(f.read_text(encoding="utf-8"))
        t = dt.datetime.fromisoformat(saved.pop("_saved"))
        if dt.datetime.now(KST) - t < dt.timedelta(hours=18):
            saved["engine"] = f"{saved.get('engine')} · {t:%m/%d %H:%M} 작성"
            return saved
    except Exception:  # noqa: BLE001
        pass
    return data


def key(path: str) -> str:
    """app.js 의 staticKey() 와 동일 규칙."""
    return re.sub(r"[^A-Za-z0-9]+", "_", path).strip("_")


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "data").mkdir(parents=True)
    shutil.copytree(ROOT / "static", OUT / "static")

    client = TestClient(app)
    paths = [
        "/api/brief/overnight", "/api/news/us", "/api/us/overview", "/api/us/watchlist", "/api/street",
        "/api/kr/overview", "/api/kr/watchlist", "/api/kr/brief", "/api/news/kr", "/api/color",
    ]
    paths += [f"/api/us/ticker/{s.strip().upper()}" for s in C.US_WATCHLIST if s.strip()]
    paths += [f"/api/us/chart/{s}?period={p}" for s in US_CHARTS + KR_CHARTS for p in PERIODS]
    # 아카이브 (index + 각 세션 전문) · 스크리너(저장본)
    from . import archive as A
    paths += ["/api/archive", "/api/daily"] + (["/api/screens"] if A.latest_screens() else [])
    paths += [f"/api/archive/{r['date']}/{r['session']}" for r in A.index()]
    from . import ficc as F
    paths += ["/api/ficc", "/api/ficc/series"] + [f"/api/ficc/{r['date']}/{r['session']}" for r in F._read("index.json", [])]

    ok = 0
    for p in paths:
        try:
            r = client.get(p)
            r.raise_for_status()
            data = _note(p, r.json()) if p in LLM_PATHS else r.json()
            (OUT / "data" / f"{key(p)}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            ok += 1
        except Exception as e:  # noqa: BLE001
            log.warning("export failed %s: %s", p, e)

    status = client.get("/api/status").json()
    status.update({"static": True, "generated": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")})
    (OUT / "data" / f"{key('/api/status')}.json").write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")

    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    html = html.replace("<head>", "<head>\n<script>window.STATIC_MODE = true;</script>", 1)
    v = dt.datetime.now(KST).strftime("%Y%m%d%H%M")  # 브라우저 캐시 무효화: 배포마다 새 버전으로 인식
    html = html.replace('static/app.js"', f'static/app.js?v={v}"').replace('static/ficc.js"', f'static/ficc.js?v={v}"').replace('static/style.css"', f'static/style.css?v={v}"')
    (OUT / "index.html").write_text(html, encoding="utf-8")
    (OUT / ".nojekyll").write_text("")
    print(f"[export] {ok}/{len(paths)} endpoints → {OUT}")
    return 0 if ok >= len(paths) * 0.5 else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
