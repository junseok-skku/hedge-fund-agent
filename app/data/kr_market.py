"""한국 시장 데이터.

- 가격/지수: yfinance (로그인 불필요, 가장 안정적)
- 투자자별 수급 / 공매도: pykrx (data.krx.co.kr 스크래핑, KRX_ID/KRX_PW 필요)
- KRX Open API (openapi.krx.co.kr, AUTH_KEY): 지수/전종목 일별 시세 → 거래대금 상위·급등락 스크리닝
"""
from __future__ import annotations

import datetime as dt
import logging

import pandas as pd
import requests

from ..analysis.technicals import _f
from ..cache import ttl_cache
from ..config import KOSDAQ_CODES, KRX_ID, KRX_OPENAPI_KEY

log = logging.getLogger(__name__)

try:
    from pykrx import stock as krx  # type: ignore
except Exception as e:  # noqa: BLE001
    krx = None
    log.warning("pykrx unavailable: %s", e)
if not KRX_ID:  # pykrx>=1.2 는 로그인 없이 수급/공매도 조회 불가 → 불필요한 호출 생략
    log.warning("KRX_ID/KRX_PW 미설정: 투자자별 수급·공매도 데이터 비활성화")
    krx = None


def yf_symbol(code: str) -> str:
    return f"{code}.KQ" if code in KOSDAQ_CODES else f"{code}.KS"


def _ymd(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


@ttl_cache(ttl=1800)
def last_business_day() -> str:
    """가장 최근 KRX 영업일 (YYYYMMDD)."""
    if krx is not None:
        try:
            return krx.get_nearest_business_day_in_a_week()
        except Exception as e:  # noqa: BLE001
            log.info("business day lookup failed: %s", e)
    d = dt.date.today()
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return _ymd(d)


def _range(days_back: int) -> tuple[str, str]:
    end = last_business_day()
    start = _ymd(dt.datetime.strptime(end, "%Y%m%d").date() - dt.timedelta(days=days_back))
    return start, end


# ---------------------------------------------------------------------------
# 투자자별 수급
# ---------------------------------------------------------------------------
@ttl_cache()
def market_investor_flows(market: str = "KOSPI", days: int = 10) -> list[dict]:
    """시장 전체 투자자별 순매수 대금 (억원)."""
    if krx is None:
        return []
    try:
        s, e = _range(days + 10)
        df = krx.get_market_trading_value_by_date(s, e, market)
    except Exception as ex:  # noqa: BLE001
        log.warning("market flows failed: %s", ex)
        return []
    df = df.tail(days)
    rows = []
    for idx, r in df.iterrows():
        rows.append({
            "date": str(pd.Timestamp(idx).date()),
            **{k: _f(r.get(k, 0) / 1e8) for k in ["외국인합계", "기관합계", "개인", "기타법인"] if k in r},
        })
    return rows


@ttl_cache()
def kospi_daily(days: int = 130) -> dict[str, dict]:
    """KRX 공식 KOSPI 일별 시가·종가 {date: {open, close}}. (야후 ^KS11 일봉은 최근 봉이 빠지는 일이 잦음)"""
    if krx is None:
        return {}
    try:
        s, e = _range(days)
        df = krx.get_index_ohlcv_by_date(s, e, "1001", name_display=False)
        return {str(pd.Timestamp(i).date()): {"open": float(r["시가"]), "close": float(r["종가"])}
                for i, r in df.iterrows() if r["종가"] > 0}
    except Exception as ex:  # noqa: BLE001
        log.warning("KOSPI daily failed: %s", ex)
        return {}


@ttl_cache()
def ticker_investor_flows(code: str, days: int = 20) -> pd.DataFrame | None:
    """종목별 투자자 세부 순매수 대금 (원). detail=True → 금융투자/투신/사모/연기금/외국인/기타외국인 등."""
    if krx is None:
        return None
    try:
        s, e = _range(days * 2)
        df = krx.get_market_trading_value_by_date(s, e, code, detail=True)
        return df.tail(days)
    except Exception as ex:  # noqa: BLE001
        log.warning("ticker flows failed %s: %s", code, ex)
        return None


@ttl_cache()
def shorting(code: str, days: int = 30) -> pd.DataFrame | None:
    """공매도 거래량/잔고 일별. 잔고는 T+2 공시 → 최근 2영업일은 비어있을 수 있음."""
    if krx is None:
        return None
    try:
        s, e = _range(days * 2)
        df = krx.get_shorting_status_by_date(s, e, code)  # 거래량, 잔고수량, 거래대금, 잔고금액
        return df.tail(days)
    except Exception as ex:  # noqa: BLE001
        log.warning("shorting failed %s: %s", code, ex)
        return None


@ttl_cache()
def top_net_buys(market: str = "KOSPI", investor: str = "외국인", n: int = 10) -> dict:
    """당일 투자자별 순매수 상위 종목."""
    if krx is None:
        return {}
    try:
        d = last_business_day()
        df = krx.get_market_net_purchases_of_equities(d, d, market, investor)
    except Exception as ex:  # noqa: BLE001
        log.warning("net buys failed: %s", ex)
        return {}
    if df is None or df.empty or "순매수거래대금" not in df.columns:  # 장중엔 당일 집계가 비어 있음
        return {}
    df = df.sort_values("순매수거래대금", ascending=False)
    head, tail = df.head(n), df.tail(n).iloc[::-1]
    conv = lambda d: [  # noqa: E731
        {"code": c, "name": r["종목명"], "net_buy_eok": _f(r["순매수거래대금"] / 1e8)} for c, r in d.iterrows()
    ]
    return {"buy": conv(head), "sell": conv(tail)}


# ---------------------------------------------------------------------------
# KRX Open API (선택)
# ---------------------------------------------------------------------------
KRX_OPENAPI_BASE = "https://data-dbg.krx.co.kr/svc/apis"


@ttl_cache()
def krx_openapi(path: str, bas_dd: str | None = None) -> list[dict]:
    """KRX Open API 호출. 예: idx/kospi_dd_trd, sto/stk_bydd_trd, sto/ksq_bydd_trd.
    각 API 는 openapi.krx.co.kr 에서 '이용 신청'을 따로 해야 함."""
    if not KRX_OPENAPI_KEY:
        return []
    try:
        r = requests.get(
            f"{KRX_OPENAPI_BASE}/{path}",
            params={"basDd": bas_dd or last_business_day()},
            headers={"AUTH_KEY": KRX_OPENAPI_KEY},
            timeout=15,
        )
        r.raise_for_status()
        return r.json().get("OutBlock_1", [])
    except Exception as ex:  # noqa: BLE001
        log.warning("KRX OpenAPI %s failed: %s", path, ex)
        return []


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


def market_movers(market: str = "KOSPI", n: int = 10) -> dict:
    """KRX Open API 전종목 일별시세 → 거래대금 상위 / 상승률 / 하락률 상위."""
    path = "sto/stk_bydd_trd" if market == "KOSPI" else "sto/ksq_bydd_trd"
    rows = krx_openapi(path)
    if not rows:
        return {}
    df = pd.DataFrame([
        {
            "code": r.get("ISU_CD"), "name": r.get("ISU_NM"),
            "close": _num(r.get("TDD_CLSPRC")), "chg_pct": _num(r.get("FLUC_RT")),
            "value_eok": (_num(r.get("ACC_TRDVAL")) or 0) / 1e8,
            "mktcap_eok": (_num(r.get("MKTCAP")) or 0) / 1e8,
        }
        for r in rows
    ]).dropna(subset=["chg_pct"])
    liquid = df[df["mktcap_eok"] > 5000]  # 시총 5천억 이상만 등락률 랭킹
    pick = lambda d: d.head(n).to_dict("records")  # noqa: E731
    return {
        "top_value": pick(df.sort_values("value_eok", ascending=False)),
        "top_gainers": pick(liquid.sort_values("chg_pct", ascending=False)),
        "top_losers": pick(liquid.sort_values("chg_pct")),
    }


# ---------------------------------------------------------------------------
# Screener 용 일괄 데이터 (KRX 로그인 필요)
# ---------------------------------------------------------------------------
@ttl_cache(ttl=6 * 3600)
def screen_universe() -> dict:
    """KOSPI200 + KOSDAQ150 구성종목 {code: (name, market)}."""
    if krx is None:
        return {}
    out = {}
    for idx, mkt in (("1028", "KOSPI"), ("2203", "KOSDAQ")):
        try:
            for c in krx.get_index_portfolio_deposit_file(idx, alternative=True):
                out[c] = (krx.get_market_ticker_name(c), mkt)
        except Exception as ex:  # noqa: BLE001
            log.warning("universe %s failed: %s", idx, ex)
    return out


@ttl_cache(ttl=6 * 3600)
def screen_fundamentals() -> dict:
    if krx is None:
        return {}
    d = last_business_day()
    out: dict = {}
    try:
        f = krx.get_market_fundamental(d, market="ALL")
        cap = krx.get_market_cap(d, market="ALL")
    except Exception as ex:  # noqa: BLE001
        log.warning("kr fundamentals failed: %s", ex)
        return {}
    for c, r in f.iterrows():
        bps, eps = r.get("BPS") or 0, r.get("EPS") or 0
        out[c] = {"per": _f(r.get("PER")) or None, "pbr": _f(r.get("PBR")) or None, "div": _f(r.get("DIV")),
                  "roe": _f(eps / bps * 100) if bps else None}
    for c, r in cap.iterrows():
        out.setdefault(c, {})["mcap_eok"] = _f(r.get("시가총액", 0) / 1e8)
    return out


@ttl_cache(ttl=6 * 3600)
def screen_flows() -> dict:
    """외국인 20영업일 순매수(억) + 공매도 잔고 5영업일 변화(%)."""
    if krx is None:
        return {}
    end = last_business_day()
    start = _ymd(dt.datetime.strptime(end, "%Y%m%d").date() - dt.timedelta(days=30))
    out: dict = {}
    for mkt in ("KOSPI", "KOSDAQ"):
        try:
            df = krx.get_market_net_purchases_of_equities(start, end, mkt, "외국인")
            for c, r in df.iterrows():
                out.setdefault(c, {})["foreign_20d_eok"] = _f(r["순매수거래대금"] / 1e8)
        except Exception as ex:  # noqa: BLE001
            log.warning("foreign net %s failed: %s", mkt, ex)
        try:  # 공매도 잔고는 T+2 공시 → 2영업일 전 기준, 5영업일 비교
            days = krx.get_previous_business_days(fromdate=_ymd(dt.date.today() - dt.timedelta(days=20)),
                                                  todate=end)
            days = [_ymd(pd.Timestamp(x).date()) for x in days]
            if len(days) >= 8:
                b1 = krx.get_shorting_balance_by_ticker(days[-3], mkt)["공매도잔고"]
                b0 = krx.get_shorting_balance_by_ticker(days[-8], mkt)["공매도잔고"]
                chg = (b1 / b0.replace(0, pd.NA) - 1) * 100
                for c, v in chg.dropna().items():
                    out.setdefault(c, {})["short_bal_chg_pct"] = _f(v)
        except Exception as ex:  # noqa: BLE001
            log.warning("short balance %s failed: %s", mkt, ex)
    return out
