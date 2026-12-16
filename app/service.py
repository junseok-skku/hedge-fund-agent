"""모듈별 데이터 조립 (API 라우트에서 호출)."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from . import config as C
from .analysis import flow, technicals
from .analysis import market_color
from .analysis.desk_llm import call_llm, kr_note, overnight_note
from .cache import ttl_cache
from .data import kr_market as kr
from .data import news, us_market as us

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Module 2: US market
# ---------------------------------------------------------------------------
def us_overview() -> dict:
    return {
        "indices": us.quote_table(C.US_INDICES),
        "futures": us.quote_table(C.US_FUTURES),
        "macro": us.quote_table(C.MACRO),
        "korea_proxies": us.quote_table(C.KOREA_PROXIES),
        "sectors": us.quote_table(C.SECTOR_ETFS),
    }


def _us_one(sym: str, hist: dict, deep: bool) -> dict:
    df = hist.get(sym)
    tech = technicals.summarize(df) if df is not None else {}
    bench_sym = C.SECTOR_OF.get(sym, "SPY")
    beta = {}
    if df is not None and hist.get(bench_sym) is not None:
        beta = technicals.beta_residual(df["Close"], hist[bench_sym]["Close"])
        beta["bench"] = bench_sym
    fnd = us.fundamentals(sym)
    opt = us.options_positioning(sym) if deep else {}
    attr = flow.attribute_us(sym, tech, beta, fnd, opt)
    last, _, chg_pct = us.day_change(sym, df["Close"] if df is not None else None)
    return {
        "symbol": sym,
        "name": fnd.get("name", sym),
        "price": last if last is not None else tech.get("close"),
        "chg_pct": chg_pct if chg_pct is not None else tech.get("chg_pct"),
        "chg_5d_pct": tech.get("chg_5d_pct"),
        "vol_ratio": tech.get("vol_ratio"),
        "rsi14": tech.get("rsi14"),
        "short_pct_float": fnd.get("short_pct_float"),
        "short_chg_pct": fnd.get("short_chg_pct"),
        "days_to_cover": fnd.get("short_ratio_days"),
        "inst_own_pct": fnd.get("inst_own_pct"),
        "label": attr["label"],
        "confidence": attr.get("confidence"),
        "scores": attr.get("scores", {}),
        "kr_read_across": C.KR_READ_ACROSS.get(sym, []),
        "spark": [technicals._f(x) for x in df["Close"].iloc[-30:].tolist()] if df is not None else [],
        **({"technicals": tech, "beta": beta, "fundamentals": fnd, "options": opt,
            "attribution": attr, "news": us.ticker_news(sym), "street": us.street_research(sym, 120)} if deep else {"evidence": attr["evidence"]}),
    }


@ttl_cache()
def us_watchlist(symbols: tuple[str, ...] | None = None) -> list[dict]:
    syms = tuple(s.strip().upper() for s in (symbols or C.US_WATCHLIST) if s.strip())
    benches = {C.SECTOR_OF.get(s, "SPY") for s in syms}
    hist = us.history(tuple(sorted(set(syms) | benches)), "1y")
    with ThreadPoolExecutor(max_workers=8) as ex:
        rows = list(ex.map(lambda s: _us_one(s, hist, False), syms))
    return sorted(rows, key=lambda r: -abs(r.get("chg_pct") or 0))


def us_ticker(sym: str) -> dict:
    sym = sym.upper()
    hist = us.history(tuple(sorted({sym, C.SECTOR_OF.get(sym, "SPY")})), "1y")
    return _us_one(sym, hist, True)


# ---------------------------------------------------------------------------
# Module 3: Korea market
# ---------------------------------------------------------------------------
def _safe(fn, *args, default=None):
    """데이터 소스 하나가 깨져도 다이제스트 전체가 멈추지 않게."""
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001
        log.warning("%s%s failed: %s", getattr(fn, "__name__", fn), args, e)
        return default


def kr_overview() -> dict:
    return {
        "asof": kr.last_business_day(),
        "indices": _safe(us.quote_table, C.KR_INDICES_YF, default=[]),
        "fx": _safe(us.quote_table, {"KRW=X": "USD/KRW"}, default=[]),
        "market_flows": {
            "KOSPI": _safe(kr.market_investor_flows, "KOSPI", default=[]),
            "KOSDAQ": _safe(kr.market_investor_flows, "KOSDAQ", default=[]),
        },
        "foreign_top": _safe(kr.top_net_buys, "KOSPI", "외국인", default={}),
        "inst_top": _safe(kr.top_net_buys, "KOSPI", "기관합계", default={}),
        "movers": {"KOSPI": _safe(kr.market_movers, "KOSPI", default={}),
                   "KOSDAQ": _safe(kr.market_movers, "KOSDAQ", default={})},
        "krx_login": bool(C.KRX_ID),
        "krx_openapi": bool(C.KRX_OPENAPI_KEY),
    }


def _kr_one(code: str, name: str, hist: dict) -> dict:
    df = hist.get(kr.yf_symbol(code))
    tech = technicals.summarize(df) if df is not None else {}
    fl = kr.ticker_investor_flows(code)
    sh = kr.shorting(code)
    attr = flow.attribute_kr(code, tech, fl, sh, df)
    last, _, chg_pct = us.day_change(kr.yf_symbol(code), df["Close"] if df is not None else None)
    return {
        "code": code, "name": name,
        "price": last if last is not None else tech.get("close"),
        "chg_pct": chg_pct if chg_pct is not None else tech.get("chg_pct"), "chg_5d_pct": tech.get("chg_5d_pct"),
        "vol_ratio": tech.get("vol_ratio"), "rsi14": tech.get("rsi14"),
        "label": attr["label"], "confidence": attr.get("confidence"), "scores": attr.get("scores", {}),
        "flows": attr.get("flows", {}), "evidence": attr["evidence"], "tags": tech.get("tags", []),
        "spark": [technicals._f(x) for x in df["Close"].iloc[-30:].tolist()] if df is not None else [],
    }


@ttl_cache()
def kr_watchlist() -> list[dict]:
    hist = us.history(tuple(kr.yf_symbol(c) for c in C.KR_WATCHLIST), "1y")
    with ThreadPoolExecutor(max_workers=4) as ex:  # KRX 서버 부하 고려
        rows = list(ex.map(lambda kv: _kr_one(kv[0], kv[1], hist), C.KR_WATCHLIST.items()))
    return sorted(rows, key=lambda r: -abs(r.get("chg_pct") or 0))


# ---------------------------------------------------------------------------
# News + Module 1 (overnight feed)
# ---------------------------------------------------------------------------
def us_news(hours: int = 18) -> list[dict]:
    return news.collect(tuple(C.US_NEWS_FEEDS.items()), hours=hours)


def kr_news(hours: int = 24) -> list[dict]:
    return news.collect(tuple(C.KR_NEWS_FEEDS.items()), hours=hours)


def korea_implied(macro: list[dict], proxies: list[dict]) -> dict:
    """EWY(USD) 와 USD/KRW 로 원화 기준 KOSPI implied 변화율 추정.
    EWY_usd ≈ (1+KOSPI_krw)/(1+USDKRW) - 1  →  KOSPI_krw ≈ (1+EWY)(1+USDKRW) - 1"""
    ewy = next((r for r in proxies if r["symbol"] == "EWY"), {}).get("chg_pct")
    fx = next((r for r in macro if r["symbol"] == "KRW=X"), {}).get("chg_pct")
    if ewy is None or fx is None:
        return {}
    if abs(ewy) > 8 or abs(fx) > 3:  # 분배락·시세 오류 등 비정상 값 → 예상치 생략 (2026-12-16 EWY -14% 이상치)
        return {"note": f"EWY {ewy:+.1f}% / USDKRW {fx:+.2f}% 비정상 변동 → implied 생략"}
    return {
        "ewy_pct": ewy, "usdkrw_pct": fx,
        "kospi_implied_pct": ((1 + ewy / 100) * (1 + fx / 100) - 1) * 100,
        "note": "EWY 미국 종가(KST 06:00) 기준. KOSPI 전일 종가 이후 시차·환율 체결 시점 차이로 근사치.",
    }


def _slim(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
    return [{k: r.get(k) for k in keys} for r in rows]


@ttl_cache(ttl=900)
def overnight_brief() -> dict:
    ov = us_overview()
    wl = us_watchlist()
    hl = us_news()
    imp = korea_implied(ov["macro"], ov["korea_proxies"])
    payload = {
        "us_indices": _slim(ov["indices"] + ov["futures"], ("symbol", "name", "last", "chg_pct", "chg_5d_pct")),
        "macro": _slim(ov["macro"], ("symbol", "name", "last", "chg_pct")),
        "korea_proxies": _slim(ov["korea_proxies"], ("symbol", "name", "last", "chg_pct")),
        "sectors": _slim(ov["sectors"], ("symbol", "name", "chg_pct")),
        "korea_implied": imp,
        "us_watchlist": [
            {k: r.get(k) for k in ("symbol", "chg_pct", "chg_5d_pct", "vol_ratio", "short_pct_float",
                                    "short_chg_pct", "days_to_cover", "label", "confidence", "evidence", "kr_read_across")}
            for r in wl
        ],
        "headlines": [{"source": n["source"], "title": n["title"], "summary": n["summary"][:200]} for n in hl[:35]],
    }
    note = overnight_note(payload)
    return {**note, "korea_implied": imp, "headlines": hl[:30]}


@ttl_cache(ttl=900)
def kr_brief() -> dict:
    ov = kr_overview()
    wl = kr_watchlist()
    hl = kr_news()
    payload = {
        "kr_indices": _slim(ov["indices"], ("symbol", "name", "last", "chg_pct", "chg_5d_pct")),
        "usdkrw": _slim(ov["fx"], ("last", "chg_pct")),
        "market_flows": ov["market_flows"],
        "foreign_top": ov["foreign_top"],
        "inst_top": ov["inst_top"],
        "movers": ov["movers"],
        "kr_watchlist": [
            {k: r.get(k) for k in ("code", "name", "chg_pct", "chg_5d_pct", "vol_ratio", "label", "confidence", "flows", "evidence")}
            for r in wl
        ],
        "headlines": [{"source": n["source"], "title": n["title"], "summary": n["summary"][:200]} for n in hl[:35]],
    }
    note = kr_note(payload)
    return {**note, "headlines": hl[:30]}


# ---------------------------------------------------------------------------
# Street research / charts / Market Color
# ---------------------------------------------------------------------------
@ttl_cache(ttl=3600)
def street(days: int = 30) -> dict:
    syms = tuple(s.strip().upper() for s in C.US_WATCHLIST if s.strip())
    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(lambda s: us.street_research(s, days), syms))
    us_actions = sorted([x for lst in res for x in lst], key=lambda x: x["date"], reverse=True)
    us_house = news.house_mentions(news.collect(tuple(C.US_NEWS_FEEDS.items()), hours=72, limit=200))
    kr_house = news.house_mentions(news.collect(tuple(C.KR_NEWS_FEEDS.items()), hours=72, limit=200))
    return {"us_actions": us_actions, "us_news": us_house[:20], "kr_news": kr_house[:20]}


def chart(symbol: str, period: str) -> dict:
    return us.chart(symbol, period)


@ttl_cache(ttl=900)
def market_color_note() -> dict:
    ov = us_overview()
    wl = us_watchlist()
    st = street(7)
    kov = kr_overview()
    kwl = kr_watchlist()
    imp = korea_implied(ov["macro"], ov["korea_proxies"])
    draft = market_color.build(ov, wl, st["us_actions"], st["us_news"], kov, kwl, st["kr_news"], imp)
    txt, eng = call_llm(market_color.COLOR_TASK + draft + "\n\nRAW DATA:\n", {
        "korea_implied": imp,
        "us_watchlist": [{k: r.get(k) for k in ("symbol", "chg_pct", "label", "evidence")} for r in wl],
        "kr_watchlist": [{k: r.get(k) for k in ("name", "chg_pct", "label", "evidence")} for r in kwl],
    })
    return {"markdown": txt or draft, "draft": draft, "engine": eng}
