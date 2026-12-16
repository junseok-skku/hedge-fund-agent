"""종목 스크리닝 — 헤지펀드 스타일별 (펀더멘털 + 차트 + 수급).

데이터 소스 (모두 무료)
- US: 가격(yfinance 일괄), 펀더멘털(yfinance .info: PER/EV-EBITDA/ROE/마진/성장률/공매도/목표가)
- KR: 가격(yfinance 일괄), 펀더멘털(KRX: PER/PBR/EPS/BPS/배당), 외국인 순매수·공매도 잔고(KRX, pykrx)
  ※ 재무제표 상세(매출·영업이익 성장)는 DART OpenAPI(무료 키)로 확장 가능

스타일
1. Quality-Value (펀더멘털 L/S 롱북): 높은 ROE + 낮은 밸류에이션
2. Momentum (퀀트/CTA): 12-1개월 수익률 상위 + 200일선 위 + 52주 고점 근접
3. Trend Template (Minervini SEPA 식 브레이크아웃): 이평 정배열 + 고점 25% 이내 + 저점 대비 30%+
4. Pullback in Uptrend (평균회귀): 200일선 위 장기추세 + RSI 과매도/단기 급락
5. Short Squeeze Setup (US): 높은 SI%float·DTC + 추세 전환
6. Street Revision (US): 메이저 하우스 상향 + 목표가 괴리
7. Foreign Accumulation (KR): 외국인 20일 순매수/시총 상위 + 공매도 잔고 감소
"""
from __future__ import annotations

import datetime as dt
import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from ..cache import ttl_cache
from ..data import kr_market as kr
from ..data import us_market as us
from .technicals import _f, rsi

log = logging.getLogger(__name__)

US_UNIVERSE = (
    "AAPL MSFT NVDA AMZN GOOGL META AVGO TSLA BRK-B JPM LLY V UNH XOM MA COST HD PG JNJ ABBV NFLX CRM BAC ORCL "
    "CVX MRK KO AMD PEP ADBE WMT TMO LIN ACN MCD CSCO ABT DIS WFC INTU QCOM GE IBM TXN CAT AMGN VZ PM NOW ISRG "
    "AMAT GS MS UBER SPGI BKNG PFE RTX HON LOW UNP NEE T PLTR BLK SYK ELV LRCX MU PANW KLAC ADI SBUX DE ANET "
    "MDT GILD BX ADP VRTX SCHW CB MMC PLD REGN C CI SNPS CDNS CRWD MRVL SHOP COIN SMCI ARM TSM ASML DELL NKE "
    "LULU MSTR HOOD APP RBLX SNOW DDOG NET"
).split()


def _price_feats(df: pd.DataFrame) -> dict:
    if df is None or len(df) < 210:
        return {}
    c = df["Close"]
    ma50, ma150, ma200 = c.rolling(50).mean(), c.rolling(150).mean(), c.rolling(200).mean()
    hi52, lo52 = df["High"].iloc[-252:].max(), df["Low"].iloc[-252:].min()
    r = rsi(c)
    last = c.iloc[-1]
    ret_12_1 = c.iloc[-22] / c.iloc[-252] - 1 if len(c) >= 252 else c.iloc[-22] / c.iloc[0] - 1
    d3 = c.iloc[-1] / c.iloc[-4] - 1
    atr = (df["High"] - df["Low"]).rolling(14).mean().iloc[-1] / last
    vol20 = df["Volume"].iloc[-21:-1].mean()
    return {
        "price": _f(last), "chg_1d": _f((last / c.iloc[-2] - 1) * 100),
        "ret_1m": _f((last / c.iloc[-22] - 1) * 100), "ret_12_1": _f(ret_12_1 * 100),
        "ma50": ma50.iloc[-1], "ma150": ma150.iloc[-1], "ma200": ma200.iloc[-1],
        "ma200_rising": bool(ma200.iloc[-1] > ma200.iloc[-22]),
        "off_high": _f((last / hi52 - 1) * 100), "above_low": _f((last / lo52 - 1) * 100),
        "rsi": _f(r.iloc[-1]), "d3": _f(d3 * 100), "atr_pct": _f(atr * 100),
        "vol_ratio": _f(df["Volume"].iloc[-1] / vol20) if vol20 else None,
        "above_200": bool(last > ma200.iloc[-1]), "above_20": bool(last > c.rolling(20).mean().iloc[-1]),
    }


def _rank_pct(s: pd.Series, ascending=True) -> pd.Series:
    return s.rank(pct=True, ascending=ascending)


def _pick(df: pd.DataFrame, mask, sort_col, n=8, ascending=False) -> pd.DataFrame:
    return df[mask].sort_values(sort_col, ascending=ascending).head(n)


def _rows(df: pd.DataFrame, why) -> list[dict]:
    out = []
    for _, r in df.iterrows():
        out.append({"symbol": r["symbol"], "name": r.get("name", r["symbol"]), "price": _f(r.get("price")),
                    "chg_1d": _f(r.get("chg_1d")), "why": why(r)})
    return out


def _fmt(v, nd=1, suf=""):
    return "n/a" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{nd}f}{suf}"


# ---------------------------------------------------------------------------
# US
# ---------------------------------------------------------------------------
@ttl_cache(ttl=6 * 3600)
def us_screens() -> dict:
    hist = us.history(tuple(US_UNIVERSE), "2y")
    with ThreadPoolExecutor(max_workers=4) as ex:
        fnds = dict(zip(US_UNIVERSE, ex.map(us.screen_fundamentals, US_UNIVERSE)))
    for s in US_UNIVERSE:  # yfinance 내부 캐시(sqlite) 잠금 회피: 투자의견 이력은 순차 조회
        fnds.setdefault(s, {}).update(us.street_ups(s))
    log.warning("screener street: %d/%d names with major-house upgrades (60d)",
                sum(1 for v in fnds.values() if v.get("major_ups")), len(US_UNIVERSE))
    rows = []
    for s in US_UNIVERSE:
        pf = _price_feats(hist.get(s))
        if not pf:
            continue
        rows.append({"symbol": s, **pf, **fnds.get(s, {})})
    df = pd.DataFrame(rows)
    if df.empty:
        return {}
    df["rs_rank"] = _rank_pct(df["ret_12_1"]) * 100
    num = lambda c: pd.to_numeric(df.get(c), errors="coerce")  # noqa: E731
    df["roe"], df["ev_ebitda"], df["fpe"] = num("roe"), num("ev_ebitda"), num("forward_pe")
    df["si"], df["dtc"], df["upside"] = num("short_pct_float"), num("short_ratio"), num("target_upside")

    qv = df[(df["roe"] > 15) & (df["ev_ebitda"] > 0)].copy()
    qv["score"] = _rank_pct(qv["roe"]) + _rank_pct(qv["ev_ebitda"], ascending=False) + _rank_pct(qv["fpe"], ascending=False).fillna(0)
    trend = (df["price"] > df["ma50"]) & (df["ma50"] > df["ma150"]) & (df["ma150"] > df["ma200"]) & df["ma200_rising"] \
        & (df["off_high"] >= -25) & (df["above_low"] >= 30) & (df["rs_rank"] >= 70)
    return {
        "Quality-Value": {
            "desc": "펀더멘털 롱숏 롱북 스타일: ROE 15%↑ 중 EV/EBITDA·Fwd PER 저평가 상위 (퀄리티를 싸게)",
            "picks": _rows(qv.sort_values("score", ascending=False).head(8), lambda r: (
                f"ROE {_fmt(r['roe'])}%, EV/EBITDA {_fmt(r['ev_ebitda'])}x, Fwd PER {_fmt(r['fpe'])}x, 마진 {_fmt(r.get('profit_margin'))}%")),
        },
        "Momentum (12-1)": {
            "desc": "퀀트/CTA 모멘텀: 최근 1개월 제외 12개월 수익률 상위 + 200일선 위 (단기 반전 노이즈 제거)",
            "picks": _rows(_pick(df, df["above_200"], "ret_12_1"), lambda r: (
                f"12-1M {_fmt(r['ret_12_1'], 0)}%, 52주 고점 대비 {_fmt(r['off_high'])}%, RSI {_fmt(r['rsi'], 0)}")),
        },
        "Trend Template (Breakout)": {
            "desc": "Minervini SEPA 식: 이평 정배열(50>150>200, 200 상승) + 52주 고점 25% 이내 + RS 상위 → 돌파 후보",
            "picks": _rows(_pick(df, trend, "off_high"), lambda r: (
                f"고점 대비 {_fmt(r['off_high'])}%, 저점 대비 +{_fmt(r['above_low'], 0)}%, RS {_fmt(r['rs_rank'], 0)}, 거래량 {_fmt(r['vol_ratio'])}x")),
        },
        "Pullback in Uptrend": {
            "desc": "평균회귀: 장기 상승추세(200일선 위·상승) 종목의 단기 과매도 → 눌림목 매수 후보",
            "picks": _rows(_pick(df, df["above_200"] & df["ma200_rising"] & ((df["rsi"] < 38) | (df["d3"] < -2 * df["atr_pct"])),
                                 "rsi", ascending=True), lambda r: (
                f"RSI {_fmt(r['rsi'], 0)}, 3일 {_fmt(r['d3'])}%, 200일선 위 유지")),
        },
        "Short Squeeze Setup": {
            "desc": "숏 크라우딩: 유니버스 내 SI%float·DTC 상위인데 20일선 회복 → 숏커버 랠리 위험(기회)",
            "picks": _rows(_pick(df, (df["si"] >= 2.5) & (df["dtc"] >= 2) & df["above_20"], "si"), lambda r: (
                f"SI {_fmt(r['si'])}% float, DTC {_fmt(r['dtc'])}일, 1M {_fmt(r['ret_1m'])}%")),
        },
        "Street Revision": {
            "desc": "셀사이드 모멘텀: 메이저 하우스 최근 60일 상향·개시·목표가 상향 + 컨센서스 목표가 괴리 (투자의견 변경은 수 주 늦게 반영될 수 있음)",
            "picks": _rows(df.assign(_ups=pd.to_numeric(df.get("major_ups"), errors="coerce").fillna(0))
                           .query("_ups > 0 and (upside != upside or upside <= 60)")  # 괴리 60%↑ = 분할 등 데이터 오류 가능
                           .sort_values(["_ups", "upside"], ascending=False).head(8), lambda r: (
                f"메이저 상향 {int(r.get('major_ups') or 0)}건 ({r.get('major_houses') or ''}), 목표가 괴리 {_fmt(r['upside'])}%")),
        },
    }


# ---------------------------------------------------------------------------
# KR
# ---------------------------------------------------------------------------
@ttl_cache(ttl=6 * 3600)
def kr_screens() -> dict:
    uni = kr.screen_universe()  # {code: (name, market)}
    if not uni:
        return {"_note": "KRX 로그인 필요 (KRX_ID/KRX_PW)"}
    sym = {c: (f"{c}.KQ" if m == "KOSDAQ" else f"{c}.KS") for c, (_, m) in uni.items()}
    hist = us.history(tuple(sym.values()), "2y")
    fnd = kr.screen_fundamentals()  # code → {per, pbr, eps, bps, div, mcap}
    flow = kr.screen_flows()        # code → {foreign_20d_eok, short_bal_chg_pct}
    rows = []
    for c, (name, m) in uni.items():
        pf = _price_feats(hist.get(sym[c]))
        if not pf:
            continue
        rows.append({"symbol": c, "name": name, **pf, **fnd.get(c, {}), **flow.get(c, {})})
    df = pd.DataFrame(rows)
    if df.empty:
        return {}
    df["rs_rank"] = _rank_pct(df["ret_12_1"]) * 100
    for col in ("per", "pbr", "roe", "div", "mcap_eok", "foreign_20d_eok", "short_bal_chg_pct"):
        df[col] = pd.to_numeric(df.get(col), errors="coerce")
    df["foreign_pct_mcap"] = df["foreign_20d_eok"] / df["mcap_eok"] * 100

    qv = df[(df["roe"] > 10) & (df["per"] > 0)].copy()
    qv["score"] = _rank_pct(qv["roe"]) + _rank_pct(qv["per"], ascending=False) + _rank_pct(qv["pbr"], ascending=False)
    trend = (df["price"] > df["ma50"]) & (df["ma50"] > df["ma150"]) & (df["ma150"] > df["ma200"]) & df["ma200_rising"] \
        & (df["off_high"] >= -25) & (df["above_low"] >= 30) & (df["rs_rank"] >= 70)
    return {
        "Quality-Value": {
            "desc": "ROE 10%↑ 중 PER·PBR 저평가 상위 (밸류업/주주환원 테마와 결합해 보기 좋음)",
            "picks": _rows(qv.sort_values("score", ascending=False).head(8), lambda r: (
                f"ROE {_fmt(r['roe'])}%, PER {_fmt(r['per'])}x, PBR {_fmt(r['pbr'], 2)}x, 배당 {_fmt(r['div'])}%")),
        },
        "Momentum (12-1)": {
            "desc": "12-1개월 수익률 상위 + 200일선 위",
            "picks": _rows(_pick(df, df["above_200"], "ret_12_1"), lambda r: (
                f"12-1M {_fmt(r['ret_12_1'], 0)}%, 고점 대비 {_fmt(r['off_high'])}%, RSI {_fmt(r['rsi'], 0)}")),
        },
        "Trend Template (Breakout)": {
            "desc": "이평 정배열 + 52주 고점 25% 이내 + RS 상위",
            "picks": _rows(_pick(df, trend, "off_high"), lambda r: (
                f"고점 대비 {_fmt(r['off_high'])}%, RS {_fmt(r['rs_rank'], 0)}, 거래량 {_fmt(r['vol_ratio'])}x")),
        },
        "Pullback in Uptrend": {
            "desc": "장기 상승추세 중 단기 과매도 눌림",
            "picks": _rows(_pick(df, df["above_200"] & df["ma200_rising"] & ((df["rsi"] < 38) | (df["d3"] < -2 * df["atr_pct"])),
                                 "rsi", ascending=True), lambda r: f"RSI {_fmt(r['rsi'], 0)}, 3일 {_fmt(r['d3'])}%"),
        },
        "Foreign Accumulation": {
            "desc": "외국인 20일 순매수(시총 대비) 상위 + 공매도 잔고 감소 → 외국계 롱 포지션 구축 추정",
            "picks": _rows(_pick(df, (df["foreign_20d_eok"] > 0) & ~(df["short_bal_chg_pct"] > 5), "foreign_pct_mcap"), lambda r: (
                f"외인 20D {_fmt(r['foreign_20d_eok'], 0)}억 (시총의 {_fmt(r['foreign_pct_mcap'], 2)}%), 공매도잔고 {_fmt(r['short_bal_chg_pct'])}%")),
        },
        "Short Covering Candidates": {
            "desc": "공매도 잔고 급감 + 주가 반등 → 숏커버 진행 중 (지속성은 잔고 추이로 확인)",
            "picks": _rows(_pick(df, (df["short_bal_chg_pct"] < -10) & (df["ret_1m"] > 0), "short_bal_chg_pct", ascending=True), lambda r: (
                f"공매도잔고 {_fmt(r['short_bal_chg_pct'])}%, 1M {_fmt(r['ret_1m'])}%")),
        },
    }


def all_screens() -> dict:
    return {"asof": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "US": us_screens(), "KR": kr_screens()}
