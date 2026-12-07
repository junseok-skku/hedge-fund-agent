"""Flow attribution 엔진 — agency S&T 데스크 관점의 '이 움직임은 누가 만들었나?'

원칙
- 미국: 투자자별 실시간 수급이 공개되지 않으므로 '프록시'로 추정한다
  (거래량 배수, 종가 위치(CLV), 베타 조정 잔차, FINRA 공매도 잔고(월2회), 옵션 P/C).
  → 결과는 '추정'이며 근거(evidence)를 반드시 함께 보여준다.
- 한국: KRX 가 투자자별 순매수와 공매도 잔고를 공개 → 실제 데이터 기반으로 분류.
"""
from __future__ import annotations

import pandas as pd

from .technicals import _f


def _fmt(x, nd=1, suf=""):
    return "n/a" if x is None else f"{x:+.{nd}f}{suf}" if suf in ("%", "σ") else f"{x:.{nd}f}{suf}"


# ---------------------------------------------------------------------------
# US
# ---------------------------------------------------------------------------
def attribute_us(sym: str, tech: dict, beta: dict, fnd: dict, opt: dict) -> dict:
    if not tech:
        return {"label": "데이터 부족", "scores": {}, "evidence": []}

    chg = tech.get("chg_pct") or 0
    up = chg > 0
    vr = tech.get("vol_ratio") or 1
    clv = tech.get("clv") or 0
    rz = beta.get("residual_z")
    resid = beta.get("residual_pct")
    si = fnd.get("short_pct_float")
    dtc = fnd.get("short_ratio_days")
    si_chg = fnd.get("short_chg_pct")
    gap, intra = tech.get("gap_pct") or 0, tech.get("intraday_pct") or 0
    mv_atr = tech.get("move_in_atr")

    ev: list[str] = []
    s = {"short_covering": 0.0, "long_inflow": 0.0, "beta_macro": 0.0,
         "options_flow": 0.0, "technical": 0.0, "distribution": 0.0, "event_gap": 0.0}

    # --- 이벤트 갭: 시가에 대부분 반영되고 장중 추가 진행이 없으면 뉴스/실적 repricing
    atr_pct = tech.get("atr_pct") or 2
    if abs(gap) >= max(1.5, atr_pct * 0.75) and abs(intra) < abs(gap) * 0.3:
        s["event_gap"] += 2.0

    # --- 거래 강도
    ev.append(f"거래량 20일 평균 대비 {vr:.2f}x, 당일 {chg:+.2f}% ({_fmt(mv_atr, 1)} ATR)")
    ev.append(f"종가 위치(CLV) {clv:+.2f} (갭 {gap:+.2f}% / 장중 {intra:+.2f}%)")

    # --- 베타 vs idiosyncratic
    if beta:
        ev.append(
            f"벤치 {beta.get('bench_ret_pct', 0):+.2f}% × β {beta.get('beta', 1):.2f} = 기대 {beta.get('expected_pct', 0):+.2f}%, "
            f"잔차 {resid:+.2f}% ({_fmt(rz, 1, 'σ')})"
        )
        if rz is not None and abs(rz) < 1 and abs(beta.get("bench_ret_pct") or 0) > 0.5:
            s["beta_macro"] += 2.5
        elif rz is not None and abs(rz) < 1:
            s["beta_macro"] += 1.0

    # --- Real money / HF long 유입 프록시: 높은 거래량 + 고가권 마감 + 양의 잔차
    if up:
        if vr >= 1.5:
            s["long_inflow"] += 1.5
        if clv >= 0.5:
            s["long_inflow"] += 1.0
        if rz is not None and rz >= 1:
            s["long_inflow"] += 1.0
        if intra > 0 and abs(gap) < abs(intra):
            s["long_inflow"] += 0.5  # 갭이 아니라 장중에 쌓아올린 상승 → 지속적 매수 (VWAP/MOC)
    else:
        if vr >= 1.5 and clv <= -0.5:
            s["distribution"] += 2.0
        if rz is not None and rz <= -1:
            s["distribution"] += 1.0
    if up and gap > 1 and intra < 0 and clv < 0:
        s["distribution"] += 1.5
        ev.append("갭상승 후 장중 밀림 → 강세 구간에 물량 출회 (supply into strength)")

    # --- Short covering
    if si is not None:
        ev.append(
            f"공매도 잔고 float 대비 {si:.1f}%, days-to-cover {dtc if dtc is not None else 'n/a'}, "
            f"전월 대비 {_fmt(si_chg, 1, '%')} (FINRA, 약 2주 lag)"
        )
        if up:
            if si >= 10:
                s["short_covering"] += 2.0
            elif si >= 5:
                s["short_covering"] += 1.0
            if dtc and dtc >= 4:
                s["short_covering"] += 0.5
            if si_chg is not None and si_chg <= -5:
                s["short_covering"] += 1.0  # 이미 커버링이 진행 중
            if vr >= 2 and (rz or 0) >= 1.5 and si >= 5:
                s["short_covering"] += 1.0  # 대량거래 + 급등 = squeeze 패턴
            if (rz or 0) < 1 and (mv_atr or 0) < 1:
                s["short_covering"] *= 0.5  # 의미있는 고유 상승이 없으면 숏커버 해석 약화
        elif si_chg is not None and si_chg >= 10:
            s["distribution"] += 0.5
            ev.append("공매도 잔고 증가 추세 → 신규 숏 빌드")

    # --- 옵션 (콜 매수 주도 / 감마)
    if opt:
        ev.append(
            f"옵션({opt.get('expiry')}) P/C 거래량 {_fmt(opt.get('pc_volume'), 2)}, "
            f"P/C OI {_fmt(opt.get('pc_oi'), 2)}, 콜 거래량/OI {_fmt(opt.get('call_vol_to_oi'), 2)}"
        )
        if up and (opt.get("call_vol_to_oi") or 0) >= 1 and (opt.get("pc_volume") or 9) <= 0.6:
            s["options_flow"] += 2.0
        elif up and (opt.get("pc_volume") or 9) <= 0.5:
            s["options_flow"] += 1.0

    # --- 기술적
    if tech.get("breakout_20d") or tech.get("breakdown_20d"):
        s["technical"] += 1.5
    r = tech.get("rsi14")
    if r is not None and (r >= 70 or r <= 30):
        s["technical"] += 0.5
    if tech.get("tags"):
        ev.append("기술적: " + ", ".join(tech["tags"]))

    labels = {
        "short_covering": "숏커버링 주도 가능성",
        "long_inflow": "기관/HF 롱 매수 유입 추정",
        "beta_macro": "베타/매크로 동반 움직임",
        "options_flow": "콜옵션 수요(감마) 주도",
        "technical": "기술적 레벨 돌파/이탈",
        "distribution": "분산(매도) 물량 출회",
        "event_gap": "뉴스/이벤트 갭 (시가 repricing, 장중 추가 flow 약함)",
    }
    best = max(s, key=s.get)
    conf = s[best]
    if conf < 1.5:
        label = "뚜렷한 플로우 시그널 없음 (low conviction)"
    else:
        label = labels[best]
    second = sorted(s.items(), key=lambda kv: -kv[1])[1]
    if second[1] >= 1.5 and conf >= 1.5:
        label += f" + {labels[second[0]]}"

    return {
        "label": label,
        "confidence": "high" if conf >= 3.5 else "medium" if conf >= 2 else "low",
        "scores": {k: round(v, 2) for k, v in s.items()},
        "evidence": ev,
        "data_note": "미국 수급은 비공개 → 거래량·CLV·잔차·공매도 잔고·옵션 프록시 기반 추정",
    }


# ---------------------------------------------------------------------------
# Korea
# ---------------------------------------------------------------------------
FOREIGN_COLS = ["외국인", "기타외국인"]
INST_COLS = ["금융투자", "보험", "투신", "사모", "은행", "기타금융", "연기금"]


def _sum(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    cols = [c for c in cols if c in df.columns]
    return df[cols].sum(axis=1) if cols else pd.Series(0, index=df.index)


def attribute_kr(code: str, tech: dict, flows: pd.DataFrame | None, short: pd.DataFrame | None,
                 px: pd.DataFrame | None) -> dict:
    if not tech:
        return {"label": "데이터 부족", "scores": {}, "evidence": []}
    chg = tech.get("chg_pct") or 0
    up = chg > 0
    ev: list[str] = [
        f"당일 {chg:+.2f}%, 거래량 20일 평균 대비 {(tech.get('vol_ratio') or 0):.2f}x, CLV {(tech.get('clv') or 0):+.2f}"
    ]
    s = {"foreign_short_cover": 0.0, "foreign_long": 0.0, "program_arb": 0.0,
         "domestic_inst": 0.0, "retail": 0.0, "foreign_selling": 0.0, "new_short": 0.0, "technical": 0.0}
    flow_out: dict = {}

    tv = None  # 당일 거래대금 (원)
    if px is not None and len(px):
        tv = float(px["Close"].iloc[-1] * px["Volume"].iloc[-1])

    if flows is not None and len(flows):
        f1 = flows.iloc[-1]
        last5 = flows.tail(5)
        fr1, fr5 = _sum(flows.tail(1), FOREIGN_COLS).sum(), _sum(last5, FOREIGN_COLS).sum()
        inst1 = _sum(flows.tail(1), INST_COLS).sum()
        fin1 = f1.get("금융투자", 0)
        pen1, tru1, pef1 = f1.get("연기금", 0), f1.get("투신", 0), f1.get("사모", 0)
        ret1 = f1.get("개인", 0)
        eok = lambda x: x / 1e8  # noqa: E731
        flow_out = {
            "asof": str(pd.Timestamp(flows.index[-1]).date()),
            "foreign_1d_eok": _f(eok(fr1)), "foreign_5d_eok": _f(eok(fr5)),
            "inst_1d_eok": _f(eok(inst1)), "fin_invest_1d_eok": _f(eok(fin1)),
            "pension_1d_eok": _f(eok(pen1)), "trust_1d_eok": _f(eok(tru1)), "pef_1d_eok": _f(eok(pef1)),
            "retail_1d_eok": _f(eok(ret1)),
            "foreign_streak": int(_streak(_sum(flows, FOREIGN_COLS))),
        }
        ev.append(
            f"순매수(억) — 외국인 {eok(fr1):+,.0f} (5일 {eok(fr5):+,.0f}, 연속 {flow_out['foreign_streak']:+d}일), "
            f"기관 {eok(inst1):+,.0f} [금투 {eok(fin1):+,.0f} / 연기금 {eok(pen1):+,.0f} / 투신 {eok(tru1):+,.0f} / 사모 {eok(pef1):+,.0f}], "
            f"개인 {eok(ret1):+,.0f}"
        )
        share = abs(fr1) / tv if tv else None
        if share is not None:
            ev.append(f"외국인 순매수 / 거래대금 = {share*100:.1f}%")
        big = lambda x: tv and abs(x) / tv >= 0.03  # 거래대금의 3% 이상 → 의미있는 순매수  # noqa: E731

        players = {"외국인": fr1, "금융투자": fin1, "연기금+투신": pen1 + tru1, "개인": ret1}
        dom = max(players, key=lambda k: players[k] if up else -players[k])
        if up:
            if fr1 > 0 and big(fr1):
                s["foreign_long"] += 2.0
            if fr5 > 0 and flow_out["foreign_streak"] >= 3:
                s["foreign_long"] += 1.0
            if dom == "금융투자" and big(fin1):
                s["program_arb"] += 2.0
            if dom == "연기금+투신" and big(pen1 + tru1):
                s["domestic_inst"] += 2.0
            if dom == "개인" and big(ret1):
                s["retail"] += 2.0
        else:
            if fr1 < 0 and big(fr1):
                s["foreign_selling"] += 2.0
            if dom == "금융투자" and big(fin1):
                s["program_arb"] += 1.5
        ev.append(f"당일 주도 주체: {dom}")

    if short is not None and len(short):
        bal = short["잔고수량"].replace(0, pd.NA).dropna() if "잔고수량" in short else pd.Series(dtype=float)
        if len(bal) >= 6:
            bchg5 = (bal.iloc[-1] / bal.iloc[-6] - 1) * 100
            flow_out["short_bal_chg_5d_pct"] = _f(bchg5)
            flow_out["short_bal_asof"] = str(pd.Timestamp(bal.index[-1]).date())
            ev.append(f"공매도 잔고 5영업일 변화 {bchg5:+.1f}% (기준일 {flow_out['short_bal_asof']}, T+2 공시)")
            if up and bchg5 <= -3:
                s["foreign_short_cover"] += 2.0 + (1.0 if bchg5 <= -10 else 0)
                if (flow_out.get("foreign_1d_eok") or 0) > 0:
                    s["foreign_short_cover"] += 1.0  # 공매도 대부분 외국인 → 외인 순매수 + 잔고 감소 = 숏커버
            if not up and bchg5 >= 5:
                s["new_short"] += 2.0
        if px is not None and "거래량" in short and len(px):
            sv = short["거래량"].iloc[-1]
            vol = px["Volume"].iloc[-1]
            if vol:
                ratio = sv / vol * 100
                flow_out["short_vol_ratio_pct"] = _f(ratio)
                ev.append(f"당일 공매도 거래 비중 {ratio:.1f}%")
                if not up and ratio >= 10:
                    s["new_short"] += 1.0

    if tech.get("breakout_20d") or tech.get("breakdown_20d"):
        s["technical"] += 1.5
    if tech.get("tags"):
        ev.append("기술적: " + ", ".join(tech["tags"]))

    labels = {
        "foreign_short_cover": "외국인 숏커버링",
        "foreign_long": "외국인 롱 유입 (HF/롱온리)",
        "program_arb": "금융투자(프로그램/차익·헤지) 주도",
        "domestic_inst": "국내 기관(연기금/투신) 매수",
        "retail": "개인 주도 (추격 매수)",
        "foreign_selling": "외국인 매도 주도",
        "new_short": "신규 공매도 빌드",
        "technical": "기술적 레벨 돌파/이탈",
    }
    best = max(s, key=s.get)
    conf = s[best]
    label = labels[best] if conf >= 1.5 else "뚜렷한 플로우 시그널 없음"
    second = sorted(s.items(), key=lambda kv: -kv[1])[1]
    if second[1] >= 1.5 and conf >= 1.5:
        label += f" + {labels[second[0]]}"
    if flows is None:
        ev.append("⚠ 투자자별 수급/공매도 데이터 미수집 (KRX_ID/KRX_PW 설정 필요)")
    return {
        "label": label,
        "confidence": "high" if conf >= 3.5 else "medium" if conf >= 2 else "low",
        "scores": {k: round(v, 2) for k, v in s.items()},
        "evidence": ev,
        "flows": flow_out,
    }


def _streak(series: pd.Series) -> int:
    """마지막부터 같은 부호가 연속된 일수 (+면 순매수 연속, -면 순매도 연속)."""
    n, sign = 0, 0
    for v in reversed(series.tolist()):
        sg = 1 if v > 0 else -1 if v < 0 else 0
        if sg == 0 or (sign and sg != sign):
            break
        sign, n = sg, n + 1
    return n * sign
