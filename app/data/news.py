"""RSS 뉴스 수집. 키 불필요."""
from __future__ import annotations

import calendar
import datetime as dt
import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import feedparser
import requests

from ..cache import ttl_cache

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (hedge-fund-agent dashboard)"}
_TAG = re.compile(r"<[^>]+>")


def _clean(s: str | None, n: int = 300) -> str:
    s = html.unescape(_TAG.sub("", s or "")).strip()
    return s[:n] + ("…" if len(s) > n else "")


def _fetch(source: str, url: str) -> list[dict]:
    try:
        r = requests.get(url, headers=UA, timeout=10)
        feed = feedparser.parse(r.content)
    except Exception as e:  # noqa: BLE001
        log.warning("feed %s failed: %s", source, e)
        return []
    out = []
    for e in feed.entries[:40]:
        t = e.get("published_parsed") or e.get("updated_parsed")
        ts = calendar.timegm(t) if t else None
        out.append({
            "source": source,
            "title": _clean(e.get("title"), 200),
            "summary": _clean(e.get("summary") or e.get("description")),
            "url": e.get("link"),
            "ts": ts,
            "published": dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat() if ts else None,
        })
    return out


@ttl_cache(ttl=600)
def collect(feeds: tuple[tuple[str, str], ...], hours: int = 18, limit: int = 60) -> list[dict]:
    """여러 피드를 병렬 수집 → 최근 N시간, 최신순, 제목 중복 제거."""
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = ex.map(lambda kv: _fetch(*kv), feeds)
    items = [i for lst in results for i in lst]
    cutoff = dt.datetime.now(dt.timezone.utc).timestamp() - hours * 3600
    seen, out = set(), []
    for it in sorted(items, key=lambda x: x["ts"] or 0, reverse=True):
        key = re.sub(r"\W+", "", (it["title"] or "").lower())[:60]
        if not key or key in seen:
            continue
        if it["ts"] and it["ts"] < cutoff:
            continue
        seen.add(key)
        out.append(it)
    return out[:limit]


# ---------------------------------------------------------------------------
# 외국계 하우스 리서치 언급 뉴스 추출
# ---------------------------------------------------------------------------
HOUSE_PATTERNS = {
    "GS": r"골드만|goldman", "MS": r"모건\s?스탠리|morgan stanley", "JPM": r"jp\s?모[건간]|제이피모[건간]|jpmorgan|j\.p\. morgan",
    "BofA": r"bofa|뱅크오브아메리카|메릴린치|bank of america", "Citi": r"씨티|citi(group)?\b", "UBS": r"\bubs\b",
    "Nomura": r"노무라|nomura", "CLSA": r"clsa", "Macquarie": r"맥쿼리|macquarie", "HSBC": r"hsbc",
    "Barclays": r"바클레이즈|barclays", "DB": r"도이치|deutsche bank", "Jefferies": r"제프리스|jefferies",
    "Bernstein": r"번스타인|bernstein",
}
RESEARCH_KW = re.compile(
    r"목표가|목표주가|투자의견|리포트|보고서|비중\s?확대|비중\s?축소|상향|하향|매수|매도|커버리지|전망|"
    r"upgrade|downgrade|price target|overweight|underweight|outperform|initiat|raises|cuts|bullish|bearish",
    re.I,
)
_HOUSE_RE = {k: re.compile(v, re.I) for k, v in HOUSE_PATTERNS.items()}


def house_mentions(items: list[dict]) -> list[dict]:
    out = []
    for it in items:
        text = f"{it.get('title', '')} {it.get('summary', '')}"
        houses = [k for k, rx in _HOUSE_RE.items() if rx.search(text)]
        if houses and RESEARCH_KW.search(text):
            out.append({**it, "houses": houses})
    return out
