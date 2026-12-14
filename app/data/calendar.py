"""경제 일정 (무료): ForexFactory 주간 캘린더 JSON + 워치리스트 실적 발표일 (yfinance).

ForexFactory 피드 필드: title, country(USD/KRW/...), date(ISO, 타임존 포함), impact(High/Medium/Low/Holiday), forecast, previous
"""
from __future__ import annotations

import datetime as dt
import logging

import requests

from ..cache import ttl_cache

log = logging.getLogger(__name__)
KST = dt.timezone(dt.timedelta(hours=9))
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
COUNTRIES = {"USD": "🇺🇸", "KRW": "🇰🇷", "CNY": "🇨🇳", "JPY": "🇯🇵", "EUR": "🇪🇺"}


@ttl_cache(ttl=3600)
def week_events() -> list[dict]:
    try:
        r = requests.get(FF_URL, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        raw = r.json()
    except Exception as e:  # noqa: BLE001
        log.warning("calendar fetch failed: %s", e)
        return []
    out = []
    for e in raw:
        if e.get("country") not in COUNTRIES:
            continue
        try:
            t = dt.datetime.fromisoformat(e["date"]).astimezone(KST)
        except Exception:  # noqa: BLE001
            continue
        out.append({
            "kst": t.isoformat(), "time": t.strftime("%m/%d %H:%M"), "country": e["country"],
            "flag": COUNTRIES[e["country"]], "title": e.get("title"), "impact": e.get("impact"),
            "forecast": e.get("forecast") or "", "previous": e.get("previous") or "",
        })
    return sorted(out, key=lambda x: x["kst"])


def upcoming(hours: int = 24, min_impact: str = "High", countries=("USD", "KRW", "CNY")) -> list[dict]:
    """지금부터 N시간 내 주요 일정 (기본: High impact)."""
    now = dt.datetime.now(KST)
    lv = {"High": 3, "Medium": 2, "Low": 1}
    out = []
    for e in week_events():
        t = dt.datetime.fromisoformat(e["kst"])
        if now - dt.timedelta(minutes=30) <= t <= now + dt.timedelta(hours=hours) \
                and lv.get(e["impact"], 0) >= lv[min_impact] and e["country"] in countries:
            out.append(e)
    return out
