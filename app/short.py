"""Short 탭 데이터 조립 + 저장.

archive/short/history.json  시장 일별 집계 (매일 새 거래일만 덧붙임)
archive/short/latest.json   화면에 쓰는 결과. 새 거래일이나 새 잔고 공시가 없으면 다시 계산하지 않는다.
거래소 조회 횟수를 아끼려고 새 계산은 세션(session.yml)에서만 하고, 30분 갱신(dashboard.yml)은 저장본을 쓴다.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
from pathlib import Path

import pandas as pd

from . import config as C
from .analysis import short as A
from .cache import ttl_cache
from .data import kr_short as D

log = logging.getLogger(__name__)
DIR = Path(__file__).resolve().parent.parent / "archive" / "short"
KEEP, DETAIL_DAYS, DETAIL_TOP = 250, 90, 5


def _load(name: str, default):
    try:
        return json.loads((DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(name: str, data) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _r(x, nd=2):
    return None if x is None or pd.isna(x) else round(float(x), nd)


def _last_day(now: dt.datetime) -> dt.date:
    """공매도 거래는 저녁에 집계가 끝난다. 18시 전에는 당일을 쓰지 않는다."""
    return now.date() if now.hour >= 18 else now.date() - dt.timedelta(days=1)


def _day_row(mkt: str, d: str, inv: pd.DataFrame, idx: dict, t: pd.DataFrame, b: pd.DataFrame) -> dict:
    row = {"d": d, "sv": round(t["sv"].sum()), "tv": round(t["v"].sum()), "ex": round(t["ex"].sum()), "idx": idx.get(d)}
    if d in inv.index:
        row.update(f=round(inv.at[d, "foreign"]), i=round(inv.at[d, "inst"]), r=round(inv.at[d, "retail"]))
    if len(b):
        row.update(ba=round(b["ba"].sum()), mc=round(b["mc"].sum()))
    return row


def _market(mkt: str, end: dt.date, hist: list[dict], backfill: int) -> dict:
    inv = D.investor(mkt, *D.span(end, max(45, int(backfill * 1.6))))
    days = list(inv.index)
    idx = D.index_closes(mkt, *D.span(end, max(45, int(backfill * 1.6))))
    known = {r["d"]: r for r in hist}
    want = days[-max(22, backfill):]
    tr = {d: D.trades(mkt, d) for d in want}
    need = [d for d in want if not known.get(d, {}).get("ba") or d in days[-8:]]
    bl = {d: D.balances(mkt, d) for d in need}
    # 덜 채워진 마지막 날은 버린다
    while len(want) > 21 and not D.complete(tr[want[-1]], tr[want[-2]], "sv"):
        log.warning("short trades incomplete: %s %s", mkt, want[-1])
        want.pop()
    bdays = [d for d in need if d in want and len(bl[d])]
    while len(bdays) > 6 and not D.complete(bl[bdays[-1]], bl[bdays[-2]], "bq"):
        log.warning("short balance incomplete: %s %s", mkt, bdays.pop())
    if len(want) < 21 or len(bdays) < 6:
        raise RuntimeError(f"{mkt} 공매도 표가 부족함 (거래 {len(want)}일, 잔고 {len(bdays)}일)")
    empty = pd.DataFrame()
    for d in want:
        row = _day_row(mkt, d, inv, idx, tr[d], bl[d] if d in bdays else empty)
        known[d] = {**known.get(d, {}), **row}
    b1, b0 = bdays[-1], days[days.index(bdays[-1]) - 5]
    base = bl[b0] if b0 in bl and len(bl[b0]) else D.balances(mkt, b0)
    m = A.stock_metrics({d: tr[d] for d in want[-20:]}, bl[b1], base, b1, b0, D.closes(mkt, want[-1]))
    m["market"] = mkt
    return {"hist": [known[k] for k in sorted(known)][-KEEP:], "metrics": m, "asof": want[-1], "bal_asof": b1,
            "base": b0, "net5": float(m["dbal_won"].sum())}


FIELDS = {"mcap": 0, "adv": 0, "share": 1, "share20": 1, "ex20": 0, "bal": 2, "dbal": 2, "px5": 1, "dtc": 1,
          "cover_share": 0, "entry": 0, "close": 0, "short_pl": 1}


def _row(code: str, r: pd.Series) -> dict:
    out = {"code": code, "name": r["name"], "market": r["market"], "quad": r["quad"],
           **{k: _r(r[k], nd) for k, nd in FIELDS.items()}}
    out["read"] = A.name_read(out)
    return out


def _detail(code: str, end: dt.date) -> dict | None:
    try:
        h = D.stock_history(code, *D.span(end, int(DETAIL_DAYS * 1.55))).tail(DETAIL_DAYS)
        return {"d": h.index.tolist(), "px": [_r(v / q, 0) for v, q in zip(h["v"], h["q"])],
                "share": [_r(x, 1) for x in h["sv"] / h["v"] * 100], "bal": [_r(x) for x in h["bq"] / h["shr"] * 100]}
    except Exception as e:  # noqa: BLE001
        log.warning("short detail %s failed: %s", code, e)
        return None


def build(now: dt.datetime | None = None, backfill: int = 0) -> dict:
    now = now or dt.datetime.now(D.KST)
    end = _last_day(now)
    hist = _load("history.json", {})
    mk = {m: _market(m, end, hist.get(m, []), backfill) for m in D.MARKETS}
    allm = pd.concat([x["metrics"] for x in mk.values()])
    tb = {k: [_row(c, allm.loc[c]) for c in v] for k, v in A.tables(allm).items()}
    watch = [_row(c, allm.loc[c]) for c in C.KR_WATCHLIST if c in allm.index]
    try:
        hot = D.overheated(*D.span(now.date(), 8))
    except Exception as e:  # noqa: BLE001
        log.warning("overheated failed: %s", e)
        hot = None
    codes = list(dict.fromkeys([r["code"] for r in watch] + [r["code"] for k in ("top", "fresh", "cover", "squeeze")
                                                             for r in tb[k][:DETAIL_TOP]]))
    det = {c: x for c in codes if (x := _detail(c, end))}
    liq = allm[allm["liquid"] & (allm["bal"] >= 0.5)]
    out = {
        "asof": mk["KOSPI"]["asof"], "bal_asof": mk["KOSPI"]["bal_asof"], "base": mk["KOSPI"]["base"],
        "checked": now.isoformat(timespec="minutes"),
        "read": [s for m, x in mk.items() for s in A.market_read(m, x["hist"], x["net5"])],
        "tables": tb, "watch": watch, "overheated": hot, "detail": det,
        "names": {c: allm.at[c, "name"] for c in det},
        "scatter": [[c, r["name"], _r(r["px5"], 1), _r(r["dbal"]), _r(r["bal"]), r["quad"]] for c, r in liq.iterrows()],
        "universe": int(allm["liquid"].sum()),
    }
    _save("history.json", {m: x["hist"] for m, x in mk.items()})
    _save("latest.json", out)
    return out


def _stale(saved: dict, now: dt.datetime) -> bool:
    """새 거래일 또는 새 잔고 공시가 나왔는지 (호출 2번으로 확인)."""
    if not saved:
        return True
    end = _last_day(now)
    days = list(D.investor("KOSPI", *D.span(end, 14)).index)
    if days and days[-1] > saved["asof"]:
        return True
    later = [d for d in days if d > saved["bal_asof"]]
    return bool(later) and len(D.balances("KOSPI", later[0])) > 0


@ttl_cache(ttl=1800)
def snapshot() -> dict:
    now = dt.datetime.now(D.KST)
    saved = _load("latest.json", {})
    try:
        if D.available() and not os.getenv("SHORT_SAVED_ONLY") and _stale(saved, now):
            saved = build(now)
    except Exception as e:  # noqa: BLE001
        log.warning("short build failed, using saved: %s", e)
    if not saved:
        return {}
    return {**saved, "history": _load("history.json", {}), "today": now.strftime("%Y-%m-%d")}
