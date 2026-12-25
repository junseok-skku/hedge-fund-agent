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

from . import ficc_card as CARD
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
- 문체: 한국어 데스크 메신저 톤, 짧고 쉽게. 처음 보는 사람도 이해할 말로 풀어 쓴다.
- '1,335원대', '5%선'처럼 데이터에 없는 뭉뚱그린 수준은 쓰지 않는다.
- 매수·매도 권유가 아니라 논의 거리로 쓴다. 데이터 출처나 작성 도구는 언급하지 않는다."""

TASK = """아래 DRAFT(계산된 수치)와 DATA 로 '{title}' 의 해석을 써라. 휴대폰에서 3초 안에 이해돼야 한다. 형식(정확히 지켜라, 각 항목 한 줄):
CALL: <{when} 채권·환율을 가장 잘 요약하는 한 문장. 30자 안팎, 마침표 없이 '~오름, ~보합' 처럼 짧게. 숫자와 bp 는 쓰지 말고 소폭·크게 같은 말로>
WHY: <무엇이 금리·환율을 움직였는지 한두 문장. 헤드라인에 나온 구체적인 사건·지표 이름을 넣고, 그것이 왜 금리를 그 방향으로 움직이는지 잇는다. 근거가 없으면 '뚜렷한 재료는 없었습니다'. 50~90자>
VIEW: <{view}. 한두 문장, 50~90자>
C1: <외국인 채권투자자에게 할 말. 아래 근거를 이 고객 입장에서 해석하고 질문이나 제안으로 끝낸다. 40~75자>
C2: <국내 보험·연기금에게 할 말. 같은 방식>
C3: <헤지펀드에게 할 말. 같은 방식>
C4: <수출입 기업에게 할 말. 같은 방식>

고객별 근거 (메시지에 숫자 그대로 따로 붙으므로, C1~C4 문장에서 숫자를 되풀이하지 말고 '그래서 무엇'을 말하라)
{reasons}

쓰는 법
- 쉬운 말이 먼저다. 예: '커브 스티프닝' 대신 '장기 금리가 더 올라 단기와 차이가 벌어짐'. 업계 용어는 전체에서 2개까지만, 쉬운 말 뒤 괄호로.
- 한 항목에 숫자는 최대 1개. 그림에 이미 있는 금리 수준은 다시 나열하지 않는다.
- C1~C4 는 고객에게 실제로 건넬 말이나 질문이다. '~점검', '~확인 필요' 같은 보고서 말투 대신 '~보셨나요', '~해볼 만합니다'처럼 말하듯 쓴다.
- 데이터나 헤드라인에 없는 사정(연말 북 클로징, 월말 수요 등)을 지어내지 않는다. '일정 있으세요?', '계획 있으신가요?' 처럼 내용 없는 질문만으로 끝내지 않는다.
- 과장하지 않는다. 0.2% 미만 환율·달러 변화는 '보합'이고, 1년 중 하위 9%는 '좁은 편'이지 '가장 좁은'이 아니다.
- 모든 항목은 존댓말(~습니다, ~세요)로 쓴다. CALL 만 짧은 명사형.
- DV01, 백분위, bp 나열, 괄호 안 증감 표기는 쓰지 않는다 (bp 는 꼭 필요할 때 1번).

DRAFT:
{draft}

DATA:
"""
CLIENTS = {"C1": "외국인", "C2": "보험·연기금", "C3": "헤지펀드", "C4": "수출입 기업"}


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


def auctions(days: int = 10) -> list[dict]:
    """앞으로 N일 국고채 입찰. 입찰 일정 사이트는 접속이 자주 끊겨, 받아 둔 일정을 저장해 두고 못 받은 달은 그것으로 채운다."""
    today = _now().date()
    got = R.ktb_auctions(28)
    months = {a["date"][:7] for a in got}
    # 받은 달은 새 일정으로 바꾸고, 나머지는 저장본 유지 (지난 일정은 버림)
    keep = [a for a in _read("auctions.json", []) if a["date"] >= today.isoformat() and a["date"][:7] not in months]
    rows = sorted(got + keep, key=lambda a: a["date"])
    if got:
        _write("auctions.json", rows)
    return [a for a in rows if a["date"] <= (today + dt.timedelta(days=days)).isoformat()]


def next_day_label() -> str:
    """마감 노트에서 다음 거래일을 부르는 말. 주말·휴장 앞에서는 '내일' 이 아니다."""
    return "다음 거래일" if kr_holiday(_now().date() + dt.timedelta(days=1)) else "내일"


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
    else:  # 모닝은 전일 마감 기준. 장중에 만들어도 당일 집계 중인 금리·수급이 섞이지 않게 한다
        ktb = {k: {x: v for x, v in s.items() if x < today} for k, s in ktb.items()}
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
            "ktb_auc": auctions(), "ust_auc": R.ust_auctions(),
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
        w3, w10 = fl["3"]["dv01_won"] / fl["10"]["dv01_won"], {r["date"]: r["foreign"] for r in d["flows"]["10"]}
        m["flow10"] = [(r["date"], round(r["foreign"] * w3 + w10[r["date"]])) for r in d["flows"]["3"] if r["date"] in w10][-10:]  # 10년물 환산 일별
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
def _josa_move(short: float, long: float, who: str) -> str:
    """단기·장기 금리 변화 → 쉬운 한 문장."""
    fl = 1.0
    if abs(short) < fl and abs(long) < fl:
        return f"{who} 금리는 거의 움직이지 않음"
    if short * long < 0 and long - short >= fl:
        return f"{who} 단기 금리는 내리고 장기 금리는 오름"
    if short * long < 0 and short - long >= fl:
        return f"{who} 단기 금리는 오르고 장기 금리는 내림"
    up = short + long > 0
    tail = "" if abs(long - short) < fl else ", 장기가 더 크게" if abs(long) > abs(short) else ", 단기가 더 크게"
    return f"{who} 금리 {'상승, 채권값 하락' if up else '하락, 채권값 상승'}{tail}"


def rule_text(d: dict, m: dict) -> dict:
    kr, us_, out = m["ktb"], m["ust"], {}
    if d["session"] == "morning" and "2" in us_ and "10" in us_:
        out["CALL"] = _josa_move(us_["2"]["chg"] or 0, us_["10"]["chg"] or 0, "밤사이 미국")
    elif "3" in kr and "10" in kr:
        out["CALL"] = _josa_move(kr["3"]["chg"] or 0, kr["10"]["chg"] or 0, "오늘 한국")
    if m.get("flow10"):
        vs = [v for _, v in m["flow10"]][::-1]  # 3년·10년 합산 기준 (만기별 연속일수와 다를 수 있어 규칙으로만 쓴다)
        n = next((i for i, v in enumerate(vs) if v * vs[0] <= 0), len(vs))
        st = f" {n}일 연속" if n >= 2 else ""
        big = len(vs) >= 5 and abs(vs[0]) >= max(abs(v) for v in vs)
        size = f" 규모는 10년물로 환산해 약 {abs(vs[0]) / 1e4:.1f}만 계약{f', 최근 {len(vs)}일 중 가장 큽니다' if big else '입니다'}."
        d3, d10 = (int(m["flow"][k]["d1"]) for k in ("3", "10"))
        side = lambda v: f"{abs(v):,}계약 {'순매수' if v > 0 else '순매도'}"  # noqa: E731
        flat = (f"외국인은 3년 선물 {side(d3)}, 10년 선물 {side(d10)}로 " + ("방향이 엇갈렸습니다." if d3 * d10 < 0 else "규모가 작았습니다.")
                + " 합치면 금리에 주는 영향은 거의 없습니다.")
        out["WHO"] = (flat if abs(vs[0]) < 1000
                      else f"외국인이 국채선물을{st} 샀습니다.{size} 금리에는 하락 압력입니다." if vs[0] > 0 else f"외국인이 국채선물을{st} 팔았습니다.{size} 금리에는 상승 압력입니다.")
    if ra := m.get("readacross"):
        us_mv, kr_mv = ra["us10_bp"], ra["implied_bp"]
        out["VIEW"] = ("한국 마감 뒤 미국 10년 금리가 거의 움직이지 않아, 해외발 영향은 작아 보입니다." if abs(kr_mv) < 0.3 else
                       f"한국 마감 뒤 미국 10년 금리가 {abs(us_mv):.1f}bp {'올랐' if us_mv > 0 else '내렸'}습니다. 평소 민감도로는 국고 10년에 {abs(kr_mv):.1f}bp 안팎의 {'상승' if kr_mv > 0 else '하락'} 요인입니다.")
    elif d["session"] == "close" and m.get("kr_3s10s"):
        c = m["kr_3s10s"]["chg"] or 0
        out["VIEW"] = (f"3년과 10년의 금리 차이가 {abs(c):.1f}bp {'벌어졌' if c > 0 else '좁혀졌'}습니다. {next_day_label().replace('거래일', '거래일에')}도 이어지는지가 먼저 볼 지점입니다." if abs(c) >= 0.5
                       else f"3년과 10년의 금리 차이는 거의 그대로입니다. 그 사이 미국 금리가 {next_day_label()} 방향을 정할 가능성이 큽니다.")
    h = m.get("hedge") or {}
    if "3" in h:
        v = h["3"]["usd_vs_ust_bp"]
        out["C1"] = (f"환헤지해도 미국 국채보다 {abs(v)}bp 더 받는데, 국고채 보고 계신가요?" if v > 0
                     else f"환헤지하면 미국 국채보다 {abs(v)}bp 덜 받는데, 그래도 한국을 보시는 이유가 있나요?")
    if "10" in h:
        v = h["10"]["krw_vs_ktb_bp"]
        out["C2"] = (f"미국 10년이 환헤지 후에도 국고채보다 {v}bp 높은데, 해외채 여력 있으세요?" if v > 0
                     else f"환헤지 비용을 빼면 국고 10년이 {abs(v)}bp 유리합니다. 국내 장기물 어떠세요?")
    if m.get("kr_3s10s"):
        s = m["kr_3s10s"]
        p = s.get("pct1y")
        out["C3"] = ("장단기 금리 차이가 1년 중 좁은 편인데, 벌어지는 쪽 보시나요?" if p is not None and p <= 25
                     else "장단기 금리 차이가 1년 중 넓은 편인데, 좁혀지는 쪽 보시나요?" if p is not None and p >= 75
                     else "장단기 금리 차이는 1년 평균 근처입니다. 방향 어떻게 보시나요?")
    k = m["fx"].get("KRW=X")
    if k:
        out["C4"] = ("환율이 올랐습니다. 받으실 달러 일부를 나눠 파는 건 어떠세요?" if k["chg_pct"] >= 0.3
                     else "환율이 내렸습니다. 결제하실 달러를 일부 미리 확보하시겠어요?" if k["chg_pct"] <= -0.3
                     else "환율은 큰 변화가 없습니다. 이번 주 달러 결제 일정 있으세요?")
    return out


def client_reasons(m: dict) -> dict:
    """고객별 근거 한 줄. 계산값만 쓰므로 LLM 을 거치지 않는다."""
    kr, us_, h, out = m["ktb"], m["ust"], m.get("hedge") or {}, {}
    if "3" in h:
        out["C1"] = f"국고 3년 환헤지 후 {h['3']['usd_view']:.2f}%, 미국 3년 {us_['3']['y']:.2f}%"
    if "10" in h:
        out["C2"] = f"미국 10년 환헤지 후 {h['10']['krw_view']:.2f}%, 국고 10년 {kr['10']['y']:.2f}%"
    if s := m.get("kr_3s10s"):
        out["C3"] = f"국고 3년과 10년 차이 {s['bp']:.1f}bp ({bp(s['chg'])}){_pct1y(s)}"
    if k := m["fx"].get("KRW=X"):
        dx = m["fx"].get("DX-Y.NYB")
        out["C4"] = f"원/달러 {k['last']:,.0f}원 ({_chg(k['chg_pct'])})" + (f", 달러지수 {dx['last']:.1f} ({_chg(dx['chg_pct'])})" if dx else "")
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
    # '3년 만에 최고' 같은 표현은 만기 표기와 헷갈려 숫자 대조에서 빠지므로 원문에 같은 기간이 있는지 따로 본다
    for n in re.findall(r"(\d+)\s*(?:년|개월)\s*만", text):
        en = {"1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "10": "ten"}.get(n, n)
        if not re.search(rf"(?<!\d){n}\s*(?:년|개월)\s*(?:여\s*)?(?:만|來|래)|(?<!\d)(?:{n}|{en})[- ](?:year|month)", source, re.I):
            return False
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
    out: dict = {}
    for line in (txt or "").splitlines():
        s = line.replace("**", "").strip().lstrip("-• ").strip()
        if mt := re.match(r"(CALL|WHY|VIEW|C[1-4])\s*:\s*(.+)", s):
            out[mt[1]] = mt[2].strip().strip("\"“”")
    return out


MAX_LEN = {"CALL": 48, "WHY": 110, "VIEW": 110}  # 나머지는 90자. 넘으면 규칙 문장으로 대체


def readable(key: str, text: str) -> bool:
    """짧고 숫자가 적은 문장만 통과 (휴대폰 가독성 기준)."""
    return len(text) <= MAX_LEN.get(key, 90) and len(_vals(text)) <= (0 if key == "CALL" else 2)


def interpret(d: dict, m: dict, title: str, body: list[str]) -> tuple[dict, str]:
    rule = rule_text(d, m)
    plain = html.unescape(re.sub(r"<[^>]+>", "", "\n".join([*rule.values(), *body])))
    payload = {"metrics": {k: v for k, v in m.items() if k != "flow10"}, "headlines": d["news"][:22]}
    with use_system(FICC_SYSTEM):
        am = d["session"] == "morning"
        why = "\n".join(f"{k} {CLIENTS[k]}: {v}" for k, v in client_reasons(m).items())
        txt, eng = call_llm(TASK.format(title=title, when="밤사이" if am else "오늘", draft=plain, reasons=why, view=(
            "밤사이 움직임이 오늘 한국 국채시장에 주는 의미와, 장중 먼저 볼 것 하나" if am else f"오늘 움직임에서 읽을 점과, {next_day_label()} 먼저 볼 것 하나")), payload)
    got, src, bad, res = parse(txt), plain + "\n" + "\n".join(d["news"][:22]), 0, {}
    for k in ("CALL", "WHY", "WHO", "VIEW", *CLIENTS):
        t = got.get(k)
        if t and verified(t, src) and readable(k, t):
            res[k] = t
        else:
            if t:
                bad += 1
                log.warning("문장 제외 %s: %s", k, t)
            if rule.get(k):
                res[k] = rule[k]
    res.setdefault("CALL", "금리 데이터 일부 지연")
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
def card(session: str, m: dict, headline: str, now: dt.datetime) -> dict:
    """요약 카드에 넣을 값. 타일 4개, 그림 2개로 고정."""
    kr, us_, fx = m["ktb"], m["ust"], m["fx"]
    close = session == "close"

    def rate(name: str, t: dict, k: str, nd: int) -> dict | None:
        if k not in t:
            return None
        c = round(t[k]["chg"] or 0, 1)
        return {"name": name, "value": f"{t[k]['y']:.{nd}f}%", "chg": f"{abs(c):.1f}bp" if c else "변화 없음", "dir": c}

    def px(name: str, k: str, fmt: str) -> dict | None:
        if k not in fx:
            return None
        c = round(fx[k]["chg_pct"], 1)
        return {"name": name, "value": fmt.format(fx[k]["last"]), "chg": f"{abs(c):.1f}%" if c else "변화 없음", "dir": c}

    won = px("원/달러", "KRW=X", "{:,.0f}원")
    tiles = ([rate("한국 국채 3년", kr, "3", 3), rate("한국 국채 10년", kr, "10", 3), rate("미국 국채 10년 (어젯밤)", us_, "10", 2), won] if close
             else [rate("미국 국채 10년", us_, "10", 2), rate("한국 국채 10년 (어제)", kr, "10", 3), won, px("국제유가 WTI", "CL=F", "${:,.1f}")])
    t, ks, who = (kr, ("3", "5", "10", "30"), "한국 국채, 오늘") if close else (us_, ("2", "5", "10", "30"), "미국 국채, 어젯밤")
    out = {"label": "FICC " + ("마감" if close else "모닝"), "date": f"{now.month}/{now.day} ({WD[now.weekday()]})", "headline": headline, "tiles": [x for x in tiles if x],
           "moves": {"title": f"만기별 금리 변화 ({who})", "sub": "단위 bp(0.01%p). 위로 오르면 채권값은 하락", "items": [(f"{k}년", round(t[k]["chg"] or 0, 1) + 0.0) for k in ks if k in t]}}
    if m.get("flow10"):
        out["flow"] = {"title": "외국인은 한국 국채선물을 샀나, 팔았나", "sub": f"하루 순매수, 만 계약 (10년물로 환산). {_md(m['kr_date'])} 기준",
                       "items": [(_md(x), round(v / 1e4, 1) + 0.0) for x, v in m["flow10"]]}
    return out


def next_events(d: dict, n: int = 3) -> list[str]:
    """가까운 일정 n개 (날짜순)."""
    today = _now().date()
    c = [(a["date"], f"{_md(a['date'])} 한국 국고채 {a['tenor']} 입찰") for a in d["ktb_auc"]]
    c += [(a["date"], f"{_md(a['date'])} 미국 국채 {a['term']} 입찰") for a in d["ust_auc"]["upcoming"] if a["date"] >= today.isoformat()]
    c += [(e["kst"][:10], f"{e['time']} {e['title']}") for e in d["events"] if e.get("impact") == "High"]
    for name, ds in MEETINGS.items():
        c += [(x, f"{_md(x)} {name} 금리 결정") for x in ds if x >= today.isoformat()][:1]
    return [x for _, x in sorted(c)[:n]]


def message(session: str, r: dict, why: dict, qa: tuple | None, events: list[str], link: str) -> str:
    """텔레그램 글. 사진 설명 한도(1,024자)를 넘으면 일정, 면접 답 순으로 줄여 한 메시지로 유지한다."""
    e = html.escape
    names = (("WHY", "왜 움직였나"), ("WHO", "누가 사고팔았나"), ("VIEW", "오늘 국고채는" if session == "morning" else f"{next_day_label()} 볼 것"))
    top = "\n\n".join(f"<b>{n}</b>\n{e(r[k])}" for k, n in names if r.get(k))
    cl = "\n\n".join(f"<b>{n}</b>  “{e(r[k])}”" + (f"\n<i>근거: {e(why[k])}</i>" if why.get(k) else "") for k, n in CLIENTS.items() if r.get(k))
    for n_ev, ans in ((3, True), (1, True), (1, False), (0, False)):
        H = [top, f"📞 <b>오늘 고객에게 할 말</b>\n\n{cl}"]
        if qa:
            H.append(f"🎓 <b>면접 질문</b>  {e(qa[0])}" + (f"\n<tg-spoiler>{e(qa[1])}</tg-spoiler>" if ans else "\n답은 아래 노트에 있습니다."))
        if events and n_ev:
            H.append("🗓 <b>다음 일정</b>\n" + "\n".join(e(x) for x in events[:n_ev]))
        if link:
            H.append(f'<a href="{e(link)}">FICC 노트 전체 보기</a>')
        out = "\n\n".join(H)
        if len(html.unescape(re.sub(r"<[^>]+>", "", out))) <= 980:
            break
    return out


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
    r["CALL"] = r["CALL"].rstrip(". ")
    why = client_reasons(m)
    qa = desk_qa(m, now.date()) if session == "close" else None
    text = message(session, r, why, qa, next_events(d), f"{link}#ficc/{today}/{session}" if link else "")
    cal = calendar_lines(d)
    detail = "\n".join(body + (["\n<b>🗓 일정 (KST)</b>"] + cal if cal else []))
    return {"session": session, "date": today, "generated": now.isoformat(timespec="minutes"), "title": title, "ready": True,
            "call": r["CALL"], "takeaways": [r[k] for k in ("WHY", "WHO", "VIEW") if r.get(k)], "clients": {n: r[k] for k, n in CLIENTS.items() if r.get(k)},
            "reasons": {n: why[k] for k, n in CLIENTS.items() if why.get(k)},
            "qa": qa, "engine": eng, "metrics": m, "card": card(session, m, r["CALL"], now), "detail": detail, "telegram_html": text, "_raw": d}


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
def _send(text: str, silent: bool = False, photo: bytes | None = None) -> bool | None:
    """FICC 전용 대상에만 발송. 대상이 없으면 None."""
    chat = os.getenv("TELEGRAM_FICC_CHAT_ID", "").strip()
    if not chat:
        print("[ficc] TELEGRAM_FICC_CHAT_ID 미설정 — 발송하지 않고 저장만 함")
        return None
    os.environ["TELEGRAM_CHAT_ID"] = chat
    if tok := os.getenv("TELEGRAM_FICC_BOT_TOKEN", "").strip():
        os.environ["TELEGRAM_BOT_TOKEN"] = tok
    return T.send_photo(photo, text, silent=silent) if photo else T.send(text, silent=silent)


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
    img = CARD.render(n["card"])
    print(f"[ficc] 카드 {len(img) // 1024}KB" if img else "[ficc] 카드 없음 — 글만 발송")
    text = n["telegram_html"] if img else f"<b>{html.escape(n['title'])}</b>\n<b>{html.escape(n['call'])}</b>\n\n" + n["telegram_html"]
    ok = _send(text, photo=img) if send else None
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
