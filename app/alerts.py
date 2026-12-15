"""중요 이벤트 알림 (30분 간격 실행 가정).

1) 경제지표: High-impact 일정 30~50분 전 예고 → 발표 후 시장 반응(ES·10Y·USDKRW) 후속 알림
2) 시장 급변: ES/NQ 선물, VIX, 미 10년물, 원/달러, KOSPI/KOSDAQ (장중) — 단계별 임계치, 같은 단계 중복 발송 없음
3) 워치리스트 급등락 (±5% 부터, 3%p 단위) — 해당 시장 개장 시간에만
4) 뉴스: 매크로 키워드(Fed·CPI·관세·금통위 등) 또는 워치리스트 종목 + 기업 이벤트(실적·가이던스·M&A·유증·수주 등)
알림은 한 번 실행에 한 메시지로 묶어서 발송. 01:00–07:00 KST 는 무음 발송(심각한 경우 제외).
상태(중복 방지)는 JSON 파일 (GitHub Actions 에서는 actions/cache 로 유지).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import logging
import math
import os
import re
from pathlib import Path

from . import config as C
from .data import calendar as CAL
from .data import news as N
from .data import us_market as us

log = logging.getLogger(__name__)
KST = dt.timezone(dt.timedelta(hours=9))
STATE = Path(os.getenv("ALERT_STATE", Path(__file__).resolve().parent.parent / ".state" / "alerts.json"))

# (심볼, 이름, 측정, 최소 임계, 단계, 심각 임계, 시장시간)
MARKET_RULES = [
    ("ES=F", "S&P 선물", "pct", 1.0, 0.5, 2.0, "any"),
    ("NQ=F", "나스닥 선물", "pct", 1.3, 0.7, 2.5, "any"),
    ("^VIX", "VIX", "pct_up", 15.0, 10.0, 35.0, "any"),
    ("^TNX", "미 10년물", "bp", 8.0, 5.0, 20.0, "any"),
    ("KRW=X", "원/달러", "pct", 0.7, 0.4, 1.5, "any"),
    ("^KS11", "KOSPI", "pct", 1.5, 1.0, 3.0, "kr"),
    ("^KQ11", "KOSDAQ", "pct", 2.0, 1.0, 4.0, "kr"),
]
WL_MIN, WL_STEP = 5.0, 3.0

MACRO_PAT = re.compile(
    r"\b(Fed|FOMC|Powell|Waller|rate (cut|hike)s?|CPI|PCE|inflation|payrolls?|jobs report|unemployment rate|"
    r"tariffs?|trade war|Treasury yields?|bond (rout|selloff)|recession|shutdown|debt ceiling|BOJ|ECB|PBOC|yuan)\b"
    r"|한국은행|한은|기준금리|금통위|환율 (급등|급락)|원·달러|공매도|밸류업|서킷브레이커|사이드카|관세|외국인 .{0,6}(순매도|순매수)",
    re.I)
CORP_PAT = re.compile(
    r"\b(earnings|results|guidance|outlook|forecast|beats?|miss(es)?|revenue|profit warning|acquir\w*|merger|buyout|deal|"
    r"stake|SEC|probe|antitrust|lawsuit|halt\w*|recall|downgrade\w*|upgrade\w*|price target|layoffs?|CEO)\b"
    r"|실적|어닝|가이던스|영업이익|인수|합병|유상증자|무상증자|자사주|공시|수주|계약|리콜|소송|상한가|하한가|급등|급락|목표가",
    re.I)
# 클릭베이트/칼럼성 기사 제외 (Motley Fool 류)
JUNK_PAT = re.compile(
    r"Prediction:|Here[’']s Why|Should (Be )?Buy|to Buy (Now|Right Now|in)|Millionaire|Billionaire|Forever|No-Brainer|"
    r"Could Soar|Too Late to Buy|Best .{0,20}Stocks?|Stocks? to Watch|\bIs .{0,40}\ba Buy\b|I[’']m Watching|Here[’']s What|\?$", re.I)
US_NAMES = {
    "NVDA": "Nvidia", "AAPL": "Apple", "MSFT": "Microsoft", "AMZN": "Amazon", "GOOGL": "Alphabet|Google",
    "META": "Meta", "TSLA": "Tesla", "AVGO": "Broadcom", "AMD": "AMD", "MU": "Micron", "TSM": "TSMC|Taiwan Semi",
    "JPM": "JPMorgan", "PLTR": "Palantir", "INTC": "Intel", "ORCL": "Oracle", "NFLX": "Netflix",
}
EVENT_HINT = [
    (r"CPI|PCE|Inflation", "금리 경로 → 성장주 밸류에이션·원/달러"),
    (r"Non-Farm|Payroll|Unemployment|Jobless", "고용 → Fed 기대·달러"),
    (r"FOMC|Fed|Federal Funds|Powell", "정책금리·점도표 → 전 자산"),
    (r"GDP|Retail Sales|ISM|PMI", "경기 모멘텀 → 경기민감주·금리"),
    (r"BOK|Bank of Korea|Interest Rate", "국내 금리 → 은행·성장주·원화"),
    (r"China|CNY|Industrial Production|Trade Balance", "중국 경기 → 화학·철강·소비재"),
]


def _now() -> dt.datetime:
    return dt.datetime.now(KST)


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"sent": {}, "pre": {}, "news": []}


def save_state(st: dict) -> None:
    cutoff = (_now() - dt.timedelta(days=4)).isoformat()
    st["sent"] = {k: v for k, v in st.get("sent", {}).items() if v >= cutoff}
    st["pre"] = {k: v for k, v in st.get("pre", {}).items() if v.get("kst", "") >= cutoff}
    st["news"] = st.get("news", [])[-400:]
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def kr_session(now: dt.datetime) -> bool:
    return now.weekday() < 5 and dt.time(9, 0) <= now.time() <= dt.time(15, 40)


def us_session(now: dt.datetime) -> bool:
    t, wd = now.time(), now.weekday()
    return (t >= dt.time(22, 30) and wd < 5) or (t <= dt.time(6, 15) and 1 <= wd <= 5)


def market_open_any(now: dt.datetime) -> bool:
    """선물/FX 가 의미 있게 움직이는 시간: 월 07:00 ~ 토 07:00 KST."""
    wd, t = now.weekday(), now.time()
    if wd == 5:
        return t < dt.time(7, 0)
    if wd == 6:
        return False
    if wd == 0:
        return t >= dt.time(7, 0)
    return True


def _bucket(v: float, lo: float, step: float) -> int:
    return int(math.floor((abs(v) - lo) / step)) + 1 if abs(v) >= lo else 0


def _quotes(mapping: dict) -> dict:
    return {r["symbol"]: r for r in us.quote_table(mapping) if not r.get("error")}


# ---------------------------------------------------------------------------
def market_alerts(st: dict, now: dt.datetime) -> tuple[list[str], bool, dict]:
    lines, severe = [], False
    q = _quotes({s: n for s, n, *_ in MARKET_RULES})
    for sym, name, kind, lo, step, sev, when in MARKET_RULES:
        r = q.get(sym)
        if not r or r.get("chg_pct") is None:
            continue
        if when == "kr" and not (kr_session(now) and r.get("asof") == now.strftime("%Y-%m-%d")):
            continue
        if kind == "bp":
            v = (r.get("chg") or 0) * 100
        else:
            v = r["chg_pct"]
        if kind == "pct_up" and v <= 0:
            continue
        b = _bucket(v, lo, step)
        if not b:
            continue
        key = f"mkt:{sym}:{r.get('asof')}:{'+' if v > 0 else '-'}{b}"
        if key in st["sent"]:
            continue
        st["sent"][key] = now.isoformat()
        unit = "bp" if kind == "bp" else "%"
        lvl = f"{r['last']:,.2f}" if r.get("last") is not None else ""
        icon = "🔺" if v > 0 else "🔻"
        lines.append(f"{icon} <b>{name}</b> {v:+.1f}{unit} ({lvl})")
        severe |= abs(v) >= sev
    return lines, severe, q


def watchlist_alerts(st: dict, now: dt.datetime) -> list[str]:
    lines = []
    groups = []
    if us_session(now):
        groups.append(("US", {s.strip().upper(): s.strip().upper() for s in C.US_WATCHLIST if s.strip()}))
    if kr_session(now):
        groups.append(("KR", {(f"{c}.KQ" if c in C.KOSDAQ_CODES else f"{c}.KS"): n for c, n in C.KR_WATCHLIST.items()}))
    for mkt, mp in groups:
        q = _quotes(mp)
        for sym, r in q.items():
            v = r.get("chg_pct")
            if v is None:
                continue
            if mkt == "KR" and r.get("asof") != now.strftime("%Y-%m-%d"):
                continue
            b = _bucket(v, WL_MIN, WL_STEP)
            key = f"wl:{sym}:{r.get('asof')}:{'+' if v > 0 else '-'}{b}"
            if not b or key in st["sent"]:
                continue
            st["sent"][key] = now.isoformat()
            lines.append(f"{'🚀' if v > 0 else '💥'} <b>{html.escape(r['name'])}</b> {v:+.1f}% ({mkt} 워치리스트)")
    return lines


def _hint(title: str) -> str:
    for pat, h in EVENT_HINT:
        if re.search(pat, title or "", re.I):
            return h
    return ""


def calendar_alerts(st: dict, now: dt.datetime, q: dict) -> list[str]:
    lines = []
    lv = {s: (q.get(s) or {}).get("last") for s in ("ES=F", "^TNX", "KRW=X")}
    for e in CAL.week_events():
        if e["impact"] != "High" or e["country"] not in ("USD", "KRW", "CNY"):
            continue
        t = dt.datetime.fromisoformat(e["kst"])
        eid = f"{e['kst']}|{e['title']}"
        mins = (t - now).total_seconds() / 60
        if 0 < mins <= 50 and f"pre:{eid}" not in st["sent"]:
            st["sent"][f"pre:{eid}"] = now.isoformat()
            st["pre"][eid] = {"kst": e["kst"], "title": e["title"], **lv}
            fc = f" — 예상 {e['forecast']} / 이전 {e['previous']}" if e["forecast"] or e["previous"] else ""
            h = _hint(e["title"])
            lines.append(f"⏰ <b>{t:%H:%M} {e['flag']} {html.escape(e['title'])}</b>{html.escape(fc)}" + (f"\n   ↳ {h}" if h else ""))
        elif -180 <= mins <= -8 and eid in st["pre"] and f"post:{eid}" not in st["sent"]:
            st["sent"][f"post:{eid}"] = now.isoformat()
            p = st["pre"][eid]
            parts = []
            if p.get("ES=F") and lv["ES=F"]:
                parts.append(f"ES {(lv['ES=F'] / p['ES=F'] - 1) * 100:+.2f}%")
            if p.get("^TNX") and lv["^TNX"]:
                parts.append(f"10Y {(lv['^TNX'] - p['^TNX']) * 100:+.0f}bp")
            if p.get("KRW=X") and lv["KRW=X"]:
                parts.append(f"USDKRW {(lv['KRW=X'] / p['KRW=X'] - 1) * 100:+.2f}%")
            if parts:
                lines.append(f"📊 <b>{html.escape(e['title'])} 발표 후 반응</b> ({t:%H:%M} 대비): " + " · ".join(parts))
    return lines


def news_alerts(st: dict, now: dt.datetime, limit: int = 3) -> list[str]:
    items = N.collect(tuple(C.US_NEWS_FEEDS.items()), hours=1, limit=60) + \
        N.collect(tuple(C.KR_NEWS_FEEDS.items()), hours=1, limit=60)
    names_us = {s: re.compile(rf"\b({s}|{n})\b", re.I) for s, n in US_NAMES.items()
                if s in {x.strip().upper() for x in C.US_WATCHLIST}}
    seen = set(st.get("news", []))
    out = []
    for n in items:
        try:
            pub = dt.datetime.fromisoformat(n["published"]).astimezone(KST)
        except Exception:  # noqa: BLE001
            continue
        if now - pub > dt.timedelta(minutes=45):
            continue
        title = n.get("title") or ""
        h = hashlib.md5(re.sub(r"\W+", "", title.lower()).encode()).hexdigest()[:12]
        if h in seen:
            continue
        tag = None
        if JUNK_PAT.search(title):
            continue
        if MACRO_PAT.search(title):
            tag = "매크로"
        else:
            hit = [s for s, p in names_us.items() if p.search(title)] + [nm for nm in C.KR_WATCHLIST.values() if nm in title]
            if hit and CORP_PAT.search(title):
                tag = hit[0]
        if not tag:
            continue
        seen.add(h)
        st.setdefault("news", []).append(h)
        out.append(f"📰 [{html.escape(tag)}] <a href=\"{html.escape(n.get('url') or '')}\">{html.escape(title)}</a> <i>{html.escape(n.get('source') or '')}</i>")
        if len(out) >= limit:
            break
    return out


def run(dry: bool = False) -> tuple[str, bool] | None:
    """(알림 메시지 HTML, 무음 여부) 반환. 보낼 게 없으면 None."""
    now = _now()
    st = load_state()
    st.setdefault("sent", {})
    st.setdefault("pre", {})
    if not market_open_any(now):
        if not dry:
            save_state(st)
        return None
    sections, severe = [], False
    try:
        m, severe, q = market_alerts(st, now)
        sections += m
    except Exception as e:  # noqa: BLE001
        log.warning("market alerts failed: %s", e)
        q = {}
    for fn in (lambda: watchlist_alerts(st, now), lambda: calendar_alerts(st, now, q), lambda: news_alerts(st, now)):
        try:
            sections += fn()
        except Exception as e:  # noqa: BLE001
            log.warning("alert part failed: %s", e)
    if not dry:
        save_state(st)
    if not sections:
        return None
    head = f"🚨 <b>Desk Alert</b> | {now:%m/%d %H:%M} KST"
    silent = (dt.time(1, 0) <= now.time() < dt.time(7, 0)) and not severe
    return head + "\n" + "\n".join(sections), silent
