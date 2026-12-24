"""금리·FICC 데이터 (전부 무료).

- 국고채·크레딧 최종호가: KRX 장외채권수익률(시계열) + 금융투자협회 당일 고시(교차 검증)
- 국채선물 투자자별 순매수·시세: KRX (KRX_ID/KRX_PW 필요). 당일 최종치는 18시 이후 제공
- 미 국채 par yield: 재무부 일별 곡선 / 일본 국채: 재무성 CSV
- 기준금리: 한국은행 ECOS (ECOS_API_KEY 없으면 공개 sample 키 — 1회 10건 제한이라 최근 값만)
- 입찰: 재정경제부 국채시장 캘린더(국고채), TreasuryDirect(미 국채)
실패하면 빈 값을 돌려주고, 노트에서는 해당 줄이 빠진다 (추정으로 채우지 않는다).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import os
import re

import requests

from ..cache import ttl_cache

log = logging.getLogger(__name__)
KST = dt.timezone(dt.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0"}
KTB = {"1": "3006", "2": "3019", "3": "3000", "5": "3007", "10": "3013", "20": "3014", "30": "3017", "AA": "3009", "CD": "4000"}
FUT = {"3": ("KR___FUBM3", "KRDRVFUBM3"), "10": ("KR___FUBMA", "KRDRVFUBMA")}  # 만기: (투자자별 코드, 시세 코드)
UST_COL = {"3M": "3 Mo", "1": "1 Yr", "2": "2 Yr", "3": "3 Yr", "5": "5 Yr", "10": "10 Yr", "30": "30 Yr"}


def _num(x) -> float | None:
    try:
        return float(str(x).replace(",", "").strip())
    except ValueError:
        return None


def _req(method: str, url: str, headers: dict | None = None, **kw) -> requests.Response:
    """국내 기관 사이트는 해외 서버에서 접속이 자주 끊겨 짧게 여러 번 시도한다."""
    for i in range(4):
        try:
            r = requests.request(method, url, headers={**UA, **(headers or {})}, timeout=(8, 25), **kw)
            r.raise_for_status()
            return r
        except (requests.ConnectionError, requests.Timeout) as e:
            if i == 3:
                raise
            log.info("retry %s: %s", url.split("/")[2], type(e).__name__)
    raise RuntimeError("unreachable")


def _get(url: str, **kw) -> requests.Response:
    return _req("GET", url, **kw)


# ---------------------------------------------------------------------------
# KRX
# ---------------------------------------------------------------------------
def _krx(stat: str, **params) -> list[dict]:
    from pykrx.website.krx.krxio import KrxWebIo

    class _Io(KrxWebIo):
        bld = f"dbms/MDC/STAT/standard/{stat}"

        def fetch(self, **k):
            return self.read(**k)

    return _Io().fetch(**params).get("output") or []


@ttl_cache(ttl=600)
def ktb_history(days: int = 400) -> dict[str, dict[str, float]]:
    """{만기: {YYYY-MM-DD: 최종호가 수익률}}"""
    end = dt.datetime.now(KST).date()
    out = {}
    for tenor, code in KTB.items():
        try:
            rows = _krx("MDCSTAT11402", inqTpCd="E", strtDd=f"{end - dt.timedelta(days=days):%Y%m%d}", endDd=f"{end:%Y%m%d}", bndKindTpCd=code)
            out[tenor] = {r["DISCLS_DD"].replace("/", "-"): v for r in rows if (v := _num(r["LST_ORD_BAS_YD"]))}
        except Exception as e:  # noqa: BLE001
            log.warning("KTB %s history failed: %s", tenor, e)
    return out


@ttl_cache(ttl=600)
def futures_flows(days: int = 40) -> dict[str, list[dict]]:
    """국채선물 투자자별 일별 순매수(계약, 정규+야간). [{date, foreign, inst, retail}] 오래된 날짜부터."""
    end = dt.datetime.now(KST).date()
    out = {}
    for tenor, (code, _) in FUT.items():
        try:
            rows = _krx("MDCSTAT13102", locale="ko_KR", inqTpCd="2", prtType="QTY", prtCheck="SUN", isuCd=code, isuCd2="",
                        aggBasTpCd="", share="1", money="1", strtDd=f"{end - dt.timedelta(days=days):%Y%m%d}", endDd=f"{end:%Y%m%d}")
            recs = [{"date": r["TRD_DD"][:10].replace("/", "-"), "foreign": _num(r["A12"]), "inst": _num(r["A07"]), "retail": _num(r["A09"])} for r in rows]
            # 거래가 집계되지 않은 날(전부 0)은 '순매수 0'이 아니라 데이터 없음으로 본다
            out[tenor] = sorted((r for r in recs if r["foreign"] is not None and (r["foreign"] or r["inst"])), key=lambda r: r["date"])
        except Exception as e:  # noqa: BLE001
            log.warning("KTB futures flows %s failed: %s", tenor, e)
    return out


@ttl_cache(ttl=600)
def futures_quote(date: str) -> dict[str, dict]:
    """국채선물 최근월(미결제 최대) 정규장 종가. {만기: {price, chg, oi}}"""
    out = {}
    for tenor, (_, prod) in FUT.items():
        try:
            rows = [r for r in _krx("MDCSTAT12501", trdDd=date.replace("-", ""), prodId=prod, mktTpCd="T", rghtTpCd="T")
                    if " F 20" in r["ISU_NM"] and "야간" not in r["ISU_NM"] and _num(r["TDD_CLSPRC"])]
            if rows:
                r = max(rows, key=lambda x: _num(x["ACC_OPNINT_QTY"]) or 0)
                out[tenor] = {"price": _num(r["TDD_CLSPRC"]), "chg": _num(r["CMPPREVDD_PRC"]), "oi": _num(r["ACC_OPNINT_QTY"])}
        except Exception as e:  # noqa: BLE001
            log.warning("KTB futures quote %s failed: %s", tenor, e)
    return out


# ---------------------------------------------------------------------------
# 금융투자협회 최종호가 (교차 검증 + 통안채·50년물)
# ---------------------------------------------------------------------------
_KOFIA = {"국고채권(1년)": "1", "국고채권(2년)": "2", "국고채권(3년)": "3", "국고채권(5년)": "5", "국고채권(10년)": "10", "국고채권(20년)": "20",
          "국고채권(30년)": "30", "국고채권(50년)": "50", "통안증권(91일)": "MSB91", "통안증권(1년)": "MSB1", "통안증권(2년)": "MSB2",
          "한전채(3년)": "KEPCO", "회사채(무보증3년)AA-": "AA", "CD수익률(91일)": "CD"}


@ttl_cache(ttl=300)
def kofia_close(date: str) -> dict[str, dict]:
    """{만기: {y, prev}}. 최종호가 고시 전이거나 휴장이면 {}."""
    body = ('<?xml version="1.0" encoding="utf-8"?><message><proframeHeader><pfmAppName>BIS-KOFIABOND</pfmAppName>'
            '<pfmSvcName>BISLastAskPrcROPSrchSO</pfmSvcName><pfmFnName>listDay</pfmFnName></proframeHeader><systemHeader></systemHeader>'
            f'<BISComDspDatDTO><val1>{date.replace("-", "")}</val1></BISComDspDatDTO></message>')
    try:
        t = _req("POST", "https://www.kofiabond.or.kr/proframeWeb/XMLSERVICES/", data=body, headers={"Content-Type": "text/xml"}).text
    except Exception as e:  # noqa: BLE001
        log.warning("bond close fetch failed: %s", e)
        return {}
    out = {}
    for blk in t.split("<BISComDspDatDTO>")[1:]:
        v = {k: x.strip() for k, x in re.findall(r"<(val\d+)>([^<]*)</", blk)}
        key, y = _KOFIA.get(v.get("val1", "")), _num(v.get("val4", ""))
        if key and y:
            out[key] = {"y": y, "prev": _num(v.get("val6", ""))}
    return out


# ---------------------------------------------------------------------------
# 해외 금리 · 기준금리
# ---------------------------------------------------------------------------
@ttl_cache(ttl=900)
def ust_history() -> dict[str, dict[str, float]]:
    """미 재무부 par yield. {만기: {date: y}} (올해 + 작년)"""
    out: dict[str, dict[str, float]] = {k: {} for k in UST_COL}
    yr = dt.datetime.now(KST).year
    for y in (yr - 1, yr):
        try:
            t = _get("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                     f"{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv").text
            for r in csv.DictReader(io.StringIO(t)):
                d = dt.datetime.strptime(r["Date"], "%m/%d/%Y").strftime("%Y-%m-%d")
                for k, col in UST_COL.items():
                    if (v := _num(r.get(col, ""))) is not None:
                        out[k][d] = v
        except Exception as e:  # noqa: BLE001
            log.warning("UST curve %s failed: %s", y, e)
    return {k: v for k, v in out.items() if v}


@ttl_cache(ttl=3600)
def jgb() -> dict[str, dict]:
    """일본 국채 10·30년: {만기: {y, chg_bp, date}}"""
    try:
        t = _get("https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv").text
        rows = list(csv.reader(io.StringIO(t)))
        head = next(r for r in rows if r and r[0] == "Date")
        data = [r for r in rows if r and re.match(r"\d{4}/\d", r[0])]
        out = {}
        for k in ("10", "30"):
            i = head.index(f"{k}Y")
            v = [(r[0], _num(r[i])) for r in data if _num(r[i]) is not None]
            if len(v) >= 2:
                out[k] = {"y": v[-1][1], "chg_bp": (v[-1][1] - v[-2][1]) * 100, "date": dt.datetime.strptime(v[-1][0], "%Y/%m/%d").strftime("%Y-%m-%d")}
        return out
    except Exception as e:  # noqa: BLE001
        log.warning("JGB failed: %s", e)
        return {}


@ttl_cache(ttl=3600)
def bok_base() -> float | None:
    end = dt.datetime.now(KST).date()
    key = os.getenv("ECOS_API_KEY", "").strip() or "sample"
    try:
        j = _get(f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/10/722Y001/D/{end - dt.timedelta(days=8):%Y%m%d}/{end:%Y%m%d}/0101000").json()
        return _num(j["StatisticSearch"]["row"][-1]["DATA_VALUE"])
    except Exception as e:  # noqa: BLE001
        log.warning("BOK base rate failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# 입찰
# ---------------------------------------------------------------------------
@ttl_cache(ttl=3600)
def ktb_auctions(days: int = 10) -> list[dict]:
    """앞으로 N일 국고채 경쟁입찰 [{date, tenor}]"""
    today = dt.datetime.now(KST).date()
    out = []
    for d in {(x.year, x.month) for x in (today, today + dt.timedelta(days=days))}:
        try:
            r = _req("POST", "https://ktb.moef.go.kr/mnbyIsuCldr.do",
                     data={"searchYear": d[0], "searchMonth": f"{d[1]:02d}", "searchDate": "01"})
            t = re.sub(r"[\s|]*\|[\s|]*", "|", re.sub(r"<[^>]+>", "|", r.text))
            for y, m, dd, name in re.findall(r"\|(\d{4})\.(\d\d)\.(\d\d)\.\|([^|]{2,30})", t):
                day = dt.date(int(y), int(m), int(dd))
                if today <= day <= today + dt.timedelta(days=days):
                    out.append({"date": day.isoformat(), "tenor": name.strip()})
        except Exception as e:  # noqa: BLE001
            log.warning("KTB auction calendar failed: %s", e)
    return sorted({(a["date"], a["tenor"]): a for a in out}.values(), key=lambda a: a["date"])


def _coupon(x: dict) -> bool:
    return x.get("securityType") in ("Note", "Bond") and x.get("floatingRate") != "Yes" and x.get("inflationProtected") != "Yes"


@ttl_cache(ttl=1800)
def ust_auctions() -> dict[str, list[dict]]:
    """미 국채 이표채 입찰: 예정(upcoming)과 최근 5일 결과(results)."""
    base = "https://www.treasurydirect.gov/TA_WS/securities"
    out: dict[str, list[dict]] = {"upcoming": [], "results": []}
    try:
        for x in _get(f"{base}/upcoming?format=json").json():
            if _coupon(x):
                out["upcoming"].append({"date": x["competitiveAuctionCloseDate"][:10], "term": x["originalSecurityTerm"].replace("-Year", "년"),
                                        "bn": round((_num(x.get("offeringAmount")) or 0) / 1e9)})
        for x in _get(f"{base}/auctioned?format=json&days=5").json():
            hy, btc = _num(x.get("highYield")), _num(x.get("bidToCoverRatio"))
            if _coupon(x) and hy and btc:
                ind = _num(x.get("indirectBiddersCompetitiveParAwarded"))
                tot = sum(_num(x.get(f"{k}CompetitiveParAwarded")) or 0 for k in ("indirectBidders", "directBidders", "primaryDealers"))
                out["results"].append({"date": x["competitiveAuctionCloseDate"][:10], "term": x["originalSecurityTerm"].replace("-Year", "년"),
                                       "high_yield": hy, "btc": btc, "indirect_pct": round(ind / tot * 100, 1) if ind and tot else None})
    except Exception as e:  # noqa: BLE001
        log.warning("UST auctions failed: %s", e)
    for k in out:
        out[k].sort(key=lambda a: a["date"])
    return out
