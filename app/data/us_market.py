"""US 시장 데이터 (yfinance)."""
from __future__ import annotations

import logging
import threading

import pandas as pd
import yfinance as yf

from ..cache import ttl_cache
from ..analysis.technicals import _f

log = logging.getLogger(__name__)
_live_lock = threading.Lock()


def _ok(x) -> bool:
    return isinstance(x, (int, float)) and x == x and x > 0


@ttl_cache(ttl=300)
def live_quote(sym: str) -> tuple[float, float] | None:
    """(현재가, 전일 종가). 야후 일봉은 마지막 거래일 봉이 빠지거나(^KS11·SPY 등) 전일 봉이 이전 값으로
    남는(KRW=X) 경우가 있어, 일간 등락률은 시세 요약(fast_info) 기준으로 계산한다.
    - 환율(=X): 시간봉 기준 전일 종가(previousClose). 정규장 전일 종가 값이 하루 묵어 있는 경우가 있음
    - 그 외: 정규장 전일 종가(regularMarketPreviousClose) → 없으면 previousClose
    (2026-12-16: 일봉 기준으로 KOSPI -2.4%·원/달러 +2.1% 로 잘못 나가서 도입)"""
    try:
        with _live_lock:  # yfinance 캐시(sqlite) 동시 접근 오류 방지
            fi = yf.Ticker(sym).fast_info
            last = fi.get("lastPrice")
            if sym.endswith("=X"):
                prev = fi.get("previousClose")
            else:
                prev = fi.get("regularMarketPreviousClose")
                if not _ok(prev):
                    prev = fi.get("previousClose")
        if _ok(last) and _ok(prev):
            return float(last), float(prev)
    except Exception as e:  # noqa: BLE001
        log.info("live quote failed %s: %s", sym, e)
    return None


def day_change(sym: str, c: pd.Series | None) -> tuple[float | None, float | None, float | None]:
    """(last, chg, chg_pct): 시세 요약 우선, 실패하면 일봉 마지막 두 개."""
    lq = live_quote(sym)
    if lq:
        last, prev = lq
    elif c is not None and len(c) >= 2:
        last, prev = float(c.iloc[-1]), float(c.iloc[-2])
    else:
        return None, None, None
    return _f(last), _f(last - prev), _f((last / prev - 1) * 100)


@ttl_cache()
def history(symbols: tuple[str, ...], period: str = "1y") -> dict[str, pd.DataFrame]:
    """여러 심볼 일봉을 한 번에 다운로드. {symbol: OHLCV df}"""
    out: dict[str, pd.DataFrame] = {}
    try:
        raw = yf.download(
            list(symbols), period=period, interval="1d", group_by="ticker",
            auto_adjust=False, progress=False, threads=True,
        )
    except Exception as e:  # noqa: BLE001
        log.warning("yfinance download failed: %s", e)
        return out
    for s in symbols:
        try:
            df = raw[s] if isinstance(raw.columns, pd.MultiIndex) else raw
            df = df.dropna(subset=["Close"])
            if not df.empty:
                out[s] = df
        except KeyError:
            continue
    # yfinance 병렬 다운로드 중 내부 캐시 잠금('database is locked') 등으로 빠진 심볼은 한 번 더 순차 재시도
    missing = [s for s in symbols if s not in out]
    if missing and len(missing) <= 40:
        for s in missing:
            try:
                df = yf.download(s, period=period, interval="1d", auto_adjust=False, progress=False, threads=False)
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                df = df.dropna(subset=["Close"])
                if not df.empty:
                    out[s] = df
            except Exception as e:  # noqa: BLE001
                log.info("retry download failed %s: %s", s, e)
    return out


def quote_table(mapping: dict[str, str]) -> list[dict]:
    """지수/매크로 스냅샷: last, 1D/5D/1M 변화."""
    hist = history(tuple(mapping.keys()), "3mo")
    rows = []
    for sym, name in mapping.items():
        df = hist.get(sym)
        if df is None or len(df) < 2:
            rows.append({"symbol": sym, "name": name, "error": "no data"})
            continue
        c = df["Close"]
        last, chg, chg_pct = day_change(sym, c)
        rows.append({
            "symbol": sym,
            "name": name,
            "last": last,
            "chg": chg,
            "chg_pct": chg_pct,
            "chg_5d_pct": _f((c.iloc[-1] / c.iloc[-6] - 1) * 100) if len(c) > 6 else None,
            "chg_1m_pct": _f((c.iloc[-1] / c.iloc[-22] - 1) * 100) if len(c) > 22 else None,
            "asof": str(c.index[-1].date()),
            "spark": [_f(x) for x in c.iloc[-30:].tolist()],
        })
    return rows


@ttl_cache(ttl=3600)
def fundamentals(symbol: str) -> dict:
    """공매도/수급 관련 메타데이터 (yfinance .info). 공매도 잔고는 FINRA 월2회 공시 기준."""
    try:
        info = yf.Ticker(symbol).info or {}
    except Exception as e:  # noqa: BLE001
        log.warning("info failed %s: %s", symbol, e)
        return {}
    ss, ssp = info.get("sharesShort"), info.get("sharesShortPriorMonth")
    return {
        "name": info.get("shortName") or info.get("longName") or symbol,
        "sector": info.get("sector"),
        "market_cap": info.get("marketCap"),
        "float_shares": info.get("floatShares"),
        "avg_volume_10d": info.get("averageDailyVolume10Day"),
        "shares_short": ss,
        "shares_short_prior_month": ssp,
        "short_chg_pct": _f((ss / ssp - 1) * 100) if ss and ssp else None,
        "short_pct_float": _f((info.get("shortPercentOfFloat") or 0) * 100) or None,
        "short_ratio_days": info.get("shortRatio"),  # days to cover
        "short_asof_epoch": info.get("dateShortInterest"),
        "inst_own_pct": _f((info.get("heldPercentInstitutions") or 0) * 100) or None,
        "insider_own_pct": _f((info.get("heldPercentInsiders") or 0) * 100) or None,
        "target_mean": info.get("targetMeanPrice"),
        "rec": info.get("recommendationKey"),
    }


@ttl_cache(ttl=900)
def options_positioning(symbol: str) -> dict:
    """최근 만기 옵션체인으로 Put/Call 비율(거래량·미결제약정) 산출."""
    try:
        t = yf.Ticker(symbol)
        exps = t.options
        if not exps:
            return {}
        ch = t.option_chain(exps[0])
        cv, pv = ch.calls["volume"].fillna(0).sum(), ch.puts["volume"].fillna(0).sum()
        co, po = ch.calls["openInterest"].fillna(0).sum(), ch.puts["openInterest"].fillna(0).sum()
        return {
            "expiry": exps[0],
            "pc_volume": _f(pv / cv) if cv else None,
            "pc_oi": _f(po / co) if co else None,
            "call_volume": int(cv),
            "put_volume": int(pv),
            "call_vol_to_oi": _f(cv / co) if co else None,  # >1 이면 당일 신규 콜 매수 활발
        }
    except Exception as e:  # noqa: BLE001
        log.info("options failed %s: %s", symbol, e)
        return {}


@ttl_cache(ttl=900)
def ticker_news(symbol: str, limit: int = 5) -> list[dict]:
    try:
        items = yf.Ticker(symbol).news or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for it in items[:limit]:
        c = it.get("content", it)
        url = (c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else c.get("link")
        out.append({
            "title": c.get("title"),
            "source": (c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"), dict) else c.get("publisher"),
            "url": url,
            "published": c.get("pubDate") or c.get("providerPublishTime"),
        })
    return out


# ---------------------------------------------------------------------------
# Street research (외국계 메이저 하우스 투자의견/목표가 변경)
# ---------------------------------------------------------------------------
MAJOR_HOUSES = {
    "Goldman Sachs": "GS", "Morgan Stanley": "MS", "JP Morgan": "JPM", "JPMorgan": "JPM",
    "BofA Securities": "BofA", "Bank of America": "BofA", "Citigroup": "Citi", "Citi": "Citi",
    "UBS": "UBS", "Barclays": "Barclays", "Deutsche Bank": "DB", "Jefferies": "Jefferies",
    "Wells Fargo": "WFC", "Bernstein": "Bernstein", "HSBC": "HSBC", "Macquarie": "Macquarie",
    "Nomura": "Nomura", "CLSA": "CLSA", "Evercore ISI": "Evercore", "Mizuho": "Mizuho",
}


def _house(firm: str) -> str | None:
    f = (firm or "").lower()
    for k, v in MAJOR_HOUSES.items():
        if k.lower() in f:
            return v
    return None


@ttl_cache(ttl=3600)
def street_research(symbol: str, days: int = 45) -> list[dict]:
    """yfinance upgradeDowngradeHistory → 최근 N일, 메이저 하우스만."""
    try:
        df = yf.Ticker(symbol).upgrades_downgrades
    except Exception as e:  # noqa: BLE001
        log.warning("upgrades failed %s: %s", symbol, e)
        return []
    if df is None or df.empty:
        log.info("no upgrades history %s", symbol)
        return []
    idx = pd.to_datetime(df.index, errors="coerce")
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert(None)
    df = df.set_axis(idx).sort_index()
    cutoff = pd.Timestamp.now() - pd.Timedelta(days=days)
    log.debug("upgrades %s: %d rows, latest %s", symbol, len(df), df.index.max())
    df = df[df.index >= cutoff]
    out = []
    for ts, r in df.iterrows():
        h = _house(r.get("Firm"))
        if not h:
            continue
        cur, prior = r.get("currentPriceTarget"), r.get("priorPriceTarget")
        out.append({
            "symbol": symbol, "date": str(ts.date()), "house": h, "firm": r.get("Firm"),
            "action": r.get("Action"),  # up / down / main / init / reit
            "from_grade": r.get("FromGrade"), "to_grade": r.get("ToGrade"),
            "pt": _f(cur) if cur else None, "prior_pt": _f(prior) if prior else None,
            "pt_action": r.get("priceTargetAction"),
        })
    return out


@ttl_cache()
def chart(symbol: str, period: str = "6mo") -> dict:
    hist = history((symbol,), {"1mo": "3mo", "3mo": "6mo", "6mo": "1y", "1y": "2y", "5y": "5y"}.get(period, "1y"))
    df = hist.get(symbol)
    if df is None:
        return {"symbol": symbol, "points": []}
    n = {"1mo": 22, "3mo": 64, "6mo": 127, "1y": 253, "5y": 1300}.get(period, 127)
    c = df["Close"].iloc[-n:]
    if period == "5y":
        c = c.resample("W").last().dropna()
    return {"symbol": symbol, "period": period,
            "points": [{"d": str(i.date()), "c": _f(v)} for i, v in c.items()]}


@ttl_cache(ttl=6 * 3600)
def screen_fundamentals(symbol: str) -> dict:
    """스크리너용 펀더멘털 (yfinance .info) + 최근 30일 메이저 하우스 상향."""
    try:
        info = yf.Ticker(symbol).info or {}
    except Exception as e:  # noqa: BLE001
        log.info("screen info failed %s: %s", symbol, e)
        info = {}
    pct = lambda k: _f((info.get(k) or 0) * 100) if info.get(k) is not None else None  # noqa: E731
    price, tgt = info.get("currentPrice") or info.get("regularMarketPrice"), info.get("targetMeanPrice")
    return {
        "name": info.get("shortName") or symbol,
        "sector": info.get("sector"),
        "forward_pe": info.get("forwardPE"), "trailing_pe": info.get("trailingPE"),
        "ev_ebitda": info.get("enterpriseToEbitda"),
        "roe": pct("returnOnEquity"), "profit_margin": pct("profitMargins"),
        "rev_growth": pct("revenueGrowth"), "eps_growth": pct("earningsGrowth"),
        "short_pct_float": pct("shortPercentOfFloat"), "short_ratio": info.get("shortRatio"),
        "target_upside": _f((tgt / price - 1) * 100) if tgt and price else None,
    }


def street_ups(symbol: str, days: int = 60) -> dict:
    """최근 N일 메이저 하우스 상향/개시/목표가 상향 건수."""
    try:
        ups = [s for s in street_research(symbol, days) if s.get("action") in ("up", "init") or s.get("pt_action") == "Raises"]
    except Exception as e:  # noqa: BLE001
        log.warning("street_ups failed %s: %s", symbol, e)
        ups = []
    return {"major_ups": len(ups), "major_houses": ", ".join(sorted({u["house"] for u in ups}))}
