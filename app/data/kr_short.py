"""한국 공매도 원자료 (거래·잔고·투자자별·과열종목). pykrx 로그인 세션을 그대로 쓴다.

공시 시차: 거래는 당일 장 마감 후, 순보유잔고는 T+2 일 18시 이후.
빈 표나 일부만 채워진 표가 올 수 있어, 전일 대비 채워진 종목 수를 확인한 날짜만 쓴다.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time

import pandas as pd

from .kr_market import _ymd, krx

log = logging.getLogger(__name__)
KST = dt.timezone(dt.timedelta(hours=9))
MARKETS = {"KOSPI": ("STK", 1, "1001"), "KOSDAQ": ("KSQ", 2, "2001")}
GAP_SEC, _last_call, _gate = 0.8, 0.0, threading.Lock()
STOCKS = ["STMFRTSCIFDRFS"]  # 주식만 (ETF·ETN·ELW 제외)

if krx is not None:
    from pykrx.website.krx.krxio import KrxWebIo
    from pykrx.website.krx.market import core as K
    from pykrx.website.krx.market.ticker import get_stock_ticker_isin

    class _Overheated(KrxWebIo):
        """공매도 과열종목 지정 내역."""
        bld = "dbms/MDC/STAT/srt/MDCSTAT30901"

        def fetch(self, strtDd: str, endDd: str, mktTpCd: int) -> pd.DataFrame:
            r = self.read(strtDd=strtDd, endDd=endDd, mktTpCd=mktTpCd, searchType="1")
            return pd.DataFrame(r.get("OutBlock_1", []))


def available() -> bool:
    return krx is not None


def _fetch(io, *args) -> pd.DataFrame:
    """조회 간격을 두고 순서대로 부른다. 짧은 시간에 200번쯤 부르면 JSON 대신 안내 페이지가 오며 막힌다."""
    global _last_call
    for wait in (20, 60, 0):
        with _gate:
            time.sleep(max(0.0, _last_call + GAP_SEC - time.time()))
            _last_call = time.time()
        try:
            return io.fetch(*args)
        except ValueError as e:
            if not wait:
                raise
            log.warning("short query blocked, retry in %ss: %s %s (%s)", wait, type(io).__name__, args, e)
            time.sleep(wait)


def _n(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", ""), errors="coerce").fillna(0.0)


def _table(df: pd.DataFrame, cols: dict[str, str], index: str = "ISU_CD") -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=list(cols.values()))
    out = pd.DataFrame({v: _n(df[k]) for k, v in cols.items()})
    out.index = df[index].astype(str)
    if "ISU_ABBRV" in df:
        out["name"] = df["ISU_ABBRV"].astype(str).str.strip().values
    return out


def _dates(df: pd.DataFrame) -> pd.DataFrame:
    df.index = [d.replace("/", "-") for d in df.index]
    return df.sort_index()


def investor(market: str, start: str, end: str) -> pd.DataFrame:
    """일별 투자자별 공매도 거래대금(원). index = 거래일. 아직 집계 안 된 날(합계 0)은 뺀다."""
    df = _fetch(K.투자자별_공매도_거래(), start, end, 2, MARKETS[market][1])
    t = _dates(_table(df, {"STR_CONST_VAL1": "inst", "STR_CONST_VAL2": "retail", "STR_CONST_VAL3": "foreign",
                           "STR_CONST_VAL5": "total"}, "TRD_DD"))
    return t[t["total"] > 0]


TRADE = {"CVSRTSELL_TRDVOL": "sq", "ACC_TRDVOL": "q", "CVSRTSELL_TRDVAL": "sv", "ACC_TRDVAL": "v",
         "UPTICKRULE_EXCPT_TRDVAL": "ex"}
BAL = {"BAL_QTY": "bq", "LIST_SHRS": "shr", "BAL_AMT": "ba", "MKTCAP": "mc"}


def trades(market: str, date: str) -> pd.DataFrame:
    """전종목 공매도 거래 (sq/q 수량, sv/v 대금, ex 업틱룰 예외 대금)."""
    return _table(_fetch(K.개별종목_공매도_거래_전종목(), date.replace("-", ""), MARKETS[market][0], STOCKS), TRADE)


def balances(market: str, date: str) -> pd.DataFrame:
    """전종목 공매도 순보유잔고 (bq 수량, shr 상장주식수, ba 금액, mc 시총)."""
    return _table(_fetch(K.전종목_공매도_잔고(), date.replace("-", ""), MARKETS[market][1]), BAL)


def closes(market: str, date: str) -> pd.Series:
    df = krx.get_market_ohlcv_by_ticker(date.replace("-", ""), market)
    s = df["종가"].astype(float) if "종가" in df else pd.Series(dtype=float)
    return s[s > 0]


def index_closes(market: str, start: str, end: str) -> dict[str, float]:
    df = krx.get_index_ohlcv_by_date(start, end, MARKETS[market][2], name_display=False)
    return {str(i)[:10]: float(v) for i, v in df["종가"].items() if v > 0}


def stock_history(code: str, start: str, end: str) -> pd.DataFrame:
    """종목 일별: 공매도 거래 + 잔고 (잔고는 최근 2거래일이 비어 NaN)."""
    isin = get_stock_ticker_isin(code)
    t = _dates(_table(_fetch(K.개별종목_공매도_거래_개별추이(), start, end, isin), TRADE, "TRD_DD"))
    b = _dates(_table(_fetch(K.개별종목_공매도_잔고(), start, end, isin), BAL, "RPT_DUTY_OCCR_DD"))
    return t[t["v"] > 0].join(b, how="left")


def overheated(start: str, end: str) -> list[dict]:
    """과열종목 지정 내역. date = 적출일, ban = 공매도 금지일."""
    out = []
    for mkt, (_, tp, _i) in MARKETS.items():
        for r in _fetch(_Overheated(), start, end, tp).to_dict("records"):
            f = lambda k: (float(str(r.get(k)).replace(",", "")) if r.get(k) not in (None, "", "-") else None)  # noqa: E731
            out.append({"code": r["ISU_CD"], "name": r["ISU_ABBRV"].strip(), "market": mkt,
                        "date": r["BAS_DD"].replace("/", "-"), "ban": r["MKTACT_APPL_DD"].replace("/", "-"),
                        "share": f("TDD_SRTSELL_WT"), "chg": f("PRC_YD"), "mult": f("TDD_SRTSELL_TRDVAL_INCDEC_RT"),
                        "type": r.get("SRTSELL_IMPSBL_DTEC_TP_NM", "")})
    return sorted(out, key=lambda r: (r["ban"], r["share"] or 0), reverse=True)


def complete(cur: pd.DataFrame, ref: pd.DataFrame, col: str) -> bool:
    """cur 가 ref(이전 날짜)만큼 채워졌는지. 일부만 집계된 표로 숫자를 내지 않기 위한 확인."""
    a, b = (cur[col] > 0).sum() if len(cur) else 0, (ref[col] > 0).sum() if len(ref) else 0
    return b > 0 and a >= 0.8 * b


def span(end: dt.date, days: int) -> tuple[str, str]:
    return _ymd(end - dt.timedelta(days=days)), _ymd(end)
