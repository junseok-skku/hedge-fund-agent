"""금리 계산 (순수 함수): 국채선물 DV01, 커브 국면, 환헤지 후 금리, 백분위, 미 금리 민감도."""
from __future__ import annotations

EOK = 1e8  # 1억원


def fut_price(y: float, years: int, coupon: float = 5.0) -> float:
    """국채선물 이론가(액면 100, 표면금리 5%, 반기 이표). y: %"""
    n, r = years * 2, y / 200
    return sum(coupon / 2 / (1 + r) ** i for i in range(1, n + 1)) + 100 / (1 + r) ** n


def fut_yield(price: float, years: int) -> float:
    """선물 가격 → 내재수익률(%). 이분법."""
    lo, hi = -5.0, 30.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fut_price(mid, years) > price else (lo, mid)
    return (lo + hi) / 2


def fut_dv01(price: float, years: int) -> float:
    """계약당 DV01(원). 1계약 = 액면 1억원."""
    y = fut_yield(price, years)
    return (fut_price(y - 0.005, years) - fut_price(y + 0.005, years)) / 100 * EOK


def curve_regime(d_short: float | None, d_long: float | None, flat: float = 1.0) -> str | None:
    """단기·장기 금리 변화(bp) → 커브 국면. |기울기 변화| < flat bp 는 평행 이동."""
    if d_short is None or d_long is None:
        return None
    slope, lvl = d_long - d_short, (d_long + d_short) / 2
    if abs(slope) < flat:
        return "평행 상승" if lvl >= flat else "평행 하락" if lvl <= -flat else "보합"
    shape = "steepening" if slope > 0 else "flattening"
    if d_short * d_long < 0 and min(abs(d_short), abs(d_long)) >= 0.3:
        return f"twist {shape}"
    return f"{'bear' if lvl > 0 else 'bull'} {shape}"


def pctile(series: list[float], v: float) -> int | None:
    """v 가 series 안에서 몇 백분위인지 (0=최저, 100=최고). 표본 60개 미만이면 None."""
    return round(sum(x <= v for x in series) / len(series) * 100) if len(series) >= 60 else None


def hedged(ktb: float, ust: float, usd3m: float, krw3m: float) -> dict:
    """3개월 롤링 환헤지 기준 비교(베이시스 제외 이론값, 연 %).
    usd_view: 달러 투자자가 국고채를 사고 환헤지했을 때 금리와 같은 만기 미 국채 대비 bp
    krw_view: 원화 투자자가 미 국채를 사고 환헤지했을 때 금리와 같은 만기 국고채 대비 bp"""
    c = usd3m - krw3m
    return {"cost": round(c, 2), "usd_view": round(ktb + c, 2), "usd_vs_ust_bp": round((ktb + c - ust) * 100),
            "krw_view": round(ust - c, 2), "krw_vs_ktb_bp": round((ust - c - ktb) * 100)}


def lag_beta(kr: dict[str, float], us: dict[str, float], n: int = 250) -> dict | None:
    """미 10년 금리 변화(전일 밤)에 대한 다음 한국 거래일 국고 10년 변화의 회귀계수. {beta, r2, n}"""
    ud = sorted(us)
    kd = sorted(kr)[-(n + 1):]
    xs, ys = [], []
    for p, c in zip(kd, kd[1:]):
        u1 = [d for d in ud if d < c][-1:]   # c 일 아침까지 끝난 미국장
        u0 = [d for d in ud if d < p][-1:]   # p 일 아침까지 끝난 미국장
        if u0 and u1:
            xs.append((us[u1[0]] - us[u0[0]]) * 100)
            ys.append((kr[c] - kr[p]) * 100)
    if len(xs) < 100:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if not sxx or not syy:
        return None
    return {"beta": sxy / sxx, "r2": sxy ** 2 / (sxx * syy), "n": len(xs)}


def breakeven_bp(y: float, funding: float, years: float, horizon: float = 0.25) -> float:
    """3개월 보유 시 캐리로 버틸 수 있는 금리 상승폭(bp). 수정듀레이션은 par bond 근사."""
    r, n = y / 200, int(years * 2)
    dur = (1 - (1 + r) ** -n) / (2 * r)
    return (y - funding) * horizon / dur * 100
