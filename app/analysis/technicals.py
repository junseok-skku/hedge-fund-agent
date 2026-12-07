"""기술적 지표. 입력은 yfinance 스타일 OHLCV DataFrame (Open/High/Low/Close/Volume)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _f(x):
    """NaN/inf 안전 float."""
    try:
        v = float(x)
        return None if math.isnan(v) or math.isinf(v) else v
    except (TypeError, ValueError):
        return None


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift()
    tr = pd.concat(
        [df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def summarize(df: pd.DataFrame) -> dict:
    """최근 봉 기준 기술적 스냅샷 + 해석 태그."""
    if df is None or len(df) < 25:
        return {}
    c, v = df["Close"], df["Volume"]
    last = df.iloc[-1]
    prev_close = c.iloc[-2]
    ma20, ma50 = c.rolling(20).mean(), c.rolling(50).mean()
    ma200 = c.rolling(200).mean() if len(c) >= 200 else pd.Series([np.nan] * len(c), index=c.index)
    std20 = c.rolling(20).std()
    r = rsi(c)
    a = atr(df)
    vol20 = v.rolling(20).mean().shift(1)  # 당일 제외 평균
    rng = last["High"] - last["Low"]
    clv = ((last["Close"] - last["Low"]) - (last["High"] - last["Close"])) / rng if rng else 0.0
    hi20 = df["High"].iloc[-21:-1].max()
    lo20 = df["Low"].iloc[-21:-1].min()
    gap = (last["Open"] / prev_close - 1) * 100
    intraday = (last["Close"] / last["Open"] - 1) * 100

    out = {
        "close": _f(last["Close"]),
        "chg_pct": _f((last["Close"] / prev_close - 1) * 100),
        "chg_5d_pct": _f((c.iloc[-1] / c.iloc[-6] - 1) * 100) if len(c) > 6 else None,
        "chg_20d_pct": _f((c.iloc[-1] / c.iloc[-21] - 1) * 100) if len(c) > 21 else None,
        "gap_pct": _f(gap),
        "intraday_pct": _f(intraday),
        "rsi14": _f(r.iloc[-1]),
        "ma20": _f(ma20.iloc[-1]),
        "ma50": _f(ma50.iloc[-1]),
        "ma200": _f(ma200.iloc[-1]),
        "bb_z": _f((c.iloc[-1] - ma20.iloc[-1]) / std20.iloc[-1]) if std20.iloc[-1] else None,
        "atr_pct": _f(a.iloc[-1] / c.iloc[-1] * 100),
        "move_in_atr": _f((c.iloc[-1] - prev_close) / a.iloc[-2]) if a.iloc[-2] else None,
        "vol_ratio": _f(v.iloc[-1] / vol20.iloc[-1]) if vol20.iloc[-1] else None,
        "clv": _f(clv),  # +1 = 고가 마감(매수 우위), -1 = 저가 마감
        "breakout_20d": bool(last["Close"] > hi20),
        "breakdown_20d": bool(last["Close"] < lo20),
    }
    tags = []
    if out["rsi14"] is not None:
        if out["rsi14"] >= 70:
            tags.append("RSI 과매수(≥70)")
        elif out["rsi14"] <= 30:
            tags.append("RSI 과매도(≤30)")
    if out["breakout_20d"]:
        tags.append("20일 고점 돌파")
    if out["breakdown_20d"]:
        tags.append("20일 저점 이탈")
    if out["ma50"] and out["ma200"]:
        tags.append("50MA > 200MA (상승 추세)" if out["ma50"] > out["ma200"] else "50MA < 200MA (하락 추세)")
    if out["close"] and out["ma20"]:
        tags.append("20MA 위" if out["close"] > out["ma20"] else "20MA 아래")
    if out["bb_z"] is not None and abs(out["bb_z"]) >= 2:
        tags.append(f"볼린저 {'상단' if out['bb_z'] > 0 else '하단'} 이탈 (z={out['bb_z']:.1f})")
    out["tags"] = tags
    return out


def beta_residual(stock: pd.Series, bench: pd.Series, lookback: int = 60) -> dict:
    """벤치마크 대비 베타 및 당일 잔차(idiosyncratic) 수익률."""
    s, b = stock.pct_change(), bench.pct_change()
    j = pd.concat([s, b], axis=1, join="inner").dropna()
    if len(j) < 20:
        return {}
    hist = j.iloc[-lookback - 1 : -1]
    var = hist.iloc[:, 1].var()
    beta = hist.cov().iloc[0, 1] / var if var else 1.0
    r_s, r_b = j.iloc[-1, 0], j.iloc[-1, 1]
    resid = r_s - beta * r_b
    resid_sd = (hist.iloc[:, 0] - beta * hist.iloc[:, 1]).std()
    return {
        "beta": _f(beta),
        "bench_ret_pct": _f(r_b * 100),
        "expected_pct": _f(beta * r_b * 100),
        "residual_pct": _f(resid * 100),
        "residual_z": _f(resid / resid_sd) if resid_sd else None,
    }
