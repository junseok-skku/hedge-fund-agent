"""KOSPI 시가 예상 (Pre-Open 의 '출발 예상').

이전 방식은 'EWY 1일 등락률 + 환율 1일 등락률'이었다. EWY 의 하루 변화에는 이미 끝난 한국장 등락이 섞여 있어
(EWY 전일 종가 06:00 KST → 한국장 → EWY 당일 종가) 어제 한국장이 오른 만큼을 오늘 또 오른다고 예상하는 문제가 있었다.

지금 방식(fv10): 원화 환산 EWY ÷ KOSPI 시가 비율은 며칠 단위로는 거의 일정하다.
최근 10거래일의 평균 비율로 '오늘 아침 EWY·환율이면 KOSPI 시가는 얼마가 적정한가'를 구하고 전일 종가와 비교한다.
검증은 scripts/backtest_open.py (README 참고).
"""
from __future__ import annotations

import bisect
import math

MODEL = "fv10"
WINDOW = 10
MIN_OBS = 6
FLAT = 0.5       # 예상 절대값이 이보다 작으면 '보합권' — 방향 콜로 치지 않음
MAX_ABS = 12.0   # 이보다 크면 시세 오류로 보고 생략


def _before(dates: list[str], d: str) -> str | None:
    i = bisect.bisect_left(dates, d)
    return dates[i - 1] if i else None


def log_ratios(ewy: dict[str, float], fx: dict[str, float], ks_open: dict[str, float], target: str) -> list[float]:
    """target 이전 한국 거래일마다 ln(그날 아침 원화 환산 EWY / KOSPI 시가).
    ewy: 미국 거래일별 배당조정 종가, fx: 날짜별 아침 USD/KRW, ks_open: 한국 거래일별 KOSPI 시가."""
    us = sorted(ewy)
    out = []
    for t in sorted(k for k in ks_open if k < target):
        u = _before(us, t)
        if u and fx.get(t) and ks_open[t]:
            out.append(math.log(ewy[u] * fx[t] / ks_open[t]))
    return out


def estimate(ewy: dict, fx: dict, ks_open: dict, target: str, ewy_now: float, fx_now: float,
             prev_close: float) -> float | None:
    """target 거래일 KOSPI 시가 예상 등락률(%, 전일 종가 대비). 데이터가 모자라거나 비정상이면 None."""
    r = log_ratios(ewy, fx, ks_open, target)[-WINDOW:]
    if len(r) < MIN_OBS or not (ewy_now and fx_now and prev_close):
        return None
    pct = (ewy_now * fx_now / math.exp(sum(r) / len(r)) / prev_close - 1) * 100
    return pct if abs(pct) <= MAX_ABS else None


def direction(pct: float | None) -> int:
    """+1 / -1 방향 콜, 0 = 보합권(콜 없음)."""
    return 0 if pct is None or abs(pct) < FLAT else 1 if pct > 0 else -1


def text(pct: float) -> str:
    if direction(pct) == 0:
        return f"KOSPI 보합권 출발 예상 ({pct:+.1f}%, 방향성 약함)"
    return f"KOSPI {pct:+.1f}% 출발 예상 (EWY·환율 기준)"


def score(rows: list[dict], daily: list[dict]) -> dict:
    """아침 예상 채점. rows: archive index, daily: archive/daily.json.
    현재 모델의 방향 콜만 시가·종가 방향과 각각 비교하고, 보합권은 따로 센다."""
    day = {d["date"]: d for d in daily if not d.get("prov")}
    s = {"calls": 0, "open_hits": 0, "close_hits": 0, "flat": 0}
    for r in rows:
        m = r.get("m") or {}
        d = day.get(r["date"])
        if r["session"] != "preopen" or m.get("implied_model") != MODEL or m.get("kospi_implied") is None or not d:
            continue
        if d.get("gap") is None or d.get("chg") is None:
            continue
        k = direction(m["kospi_implied"])
        if k == 0:
            s["flat"] += 1
            continue
        s["calls"] += 1
        s["open_hits"] += k * d["gap"] > 0
        s["close_hits"] += k * d["chg"] > 0
    return s
