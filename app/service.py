"""모듈별 데이터 조립 (API 라우트에서 호출)."""
from __future__ import annotations

import datetime as dt
import logging
from concurrent.futures import ThreadPoolExecutor

from . import config as C
from .analysis import flow, open_model, technicals
from .analysis import market_color
from .analysis.desk_llm import call_llm, kr_note, overnight_note
from .cache import ttl_cache
from .data import kr_market as kr
from .data import news, us_market as us

log = logging.getLogger(__name__)
KST = dt.timezone(dt.timedelta(hours=9))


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


def _closes(df, col: str) -> dict[str, float]:
    if df is None or col not in df:
        return {}
    return {str(i)[:10]: float(v) for i, v in df[col].items() if v == v and v > 0}


def kospi_series() -> dict[str, dict]:
    """KOSPI 일별 {date: {open, close}} — KRX 공식값 우선, 없는 날만 야후로 보충."""
    df = us.history(("^KS11",), "6mo").get("^KS11")
    o, c = _closes(df, "Open"), _closes(df, "Close")
    out = {d: {"open": o.get(d), "close": c[d]} for d in c}
    out.update(_safe(kr.kospi_daily, default={}) or {})
    return dict(sorted(out.items()))


def kr_daily() -> list[dict]:
    """일별 KOSPI 시가 갭·등락률 + 투자자별 순매수(억). 대시보드 추세와 아침 예상 채점의 기준 데이터."""
    flows = {r["date"]: r for r in _safe(kr.market_investor_flows, "KOSPI", 130, default=[]) or []}
    out, prev = [], None
    for d, r in kospi_series().items():
        f = flows.get(d) or {}
        if prev:
            out.append({"date": d, "open": r["open"], "close": r["close"],
                        "gap": (r["open"] / prev - 1) * 100 if r["open"] else None,
                        "chg": (r["close"] / prev - 1) * 100,
                        "foreign": f.get("외국인합계"), "inst": f.get("기관합계"), "retail": f.get("개인")})
        prev = r["close"]
    return out


@ttl_cache(ttl=600)
def _implied_calc(target: str, use_live_close: bool) -> dict:
    hist = us.history(("EWY", "KRW=X"), "6mo")
    ks = kospi_series()
    ewy_q, fx_q, ks_q = us.live_quote("EWY"), us.live_quote("KRW=X"), us.live_quote("^KS11")
    done = [r["close"] for d, r in ks.items() if d < target]
    prev = ks_q[0] if use_live_close and ks_q else done[-1] if done else None
    if not (ewy_q and fx_q and prev):
        return {"note": "시세가 부족해 출발 예상 생략"}
    pct = open_model.estimate(_closes(hist.get("EWY"), "Adj Close"), _closes(hist.get("KRW=X"), "Open"),
                              {d: r["open"] for d, r in ks.items() if r["open"]}, target, ewy_q[0], fx_q[0], prev)
    if pct is None:
        return {"note": "시세 이상 또는 데이터 부족으로 출발 예상 생략"}
    return {"ewy_pct": (ewy_q[0] / ewy_q[1] - 1) * 100, "usdkrw_pct": (fx_q[0] / fx_q[1] - 1) * 100,
            "kospi_implied_pct": pct, "model": open_model.MODEL, "flat": open_model.direction(pct) == 0,
            "note": f"원화 환산 EWY 와 KOSPI 시가의 최근 {open_model.WINDOW}거래일 평균 비율로 구한 시가 예상. "
                    f"±{open_model.FLAT}% 이내는 보합권."}


def korea_implied() -> dict:
    """다음 한국장 시가 예상. 장중(09:00~15:30)에는 아침에 낸 값을 그대로 보여준다."""
    now = dt.datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    before_close = now.weekday() < 5 and now.time() < dt.time(15, 30)
    in_session = before_close and now.time() >= dt.time(9, 0)
    if in_session and (saved := morning_implied(today)):
        return saved
    target = today if before_close else (now + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    return _implied_calc(target, not in_session)


def morning_implied(date: str) -> dict:
    """그날 Pre-Open 에 실제로 낸 예상 (점심·마감에서 '아침 예상 대비'로 쓰는 값)."""
    from . import archive as A
    m = (A.load(date, "preopen") or {}).get("metrics") or {}
    if m.get("kospi_implied") is None:
        return {}
    return {"kospi_implied_pct": m["kospi_implied"], "model": m.get("implied_model"),
            "ewy_pct": m.get("ewy_pct"), "usdkrw_pct": m.get("usdkrw_chg"), "note": "오늘 아침 Pre-Open 에 낸 예상."}


def _slim(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
    return [{k: r.get(k) for k in keys} for r in rows]


@ttl_cache(ttl=900)
def overnight_brief() -> dict:
    ov = us_overview()
    wl = us_watchlist()
    hl = us_news()
    imp = korea_implied()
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
    imp = korea_implied()
    draft = market_color.build(ov, wl, st["us_actions"], st["us_news"], kov, kwl, st["kr_news"], imp)
    txt, eng = call_llm(market_color.COLOR_TASK + draft + "\n\nRAW DATA:\n", {
        "korea_implied": imp,
        "us_watchlist": [{k: r.get(k) for k in ("symbol", "chg_pct", "label", "evidence")} for r in wl],
        "kr_watchlist": [{k: r.get(k) for k in ("name", "chg_pct", "label", "evidence")} for r in kwl],
    })
    return {"markdown": txt or draft, "draft": draft, "engine": eng}
