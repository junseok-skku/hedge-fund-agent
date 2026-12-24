"""한국 공매도 해석.

핵심 구분
- 거래(당일 새로 나온 숏)와 잔고(아직 안 갚은 숏)는 다르다. 방향 판단은 잔고 변화로 한다.
- 잔고 변화와 주가는 반드시 같은 구간(잔고 기준일까지 5거래일)으로 맞춘다.
- 추정 환매수 = 구간 공매도 수량 - 잔고 증감. 공시 대상이 아닌 소액 잔고와 당일 되갚은 물량이 섞이므로 '추정'.
"""
from __future__ import annotations

import pandas as pd

QUAD = {"fresh": "신규 숏", "cover": "숏커버", "against": "상승에 맞선 숏", "profit": "숏 차익실현", "flat": "중립"}
MIN_MCAP, MIN_ADV = 3e11, 3e9     # 시총 3천억, 20일 평균 거래대금 30억 이상만 순위에 넣는다
BAL_PP, PX_PCT = 0.10, 2.0        # 잔고 0.10%p, 주가 2% 미만의 변화는 중립


def quadrant(px: float, bal_pp: float) -> str:
    if abs(px) < PX_PCT or abs(bal_pp) < BAL_PP:
        return "flat"
    return ("against" if bal_pp > 0 else "cover") if px > 0 else ("fresh" if bal_pp > 0 else "profit")


def stock_metrics(trades: dict[str, pd.DataFrame], b1: pd.DataFrame, b0: pd.DataFrame,
                  bal_date: str, base_date: str, close: pd.Series) -> pd.DataFrame:
    """전종목 지표. trades = {거래일: 표} (오래된 날 → 최신), b1/b0 = 잔고 기준일 / 5거래일 전 표."""
    days = sorted(trades)
    cat = pd.concat([trades[d].assign(d=d) for d in days])
    g = cat.groupby(level=0)
    s20 = g[["sq", "q", "sv", "v", "ex"]].sum()
    last = trades[days[-1]]
    win = cat[(cat["d"] > base_date) & (cat["d"] <= bal_date)].groupby(level=0)[["sq", "q"]].sum()

    df = b1.join(b0[["bq", "shr", "mc"]], rsuffix="0", how="inner")
    df = df[(df["shr"] > 0) & (df["shr0"] > 0) & (df["mc0"] > 0)]
    df = df[(df["shr"] / df["shr0"] - 1).abs() < 0.05]  # 분할·증자로 주식 수가 바뀐 종목은 비교 불가
    df = df.join(s20, how="inner").join(last[["sv", "v"]].rename(columns={"sv": "sv1", "v": "v1"})) \
           .join(win.rename(columns={"sq": "wsq", "q": "wq"})).join(close.rename("close"))
    n = len(days)
    out = pd.DataFrame(index=df.index)
    out["name"] = df["name"]
    out["mcap"] = df["mc"]
    out["adv"] = df["v"] / n
    out["share"] = (df["sv1"] / df["v1"] * 100).where(df["v1"] > 0)
    out["share20"] = (df["sv"] / df["v"] * 100).where(df["v"] > 0)
    out["ex20"] = (df["ex"] / df["sv"] * 100).where(df["sv"] > 0)
    out["bal"] = df["bq"] / df["shr"] * 100
    out["dbal"] = out["bal"] - df["bq0"] / df["shr0"] * 100
    out["dbal_won"] = (df["bq"] - df["bq0"]) * df["mc"] / df["shr"]
    out["px5"] = ((df["mc"] / df["shr"]) / (df["mc0"] / df["shr0"]) - 1) * 100
    out["dtc"] = (df["bq"] / (df["q"] / n)).where(df["q"] > 0)
    out["cover_share"] = ((df["wsq"] - (df["bq"] - df["bq0"])).clip(lower=0) / df["wq"] * 100).where(df["wq"] > 0)
    out["entry"] = (df["sv"] / df["sq"]).where(df["sq"] > 0)
    out["close"] = df["close"]
    out["short_pl"] = -(out["close"] / out["entry"] - 1) * 100  # 숏 입장 손익 (+ 이익)
    out["liquid"] = (out["mcap"] >= MIN_MCAP) & (out["adv"] >= MIN_ADV)
    out["quad"] = [quadrant(p, b) for p, b in zip(out["px5"], out["dbal"])]
    return out


def tables(m: pd.DataFrame, n: int = 10) -> dict[str, list[str]]:
    """표별 종목 코드."""
    q = m[m["liquid"]]
    return {
        "fresh": q[q["quad"] == "fresh"].sort_values("dbal", ascending=False).index[:n].tolist(),
        "cover": q[q["quad"] == "cover"].sort_values("dbal").index[:n].tolist(),
        "squeeze": q[(q["bal"] >= 2) & (q["dtc"] >= 3) & (q["short_pl"] <= -3)].sort_values("short_pl").index[:n].tolist(),
        "top": q.sort_values("bal", ascending=False).index[:n].tolist(),
    }


def _eok(won: float, sign: bool = False) -> str:
    e = won / 1e8
    s = "+" if sign and e > 0 else ""
    return f"{s}{e / 1e4:,.2f}조원" if abs(e) >= 1e4 else f"{s}{e:,.0f}억원"


def _pctile(vals: list[float]) -> float:
    return sum(v <= vals[-1] for v in vals) / len(vals) * 100


def market_read(mkt: str, rows: list[dict], net5: float | None) -> list[str]:
    """시장 한 곳의 데스크 코멘트. rows = 일별 이력(오래된 날 → 최신)."""
    t = [r for r in rows if r.get("sv") and r.get("tv")]
    if len(t) < 21:
        return []
    r = t[-1]
    sh = [x["sv"] / x["tv"] * 100 for x in t]
    avg = sum(sh[-21:-1]) / 20
    p = _pctile(sh)
    tone = "평소보다 숏이 많이 나온 날" if p >= 80 else "평소보다 숏이 뜸한 날" if p <= 20 else "평소 범위"
    out = [f"**{mkt} 숏 거래**: {r['d'][5:]} {_eok(r['sv'])}, 거래대금의 {sh[-1]:.1f}% (직전 20일 평균 {avg:.1f}%, "
           f"최근 {len(sh)}일 중 하위 {p:.0f}% 위치). {tone}."]
    if r.get("f") is not None:
        fs, ins = r["f"] / r["sv"] * 100, r["i"] / r["sv"] * 100
        prev = [x for x in t[-21:-1] if x.get("f") is not None]
        fa = sum(x["f"] for x in prev) / sum(x["sv"] for x in prev) * 100
        d = fs - fa
        who = ("외국인 비중이 평균보다 낮고 기관 쪽이 커졌다. 기관 숏에는 시장조성·ETF 헤지가 섞여 방향성 신호로는 약하다." if d <= -7
               else "외국인 비중이 평균보다 높다. 방향성 숏과 롱숏 자금의 영향이 큰 날로 볼 수 있다." if d >= 7
               else "주체 구성은 평소와 비슷하다.")
        out.append(f"**{mkt} 주체**: 외국인 {fs:.0f}% (20일 평균 {fa:.0f}%), 기관 {ins:.0f}%. {who}")
    b = [x for x in t if x.get("ba") and x.get("mc")]
    if len(b) >= 6 and net5 is not None:
        x1, x0 = b[-1], b[-6]
        r1, r0 = x1["ba"] / x1["mc"] * 100, x0["ba"] / x0["mc"] * 100
        idx = (x1["idx"] / x0["idx"] - 1) * 100 if x1.get("idx") and x0.get("idx") else None
        s = (f"**{mkt} 잔고** ({x1['d'][5:]} 기준): {_eok(x1['ba'])}, 시총의 {r1:.2f}% (5거래일 전 {r0:.2f}%). "
             f"주가 변동 효과를 빼면 5거래일 동안 {_eok(net5, True)}")
        big = abs(net5) >= 0.02 * x0["ba"]  # 잔고의 2% 이상 움직였을 때만 방향을 말한다
        if idx is not None:
            s += f", 같은 기간 지수 {idx:+.1f}%. "
            if not big or abs(idx) < 1:
                s += "잔고나 지수 변화가 작아 방향을 말하기 어렵다."
            elif net5 < 0:
                s += ("지수 상승에 숏커버가 힘을 보탠 구간이다." if idx > 0 else "하락 구간에서 숏이 이익을 실현하며 줄었다.")
            else:
                s += ("지수가 오르는데 숏도 늘었다. 현물 롱에 대한 헤지이거나 상승에 맞선 숏이다." if idx > 0
                      else "하락과 함께 새 숏이 쌓였다. 추세를 따라가는 숏이 늘어난 모습이다.")
        if big and (r1 - r0) * net5 < 0:
            s += (" 잔고/시총 비율이 내린 것은 숏이 많은 종목의 주가가 시장보다 약했기 때문이다." if net5 > 0
                  else " 잔고/시총 비율이 오른 것은 숏이 많은 종목의 주가가 시장보다 강했기 때문이다.")
        out.append(s)
    return out


def name_read(r: dict) -> str:
    """종목 한 줄 해석."""
    q = r["quad"]
    s = {
        "fresh": "주가가 빠지는 동안 숏이 새로 쌓였다.",
        "cover": f"오르는 동안 숏이 줄었다. 추정 환매수가 거래량의 {r['cover_share']:.0f}%." if r.get("cover_share") is not None
                 else "오르는 동안 숏이 줄었다.",
        "against": "오르는데도 숏이 늘었다. 메자닌·페어 헤지이거나 고점에 맞선 숏이며, 더 오르면 환매수 수요가 된다.",
        "profit": "빠지는 동안 숏도 줄었다. 숏의 차익실현이라 추가 하락 압력은 약해지는 쪽이다.",
        "flat": "뚜렷한 방향이 없다.",
    }[q]
    sh, avg, pl = r.get("share"), r.get("share20"), r.get("short_pl") or 0
    if r["bal"] >= 2 and (r.get("dtc") or 0) >= 3 and pl <= -3:
        s += f" 최근 20일 숏은 평균 {-pl:.0f}% 손실 구간이라 추가 상승 때 환매수가 붙기 쉽다."
    elif q == "fresh" and pl >= 3:
        s += f" 최근 20일 숏은 평균 {pl:.0f}% 이익 구간이라 급하게 갚을 이유가 적다."
    elif q == "fresh" and pl <= -2:
        s += f" 다만 최근 20일 숏은 평균 {-pl:.0f}% 손실 구간이다."
    if sh is not None and avg and avg >= 1:
        if sh >= 1.5 * avg and sh >= 5:
            s += f" 마지막 거래일 공매도 비중도 {sh:.0f}%로 평균({avg:.0f}%)보다 크게 높다."
        elif q in ("fresh", "against") and sh <= 0.6 * avg:
            s += f" 마지막 거래일 공매도 비중은 {sh:.0f}%로 평균({avg:.0f}%)보다 낮아 속도는 둔해졌다."
    if (r.get("ex20") or 0) >= 40:
        s += f" 숏 거래의 {r['ex20']:.0f}%가 업틱룰 예외(헤지·차익 성격)라 방향성 베팅으로만 읽으면 안 된다."
    return s
