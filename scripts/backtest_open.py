"""KOSPI 시가 예상 모델 검증: 이전 방식(EWY 1일 + 환율 1일) vs 현재 방식(app/analysis/open_model.py).

  python scripts/backtest_open.py      # 야후 일봉 4년치, 약 30초

각 거래일마다 그날 아침에 알 수 있던 값만 사용한다 (비율 평균은 전일까지).
환율은 그날 일봉 시가(09:00 KST 부근)라 실제 07:48 값과 약간 다르다.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.analysis import open_model as OM  # noqa: E402
from app.data import us_market as us  # noqa: E402
from app.service import KST, _closes  # noqa: E402


def rows() -> list[dict]:
    h = us.history(("EWY", "KRW=X", "^KS11"), "4y")
    ewy, fx = _closes(h["EWY"], "Adj Close"), _closes(h["KRW=X"], "Open")
    ko, kc = _closes(h["^KS11"], "Open"), _closes(h["^KS11"], "Close")
    kr, usd, out = sorted(kc), sorted(ewy), []
    for prev, t in zip(kr, kr[1:]):
        u1, u0 = OM._before(usd, t), OM._before(usd, prev)
        if not (u0 and u1 and u1 != u0 and fx.get(t) and fx.get(prev) and ko.get(t)):
            continue  # 미국 휴장으로 새 정보가 없는 날 등
        out.append({"date": t, "gap": (ko[t] / kc[prev] - 1) * 100, "chg": (kc[t] / kc[prev] - 1) * 100,
                    "old": (ewy[u1] / ewy[u0] * fx[t] / fx[prev] - 1) * 100,
                    "new": OM.estimate(ewy, fx, ko, t, ewy[u1], fx[t], kc[prev])})
    today = dt.datetime.now(KST).strftime("%Y-%m-%d")
    return [r for r in out if r["new"] is not None and r["date"] < today]


def report(name: str, rs: list[dict]) -> None:
    hit = lambda k, y, f=0.0: [r[k] * r[y] > 0 for r in rs if abs(r[k]) >= f and r[y]]  # noqa: E731
    p = lambda v: f"{sum(v) / len(v) * 100:5.1f}% ({len(v)}일)" if v else "-"  # noqa: E731
    mae = lambda k: sum(abs(r[k] - r["gap"]) for r in rs) / len(rs)  # noqa: E731
    print(f"\n[{name}] {rs[0]['date']} ~ {rs[-1]['date']}")
    print(f"  이전 방식       시가 {p(hit('old', 'gap'))}  종가 {p(hit('old', 'chg'))}  시가 오차 {mae('old'):.2f}%p")
    print(f"  현재 방식       시가 {p(hit('new', 'gap'))}  종가 {p(hit('new', 'chg'))}  시가 오차 {mae('new'):.2f}%p")
    print(f"  현재, 콜만(±{OM.FLAT}) 시가 {p(hit('new', 'gap', OM.FLAT))}  종가 {p(hit('new', 'chg', OM.FLAT))}")


if __name__ == "__main__":
    rs = rows()
    for name, n in (("전체", len(rs)), ("최근 1년", 250), ("최근 3개월", 60)):
        report(name, rs[-n:])
    print("\n최근 10일")
    for r in rs[-10:]:
        print(f"  {r['date']} 이전 {r['old']:+.2f} 현재 {r['new']:+.2f} | 시가 {r['gap']:+.2f} 종가 {r['chg']:+.2f}")
