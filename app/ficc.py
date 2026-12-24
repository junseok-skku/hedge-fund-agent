"""FICC 데스크 노트 — 에쿼티 다이제스트와 완전히 분리된 하루 2회 발송.

  python -m app.ficc morning|close [--wait] [--no-send] [--force]
  python -m app.ficc test            # FICC 채널 연결 확인

08:30 FICC Morning : 밤사이 미 금리·달러·유가 → 국고채 개장 read-across, 오늘 전화할 고객과 할 말
18:15 FICC Close   : 국고채 커브, 외국인 국채선물(DV01 환산), 환헤지 후 금리, 크레딧, Desk Q&A

발송 대상은 TELEGRAM_FICC_CHAT_ID 뿐이다. 비어 있으면 아카이브만 하고 보내지 않는다
(에쿼티 채널로 새는 것을 막기 위해 TELEGRAM_CHAT_ID 로 대체하지 않음).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

from . import telegram as T
from .analysis import rates_math as RM
from .analysis.desk_llm import call_llm, use_system
from .data import calendar as CAL
from .data import news as N
from .data import rates as R

log = logging.getLogger("ficc")
KST = dt.timezone(dt.timedelta(hours=9))
WD = "월화수목금토일"
DIR = Path(__file__).resolve().parent.parent / "archive" / "ficc"
SESSIONS = {"morning": {"title": "🏦 FICC Morning", "time": (8, 30), "lead": 11},
            "close": {"title": "🏦 FICC Close", "time": (18, 15), "lead": 11}}
FX = {"KRW=X": "USD/KRW", "JPY=X": "USD/JPY", "DX-Y.NYB": "DXY", "CL=F": "WTI", "GC=F": "Gold", "HG=F": "Copper",
      "LQD": "IG ETF", "HYG": "HY ETF", "^MOVE": "MOVE"}
NEWS = {"bond": "https://news.einfomax.co.kr/rss/S1N16.xml", "cnbc": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258"}
# 정책회의 (KST 기준 발표일). 출처: 한국은행·연준 공표 일정. FOMC 는 미국 둘째 날 발표 → 한국시간 다음 날 새벽
MEETINGS = {"금통위": ["2027-01-14", "2027-02-25", "2027-04-09", "2027-05-27", "2027-07-15", "2027-08-26", "2027-10-15", "2027-11-25"],
            "FOMC": ["2027-01-28", "2027-03-18", "2027-04-29", "2027-06-10", "2027-07-29", "2027-09-16", "2027-10-28", "2027-11-18"]}

FICC_SYSTEM = """당신은 글로벌 투자은행 서울지점 FICC Sales 데스크의 시니어 세일즈다. prop 이 아니라 agency 관점이다.
고객은 외국인 리얼머니(중앙은행·연기금·글로벌 채권펀드), 헤지펀드, 국내 보험·연기금, 은행·증권 운용 데스크, 수출입 기업이다.
좋은 FICC 세일즈는 시황을 읽어주지 않는다. '이 움직임이 이 고객의 포지션에 무슨 뜻이고, 그래서 무엇을 논의할지'를 말한다.
규칙
- 제공된 데이터와 헤드라인에 근거해서만 말한다. 수치는 데이터 값을 부호까지 그대로 쓰고, 새 수치를 만들지 않는다.
- 금리 상승 = 채권 가격 하락. 외국인 선물 순매도 = 듀레이션 축소(헤지일 수도 있음). 방향을 헷갈리지 마라.
- 데이터 만으로 원인을 알 수 없으면 원인을 단정하지 않는다. 고객 포지션은 추정이므로 '~라면', '~가능성'으로 쓴다.
- 문체: 한국어 데스크 메신저 톤, 짧게. 업계 용어(duration, steepener, carry, real money, basis 등)는 그대로 사용 가능.
- '1,335원대', '5%선'처럼 데이터에 없는 뭉뚱그린 수준은 쓰지 않는다.
- 매수·매도 권유가 아니라 논의 거리로 쓴다. 데이터 출처나 작성 도구는 언급하지 않는다."""

TASK = """아래 DRAFT(계산된 수치)와 DATA 로 '{title}' 의 해석 부분만 써라. 형식(정확히 지켜라, 각 항목 한 줄):
CALL: <{when} 금리·환율 시장을 한 문장으로, 45자 내외>
1. <가장 중요한 움직임과 커브 의미, 수치 포함, 70자 이내>
2. <누가: 외국인 선물 수급 또는 상대가치(환헤지 후 금리), 70자 이내>
3. <FX·크레딧·입찰 등 연결 고리, 70자 이내>
C1: <외국인 리얼머니에게 할 말 — 왜 지금 관심 가질지와 확인할 질문, 80자 이내>
C2: <국내 보험·연기금에게 할 말, 80자 이내>
C3: <헤지펀드·운용 데스크에게 할 말 (커브·선물), 80자 이내>
C4: <수출입 기업·FX 고객에게 할 말, 80자 이내>
RISK: <이 시각이 틀리는 조건 한 문장>

DRAFT:
{draft}

DATA:
"""
CLIENTS = {"C1": "외국인 리얼머니", "C2": "보험·연기금", "C3": "헤지펀드·운용", "C4": "기업·FX"}


def _now() -> dt.datetime:
    return dt.datetime.now(KST)


def bp(v: float | None, d: int = 1) -> str:
    return "—" if v is None else f"{round(v, d) + 0.0:+.{d}f}bp" if round(v, d) else "보합"


def kr_holiday(d: dt.date) -> bool:
    """한국 채권시장 휴장일 (주말·공휴일·근로자의날·연말 폐장일)."""
    if d.weekday() >= 5 or (d.month, d.day) in ((5, 1), (12, 31)):
        return True
    import holidays
    return d in holidays.country_holidays("KR", years=d.year)


# ---------------------------------------------------------------------------
# 수집
# ---------------------------------------------------------------------------
def _last2(s: dict[str, float]) -> tuple[str, float, float | None] | None:
    """(날짜, 값, 전일 대비 bp)"""
    ds = sorted(s)
    if not ds:
        return None
    return ds[-1], s[ds[-1]], round((s[ds[-1]] - s[ds[-2]]) * 100, 1) if len(ds) > 1 else None


def _spread_stat(a: dict, b: dict, cur: float | None = None) -> dict | None:
    """a-b 스프레드(bp): 현재, 전일비, 1년 백분위. 공통 날짜 기준."""
    ds = sorted(set(a) & set(b))[-250:]
    if len(ds) < 2:
        return None
    v = [round((a[d] - b[d]) * 100, 1) for d in ds]
    last = v[-1] if cur is None else round(cur, 1)
    return {"bp": last, "chg": round(v[-1] - v[-2], 1), "pct1y": RM.pctile(v, last)}


def collect(session: str) -> dict:
    from .data import us_market as us

    ktb = R.ktb_history()
    ust = R.ust_history()
    today = _now().strftime("%Y-%m-%d")
    if session == "close":  # 당일 고시로 채우고, 두 출처가 어긋나는 만기는 뺀다
        off = R.kofia_close(today)
        for k, v in off.items():
            if k in ktb:
                other = ktb[k].get(today)
                if other is not None and abs(other - v["y"]) > 0.005:
                    log.warning("KTB %s 불일치 %.3f vs %.3f → 제외", k, other, v["y"])
                    ktb[k].pop(today)
                else:
                    ktb[k][today] = v["y"]
    y10 = ktb.get("10") or {}
    kr_date = max(y10) if y10 else None
    kr, us_ = {}, {}
    for k, s in ktb.items():
        x = _last2(s)
        if x and x[0] == kr_date:  # 기준일이 다른(늦은) 만기는 섞지 않음
            kr[k] = {"y": x[1], "chg": x[2]}
    us_date = max(ust["10"]) if ust.get("10") else None
    for k, s in ust.items():
        x = _last2(s)
        if x and x[0] == us_date:
            us_[k] = {"y": x[1], "chg": x[2]}
    flows = {k: [r for r in v if kr_date and r["date"] <= kr_date] for k, v in R.futures_flows().items()}
    q = {r["symbol"]: r for r in us.quote_table(FX) if not r.get("error") and r.get("chg_pct") is not None}
    return {"session": session, "ktb": ktb, "ust": ust, "kr": kr, "us": us_, "kr_date": kr_date, "us_date": us_date,
            "flows": flows, "fut": R.futures_quote(kr_date) if kr_date else {}, "fx": q, "jgb": R.jgb(), "base": R.bok_base(),
            "ktb_auc": R.ktb_auctions(), "ust_auc": R.ust_auctions(),
            "events": CAL.upcoming(hours=26, countries=("USD", "KRW", "JPY")),
            "news": [n["title"] for n in N.collect(tuple(NEWS.items()), hours=14, limit=40)]}


# ---------------------------------------------------------------------------
# 계산
# ---------------------------------------------------------------------------
def metrics(d: dict) -> dict:
    kr, us_, ktb, ust = d["kr"], d["us"], d["ktb"], d["ust"]
    y = lambda t, k: (t.get(k) or {}).get("y")  # noqa: E731
    ch = lambda t, k: (t.get(k) or {}).get("chg")  # noqa: E731
    m: dict = {"kr_date": d["kr_date"], "us_date": d["us_date"], "base": d["base"], "ktb": kr, "ust": us_, "jgb": d["jgb"]}
    m["kr_curve"] = RM.curve_regime(ch(kr, "3"), ch(kr, "10"))
    m["us_curve"] = RM.curve_regime(ch(us_, "2"), ch(us_, "10"))
    if "3" in kr and "10" in kr:
        m["kr_3s10s"] = _spread_stat(ktb["10"], ktb["3"])
    if "10" in kr and "30" in kr:
        m["kr_10s30s"] = _spread_stat(ktb["30"], ktb["10"])
    if "2" in us_ and "10" in us_:
        m["us_2s10s"] = _spread_stat(ust["10"], ust["2"])
    if "10" in kr and "10" in us_:
        m["us_kr_10y"] = _spread_stat(ust["10"], ktb["10"], (y(us_, "10") - y(kr, "10")) * 100)
        m["us_kr_10y"].pop("chg")  # 두 시장의 마감 시점이 달라 전일비는 쓰지 않음
    if "AA" in kr and "3" in kr:
        m["aa_spread"] = _spread_stat(ktb["AA"], ktb["3"])
    if d["base"] is not None and "3" in kr:
        m["ktb3_vs_base"] = round((y(kr, "3") - d["base"]) * 100, 1)
    # 환헤지 (3개월 금리차 이론값)
    if y(us_, "3M") and y(kr, "CD"):
        m["hedge"] = {k: RM.hedged(y(kr, k), y(us_, k), y(us_, "3M"), y(kr, "CD")) for k in ("3", "10", "30") if y(kr, k) and y(us_, k)}
    # 외국인 국채선물: 만기별 계약 수 + DV01 합산
    fl, tot1, tot5, complete = {}, 0.0, 0.0, True
    for k, yrs in (("3", 3), ("10", 10)):
        rows, px = d["flows"].get(k) or [], (d["fut"].get(k) or {}).get("price")
        if not rows or rows[-1]["date"] != d["kr_date"] or not px:
            complete = False
            continue
        dv = RM.fut_dv01(px, yrs)
        f1, f5 = rows[-1]["foreign"], sum(r["foreign"] for r in rows[-5:])
        streak, sign = 0, f1 > 0
        for r in reversed(rows):
            if r["foreign"] == 0 or (r["foreign"] > 0) != sign:
                break
            streak += 1
        fl[k] = {"d1": int(f1), "d5": int(f5), "d20": int(sum(r["foreign"] for r in rows[-20:])), "streak": streak, "dv01_won": round(dv),
                 "price": px, "ticks": round((d["fut"][k]["chg"] or 0) * 100)}
        tot1, tot5 = tot1 + f1 * dv, tot5 + f5 * dv
    m["flow"] = fl
    if complete:
        m["flow_dv01_eok"] = {"d1": round(tot1 / RM.EOK, 1), "d5": round(tot5 / RM.EOK, 1)}
        m["steepener_ratio"] = round(fl["10"]["dv01_won"] / fl["3"]["dv01_won"], 2)
    b = RM.lag_beta(ktb.get("10") or {}, ust.get("10") or {})
    # 아침: 국고 마감 이후에 끝난 미국장(미 날짜 >= 한국 기준일)의 변화만 read-across 로 쓴다
    if b and b["r2"] >= 0.1 and d["session"] == "morning" and d["kr_date"] and d["us_date"] and d["us_date"] >= d["kr_date"]:
        prior = [x for x in sorted(ust["10"]) if x < d["kr_date"]]
        if prior:
            mv = (y(us_, "10") - ust["10"][prior[-1]]) * 100
            m["readacross"] = {"us10_bp": round(mv, 1), "implied_bp": round(mv * b["beta"], 1), "beta": round(b["beta"], 2), "r2": round(b["r2"], 2)}
    m["fx"] = {k: {"last": r["last"], "chg_pct": r["chg_pct"]} for k, r in d["fx"].items()}
    return m


# ---------------------------------------------------------------------------
# 본문
# ---------------------------------------------------------------------------
def _md(date: str | None) -> str:
    return f"{int(date[5:7])}/{int(date[8:10])}" if date else "—"


def _row(t: dict, ks: tuple, suf: str = "년") -> str:
    return " · ".join(f"{k}{suf} {t[k]['y']:.{3 if suf == '년' else 2}f} ({bp(t[k]['chg'])})" for k in ks if k in t)


def _pct1y(s: dict) -> str:
    p = s.get("pct1y")
    if p is None:
        return ""
    return ", 1년 최고" if p >= 100 else ", 1년 최저" if p <= 1 else f", 1년 중 하위 {p}%" if p <= 50 else f", 1년 중 상위 {100 - p}%"


def _chg(v: float) -> str:
    return f"{v:+.1f}%" if round(v, 1) else "보합"


def _fxline(m: dict, keys: tuple) -> str:
    out = []
    for k in keys:
        r = m["fx"].get(k)
        if r:
            d = 1 if k in ("KRW=X", "DX-Y.NYB", "CL=F", "^MOVE") else 2 if k != "GC=F" else 0
            out.append(f"{FX[k]} {r['last']:,.{d}f} ({_chg(r['chg_pct'])})")
    return " · ".join(out)


def countdown(today: dt.date) -> str:
    out = []
    for name, ds in MEETINGS.items():
        nxt = next((x for x in map(dt.date.fromisoformat, ds) if x >= today), None)
        if nxt:
            out.append(f"{name} {nxt.month}/{nxt.day} (D-{(nxt - today).days})")
    return " · ".join(out)


def sections(d: dict, m: dict) -> list[str]:
    s, L = d["session"], []
    us_lab = f"<b>🇺🇸 미 국채</b> <i>({_md(m['us_date'])} 마감)</i>"
    kr_lab = f"<b>🇰🇷 국고채</b> <i>({_md(m['kr_date'])} 최종호가)</i>"

    def us_block():
        if not m["ust"]:
            return
        L.append(us_lab)
        L.append(_row(m["ust"], ("2", "5", "10", "30"), "Y"))
        if m.get("us_2s10s"):
            L.append(f"2s10s {m['us_2s10s']['bp']:+.0f}bp ({bp(m['us_2s10s']['chg'], 0)}{_pct1y(m['us_2s10s'])}) → {m['us_curve']}")
        for a in d["ust_auc"]["results"]:
            if a["date"] == m["us_date"]:
                L.append(f"입찰 {a['term']}: {a['high_yield']:.3f}%, 응찰률 {a['btc']:.2f}배" + (f", 간접 {a['indirect_pct']:.0f}%" if a["indirect_pct"] else ""))
        if m["jgb"].get("10"):
            L.append(f"JGB 10Y {m['jgb']['10']['y']:.3f} ({bp(m['jgb']['10']['chg_bp'])}, {_md(m['jgb']['10']['date'])})")

    def kr_block():
        if not m["ktb"]:
            return
        L.append(kr_lab)
        L.append(_row(m["ktb"], ("3", "5", "10", "30")))
        if m.get("kr_3s10s"):
            L.append(f"3s10s {m['kr_3s10s']['bp']:+.1f}bp ({bp(m['kr_3s10s']['chg'])}{_pct1y(m['kr_3s10s'])}) → {m['kr_curve']}")
        if m.get("ktb3_vs_base") is not None:
            L.append(f"기준금리 {m['base']:.2f}% 대비 3년 {m['ktb3_vs_base']:+.0f}bp")
        if m.get("us_kr_10y"):
            L.append(f"미-한 10년 금리차 {m['us_kr_10y']['bp']:+.0f}bp{_pct1y(m['us_kr_10y'])}")
        if s == "close" and m.get("aa_spread"):
            L.append(f"크레딧 AA- 3년 스프레드 {m['aa_spread']['bp']:.1f}bp ({bp(m['aa_spread']['chg'])}{_pct1y(m['aa_spread'])})")

    def flow_block():
        if not m["flow"]:
            return
        L.append(f"\n<b>🌐 외국인 국채선물</b> <i>({_md(m['kr_date'])}, 계약)</i>")
        for k, f in m["flow"].items():
            st = f", {f['streak']}일 연속 {'순매수' if f['d1'] > 0 else '순매도'}" if f["streak"] >= 2 else ""
            L.append(f"• {k}년 {f['d1']:+,} (5일 {f['d5']:+,}{st})")
        if m.get("flow_dv01_eok"):
            L.append(f"• DV01 합산 {m['flow_dv01_eok']['d1']:+.1f}억원/bp (5일 {m['flow_dv01_eok']['d5']:+.1f}억원)")

    if s == "morning":
        us_block()
        L.append("")
        kr_block()
        r = m.get("readacross")
        if r:
            L.append(f"↳ 개장 참고: 국고 마감 뒤 미 10년 {bp(r['us10_bp'])} → 국고 10년 {bp(r['implied_bp'])} <i>(1년 민감도 {r['beta']}, 설명력 {r['r2']:.0%})</i>")
        flow_block()
    else:
        kr_block()
        flow_block()
        L.append("")
        us_block()
    if m.get("hedge"):
        h = m["hedge"]
        L.append(f"\n<b>🔁 환헤지 후 비교</b> <i>(3개월 금리차 {next(iter(h.values()))['cost']:+.2f}%p 이론값, 베이시스 제외)</i>")
        if "3" in h:
            L.append(f"• 달러 투자자: 국고 3년 헤지 후 {h['3']['usd_view']:.2f}% → 미 3년 대비 {h['3']['usd_vs_ust_bp']:+d}bp")
        if "10" in h:
            L.append(f"• 원화 투자자: 미 10년 헤지 후 {h['10']['krw_view']:.2f}% → 국고 10년 대비 {h['10']['krw_vs_ktb_bp']:+d}bp")
    fx1, fx2 = _fxline(m, ("KRW=X", "JPY=X", "DX-Y.NYB")), _fxline(m, ("CL=F", "GC=F", "HG=F"))
    fx3 = _fxline(m, ("LQD", "HYG", "^MOVE"))
    if fx1 or fx2:
        L.append("\n<b>💱 FX · 원자재 · 크레딧</b>")
        L += [x for x in (fx1, fx2, fx3) if x]
    return L


def calendar_lines(d: dict) -> list[str]:
    today, L = _now().date(), []
    for a in d["ktb_auc"][:3]:
        L.append(f"• {_md(a['date'])} 국고채 {html.escape(a['tenor'])} 입찰")
    ups = [a for a in d["ust_auc"]["upcoming"] if a["date"] >= today.isoformat()][:3]
    if ups:
        L.append("• 미 국채 입찰 " + ", ".join(f"{_md(a['date'])} {a['term']} ${a['bn']}bn" for a in ups))
    L += [f"• {e['time']} {e['flag']} {html.escape(e['title'] or '')}" + (f" (예상 {html.escape(e['forecast'])} / 이전 {html.escape(e['previous'])})" if e["forecast"] else "")
          for e in d["events"][:4]]
    cd = countdown(today)
    return L + ([f"• {cd}"] if cd else [])


# ---------------------------------------------------------------------------
# 규칙 기반 해석 (LLM 이 없거나 검증에서 떨어진 항목을 채움)
# ---------------------------------------------------------------------------
def rule_text(d: dict, m: dict) -> dict:
    kr, us_, out = m["ktb"], m["ust"], {}
    tk = []
    if d["session"] == "morning" and "10" in us_:
        tk.append(f"미 10년 {us_['10']['y']:.2f}% ({bp(us_['10']['chg'])}), 커브는 {m['us_curve']}")
    if "3" in kr and "10" in kr:
        tk.append(f"국고 3년 {kr['3']['y']:.3f}% ({bp(kr['3']['chg'])}), 10년 {kr['10']['y']:.3f}% ({bp(kr['10']['chg'])}) → {m['kr_curve']}")
    if m.get("flow_dv01_eok"):
        v = m["flow_dv01_eok"]
        tk.append(f"외국인 국채선물 3년 {m['flow']['3']['d1']:+,}·10년 {m['flow']['10']['d1']:+,}계약, DV01 {v['d1']:+.1f}억원 {'확대' if v['d1'] > 0 else '축소'}")
    k = m["fx"].get("KRW=X")
    if k:
        tk.append(f"원/달러 {k['last']:,.1f}원 ({_chg(k['chg_pct'])})")
    out["tk"] = tk[:3]
    h = m.get("hedge") or {}
    if "3" in h:
        v = h["3"]["usd_vs_ust_bp"]
        out["C1"] = f"국고 3년은 환헤지 후 미 3년 대비 {v:+d}bp. {'헤지 매수 논리가 선다' if v > 0 else '헤지 매력은 약해 비헤지·지수 수요인지 확인'}"
    if "10" in h:
        v = h["10"]["krw_vs_ktb_bp"]
        out["C2"] = f"미 10년은 환헤지 후 국고 10년 대비 {v:+d}bp. {'해외채 비중을 논의할 구간' if v > 0 else '국내 장기물이 상대적으로 유리'}"
    if m.get("kr_3s10s"):
        s = m["kr_3s10s"]
        r = f", 중립 비율은 10년 1계약당 3년 {m['steepener_ratio']}계약" if m.get("steepener_ratio") else ""
        out["C3"] = f"3s10s {s['bp']:+.1f}bp ({bp(s['chg'])}){r}"
    if k:
        out["C4"] = f"원/달러 {k['last']:,.1f}원. 수출은 분할 매도, 수입은 결제 일정부터 확인"
    return out


# ---------------------------------------------------------------------------
# LLM 해석 + 수치 검증
# ---------------------------------------------------------------------------
_NUM = re.compile(r"(?<![\w.,])([-+]?)(\d[\d,]*(?:\.\d+)?)")
_TENOR = re.compile(r"\d+s\d+s|\d+\s*[~\-/]\s*\d+\s*년|\d+(?:년|개월|일|Y|M|y|m)(?![\d.])|\d+/\d+")


def _vals(text: str) -> list[tuple[str, float, int]]:
    """(부호, 절대값, 소수 자리). 만기·날짜 표기는 제외. 부호는 '-1.2', '+3' 처럼 바로 앞에 붙은 것만."""
    out = []
    for sg, n in _NUM.findall(_TENOR.sub(" ", text or "").replace("−", "-")):
        n = n.rstrip(",")
        out.append((sg, float(n.replace(",", "")), len(n.split(".")[1]) if "." in n else 0))
    return out


def verified(text: str, source: str) -> bool:
    """문장의 모든 숫자가 source 에 있는지. 부호가 붙은 숫자는 부호까지 맞아야 한다(-1.2bp 를 +1.2bp 로 쓰면 탈락)."""
    src = _vals(source)
    for sg, v, nd in _vals(text):
        if not sg and nd == 0 and v < 10:
            continue
        ok = False
        for s2, v2, _ in src:
            if abs(round(v2, nd) - v) < 1e-9 and (not sg or v == 0 or (s2 or "+") == sg):
                ok = True
                break
        if not ok:
            return False
    return True


def parse(txt: str | None) -> dict:
    out: dict = {"tk": []}
    for line in (txt or "").splitlines():
        s = line.replace("**", "").strip().lstrip("-• ").strip()
        if mt := re.match(r"(CALL|C[1-4]|RISK)\s*:\s*(.+)", s):
            out[mt[1]] = mt[2].strip()
        elif mt := re.match(r"[1-3][.)]\s+(.+)", s):
            out["tk"].append(mt[1].strip())
    return out


def interpret(d: dict, m: dict, title: str, body: list[str]) -> tuple[dict, str]:
    rule = rule_text(d, m)
    plain = html.unescape(re.sub(r"<[^>]+>", "", "\n".join(rule["tk"] + [v for k, v in rule.items() if k != "tk"] + body)))
    payload = {"metrics": m, "headlines": d["news"][:22]}
    with use_system(FICC_SYSTEM):
        txt, eng = call_llm(TASK.format(title=title, when="밤사이" if d["session"] == "morning" else "오늘", draft=plain), payload)
    got = parse(txt)
    src = plain + "\n" + "\n".join(d["news"][:22])
    bad = 0
    res: dict = {"tk": []}
    for x in got["tk"][:3]:
        if verified(x, src):
            res["tk"].append(x)
        else:
            bad += 1
            log.warning("수치 검증 탈락: %s", x)
    for k in ("CALL", "C1", "C2", "C3", "C4", "RISK"):
        if got.get(k):
            if verified(got[k], src):
                res[k] = got[k]
            else:
                bad += 1
                log.warning("수치 검증 탈락 %s: %s", k, got[k])
    if len(res["tk"]) < 2:
        res["tk"] = rule["tk"]
        if not res.get("CALL"):
            eng = "rule-based"
    if not res.get("CALL"):
        res["CALL"] = rule["tk"][0] if rule["tk"] else "금리 데이터 일부 지연"
    for k in CLIENTS:
        if not res.get(k) and rule.get(k):
            res[k] = rule[k]
    return res, eng + (f" · 검증 {bad}건 제외" if bad else "")


# ---------------------------------------------------------------------------
# Desk Q&A — 그날 수치로 답이 계산되는 문답 (거래일마다 순환)
# ---------------------------------------------------------------------------
def desk_qa(m: dict, day: dt.date) -> tuple[str, str] | None:
    kr, us_, h, f = m["ktb"], m["ust"], m.get("hedge") or {}, m["flow"]
    qa = []
    if "3" in f and "10" in f:
        qa.append(("국고 3s10s steepener 를 선물로 DV01 중립으로 잡으려면?",
                   f"10년 선물 1계약 DV01 이 약 {f['10']['dv01_won'] / 1e4:.1f}만원, 3년이 약 {f['3']['dv01_won'] / 1e4:.1f}만원. 그래서 10년 100계약 매도에 3년 약 {m['steepener_ratio'] * 100:.0f}계약 매수. "
                   "금리가 똑같이 움직이면 손익이 0 이고, 기울기에만 노출된다." if m.get("steepener_ratio") else ""))
    if "3" in h:
        qa.append(("외국인이 금리가 더 낮은 국고채를 사는 이유는?",
                   f"환헤지를 하면 단기 금리차 {h['3']['cost']:+.2f}%p 를 더 받는다. 오늘 국고 3년은 헤지 후 {h['3']['usd_view']:.2f}% 로 미 3년 대비 {h['3']['usd_vs_ust_bp']:+d}bp. "
                   "실제로는 여기에 cross-currency basis 가 더해지고, 지수 편입이나 비헤지 원화 강세 베팅 수요도 있다."))
    if "10" in h:
        qa.append(("보험사가 미 국채 대신 국고채를 사는 조건은?",
                   f"미 10년 {us_['10']['y']:.2f}% 에서 환헤지 비용 {h['10']['cost']:.2f}%p 를 빼면 {h['10']['krw_view']:.2f}%. 국고 10년 대비 {h['10']['krw_vs_ktb_bp']:+d}bp 다. "
                   "이 차이가 헤지 롤 위험과 자본 부담을 보상하지 못하면 국고채가 낫다. 부채 듀레이션 매칭 수요는 가격과 별개다."))
    if all(k in kr for k in ("3", "CD")):
        b = RM.breakeven_bp(kr["3"]["y"], kr["CD"]["y"], 3)
        qa.append(("국고 3년을 3개월 들고 가면 금리가 얼마나 올라도 버티나?",
                   f"3년 {kr['3']['y']:.3f}% 를 CD {kr['CD']['y']:.2f}% 로 조달하면 연 {(kr['3']['y'] - kr['CD']['y']) * 100:+.0f}bp 캐리. 3개월치를 듀레이션으로 나누면 손익분기 상승폭은 약 {b:.1f}bp. "
                   "캐리가 얇을수록 포지션은 방향성 베팅에 가깝다. (롤다운은 제외한 근사)"))
    if m.get("ktb3_vs_base") is not None:
        qa.append(("국고 3년 금리에 기준금리 기대가 얼마나 들어 있나?",
                   f"기준금리 {m['base']:.2f}% 대비 3년이 {m['ktb3_vs_base']:+.0f}bp. 25bp 단위로 나눠 '몇 번 인상 반영'이라 말하곤 하지만, 기간 프리미엄과 수급이 섞여 있어 그대로 인상 횟수로 읽으면 과장된다. 정확히는 IRS·OIS 선도금리로 본다."))
    if m.get("aa_spread"):
        s = m["aa_spread"]
        qa.append(("크레딧 스프레드가 오늘 말해주는 것은?",
                   f"AA- 3년은 국고 대비 {s['bp']:.1f}bp ({bp(s['chg'])}). 국고 금리가 내려도 회사채가 덜 따라오면 스프레드는 벌어진다. 그래서 '금리 하락 = 회사채 강세'가 아니라, 금리와 스프레드를 나눠 설명해야 한다."))
    if "10" in kr:
        y = kr["10"]["y"]
        dv = RM.fut_price(y - 0.005, 10, y) - RM.fut_price(y + 0.005, 10, y)
        pnl = -(kr["10"]["chg"] or 0) * dv / 100 * 1e10 / 1e4
        qa.append(("국고 10년 100억원 보유 고객의 오늘 손익은?",
                   f"10년 {y:.3f}% 에서 DV01 은 100억원당 약 {dv / 100 * 1e10 / 1e4:,.0f}만원. 오늘 변동은 {bp(kr['10']['chg'])} 이라 약 {pnl:+,.0f}만원. 고객에게는 금리보다 원화 손익으로 먼저 말하는 편이 빠르다."))
    if "3" in f:
        qa.append(("외국인이 국채선물을 팔면 무조건 약세 신호인가?",
                   f"오늘 3년 {f['3']['d1']:+,}계약, 5일 {f['3']['d5']:+,}계약. 현물을 사며 선물로 헤지하거나 만기를 옮기는 거래일 수도 있어, 현물 순매수·미결제약정·커브를 같이 봐야 한다. 가격이 같은 방향으로 움직였는지도 확인한다."))
    qa = [x for x in qa if x[1]]
    return qa[day.toordinal() % len(qa)] if qa else None


# ---------------------------------------------------------------------------
# 조립
# ---------------------------------------------------------------------------
def build(session: str, link: str | None = None) -> dict:
    d = collect(session)
    now, m = _now(), metrics(d)
    today = now.strftime("%Y-%m-%d")
    title = SESSIONS[session]["title"]
    ready = bool(m["ust"] and m["ktb"]) if session == "morning" else bool(m["ktb"]) and m["kr_date"] == today
    if not ready:
        return {"session": session, "date": today, "ready": False, "metrics": m}
    body = sections(d, m)
    r, eng = interpret(d, m, title, body)
    H = [f"<b>{title}</b> | {now:%m/%d}({WD[now.weekday()]})", "━━━━━━━━━━━━", f"🎯 <b>{html.escape(r['CALL'])}</b>", ""]
    H += [f"{i}. {html.escape(x)}" for i, x in enumerate(r["tk"], 1)]
    H += ["", "<b>📞 오늘 누구에게, 무슨 말을</b>" if session == "morning" else "<b>📞 고객별 포인트</b>"]
    H += [f"• <b>{n}</b>: {html.escape(r[k])}" for k, n in CLIENTS.items() if r.get(k)]
    if r.get("RISK"):
        H.append(f"⚠️ <i>{html.escape(r['RISK'])}</i>")
    H += [""] + body
    cal = calendar_lines(d)
    if cal:
        H += ["\n<b>🗓 일정 (KST)</b>"] + cal
    qa = desk_qa(m, now.date()) if session == "close" else None
    if qa:
        H += ["\n<b>🎓 Desk Q&amp;A</b>", f"<b>Q.</b> {html.escape(qa[0])}", f"<b>A.</b> {html.escape(qa[1])}"]
    if link:
        H += ["", f'👉 <a href="{html.escape(link)}#ficc">FICC 대시보드</a>']
    H.append(f"<i>engine: {html.escape(eng)}</i>")
    return {"session": session, "date": today, "generated": now.isoformat(timespec="minutes"), "title": title, "ready": True,
            "call": r["CALL"], "takeaways": r["tk"], "clients": {n: r[k] for k, n in CLIENTS.items() if r.get(k)}, "risk": r.get("RISK"),
            "qa": qa, "engine": eng, "metrics": m, "telegram_html": "\n".join(H), "_raw": d}


# ---------------------------------------------------------------------------
# 저장
# ---------------------------------------------------------------------------
def _read(name: str, default):
    try:
        return json.loads((DIR / name).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _write(name: str, obj, indent: int | None = 1) -> None:
    p = DIR / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=indent), encoding="utf-8")


def mark(date: str, session: str, state: str) -> None:
    st = _read("status.json", {})
    st.setdefault(date, {})[session] = state
    _write("status.json", {k: st[k] for k in sorted(st)[-60:]})


def series(d: dict) -> list[dict]:
    """대시보드 차트용 일별 시계열 (최근 1년)."""
    ds = sorted(d["ktb"].get("10") or {})[-260:]
    fl = {k: {r["date"]: r["foreign"] for r in v} for k, v in d["flows"].items()}
    old = {r["date"]: r for r in _read("series.json", [])}
    rows = []
    for x in ds:
        r = {"date": x, "kr": {k: s[x] for k, s in d["ktb"].items() if x in s}, "us": {k: s[x] for k, s in d["ust"].items() if x in s}}
        f = {k: s[x] for k, s in fl.items() if x in s} or (old.get(x) or {}).get("f")
        rows.append({**r, **({"f": f} if f else {})})
    return rows


def save(n: dict) -> None:
    raw = n.pop("_raw")
    _write(f"{n['date'][:4]}/{n['date']}_{n['session']}.json", n)
    row = {k: n.get(k) for k in ("date", "session", "title", "generated", "call", "takeaways")}
    idx = [r for r in _read("index.json", []) if (r["date"], r["session"]) != (n["date"], n["session"])] + [row]
    _write("index.json", sorted(idx, key=lambda r: r["generated"]))
    rows = series(raw)
    if len(rows) > 100:
        _write("series.json", rows, indent=None)


def load(date: str, session: str) -> dict | None:
    return _read(f"{date[:4]}/{date}_{session}.json", None)


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------
def _send(text: str, silent: bool = False) -> bool | None:
    """FICC 전용 대상에만 발송. 대상이 없으면 None."""
    chat = os.getenv("TELEGRAM_FICC_CHAT_ID", "").strip()
    if not chat:
        print("[ficc] TELEGRAM_FICC_CHAT_ID 미설정 — 발송하지 않고 저장만 함")
        return None
    os.environ["TELEGRAM_CHAT_ID"] = chat
    if tok := os.getenv("TELEGRAM_FICC_BOT_TOKEN", "").strip():
        os.environ["TELEGRAM_BOT_TOKEN"] = tok
    return T.send(text, silent=silent)


def run(session: str, wait: bool = False, send: bool = True, force: bool = False) -> int:
    from .cache import clear_all

    now = _now()
    today = now.strftime("%Y-%m-%d")
    if (done := (_read("status.json", {}).get(today) or {}).get(session)) and not force:
        print(f"[ficc] {today} {session} 이미 처리됨 ({done})")
        return 0
    if kr_holiday(now.date()) and not force:
        print("[ficc] 한국 휴장일 — 생략")
        mark(today, session, "skipped-holiday")
        return 0
    cfg = SESSIONS[session]
    target = now.replace(hour=cfg["time"][0], minute=cfg["time"][1], second=0, microsecond=0)

    def until(t: dt.datetime) -> None:
        if wait and (sec := (t - _now()).total_seconds()) > 0:
            print(f"[ficc] {t:%H:%M} 까지 {sec / 60:.0f}분 대기")
            time.sleep(sec)

    until(target - dt.timedelta(minutes=cfg["lead"]))
    for i in range(4 if wait else 1):  # 최종호가·선물 수급이 늦게 올라오는 날은 5분 간격으로 다시 확인
        n = build(session, link=T.pages_url() or None)
        if n["ready"] and (session == "morning" or n["metrics"].get("flow_dv01_eok") or i == 3):
            break
        print(f"[ficc] 데이터 대기 {i + 1}: kr={n['metrics']['kr_date']} us={n['metrics']['us_date']}")
        if wait and i < 3:
            clear_all()
            time.sleep(300)
    if not n["ready"]:
        print("[ficc] 오늘 데이터가 확인되지 않아 보내지 않음")
        return 1
    until(target)
    print(n["telegram_html"])
    ok = _send(n["telegram_html"]) if send else None
    save(n)
    if send:
        mark(today, session, "archived" if ok is None else "sent" if ok else "send-failed")
    return 0


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("which", choices=[*SESSIONS, "test"])
    ap.add_argument("--wait", action="store_true", help="정각까지 기다렸다 발송")
    ap.add_argument("--no-send", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if a.which == "test":
        return 0 if _send("✅ <b>FICC 데스크 노트</b> 연결 확인\n평일 08:30 FICC Morning · 18:15 FICC Close 가 올라옵니다.", silent=True) else 1
    return run(a.which, wait=a.wait, send=not a.no_send, force=a.force)


if __name__ == "__main__":
    sys.exit(main())
