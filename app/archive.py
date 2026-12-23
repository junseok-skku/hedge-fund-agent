"""Market Color 아카이브 — 매 세션 결과를 repo 의 archive/ 폴더에 JSON 으로 누적 저장.

archive/
  index.json                      세션별 요약 (날짜·세션·콜·레짐·핵심 수치) — 추세 차트/타임라인용
  YYYY/YYYY-MM-DD_<session>.json  세션 전문 (takeaways, view, markdown, metrics)
  daily.json                      일별 KOSPI 시가·종가 + 투자자별 순매수 확정치 (추세 차트·아침 예상 채점용)
  screens/latest.json             최신 스크리너 결과
  screens/YYYY-MM-DD.json         일자별 스크리너 (신규 진입 종목 비교용)
GitHub Actions 가 매 세션 후 커밋하므로 git 히스토리 자체가 백업이 된다.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "archive"
ORDER = {"preopen": 0, "h10": 1, "h11": 2, "lunch": 3, "h13": 4, "h14": 5, "h15": 6, "close": 7, "weekly": 8}
INDEX_METRICS = ("spx", "ndx", "sox", "vix", "us10y", "usdkrw", "kospi", "kospi_chg", "kosdaq_chg",
                 "kospi_implied", "implied_model", "foreign_kospi_eok", "inst_kospi_eok", "retail_kospi_eok", "foreign_date")


def _write(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _read(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def entry_path(date: str, session: str) -> Path:
    return DIR / date[:4] / f"{date}_{session}.json"


def index() -> list[dict]:
    return _read(DIR / "index.json", []) or []


def save(dg: dict) -> dict:
    """digest.build() 결과 저장. 같은 날짜·세션은 덮어쓴다."""
    full = dict(dg)  # telegram_html 도 저장 (나중에 채널 재전송용)
    _write(entry_path(dg["date"], dg["session"]), full)
    m = dg.get("metrics") or {}
    row = {"date": dg["date"], "session": dg["session"], "title": dg["title"], "generated": dg["generated"],
           "call": dg["call"], "takeaways": dg.get("takeaways"), "view": dg.get("view"),
           "regime": m.get("regime"), "engine": dg.get("engine"),
           "m": {k: m.get(k) for k in INDEX_METRICS if m.get(k) is not None}}
    idx = [r for r in index() if not (r["date"] == row["date"] and r["session"] == row["session"])]
    idx.append(row)
    idx.sort(key=lambda r: (r["date"], ORDER.get(r["session"], 9)))
    _write(DIR / "index.json", idx)
    return row


def daily() -> list[dict]:
    return _read(DIR / "daily.json", []) or []


def save_daily(rows: list[dict]) -> None:
    """날짜별 병합 저장. 새로 받은 값이 우선하되, 이번에 못 받은 항목(None)은 기존 값을 지우지 않는다.
    prov=True 는 마감 직후 잠정치 — 다음 갱신에서 확정치로 바뀐다."""
    old = {r["date"]: r for r in daily()}
    for r in rows:
        prev = {k: v for k, v in old.get(r["date"], {}).items() if k != "prov"}
        old[r["date"]] = {**prev, **{k: round(v, 2) if isinstance(v, float) else v for k, v in r.items() if v is not None}}
    _write(DIR / "daily.json", [old[d] for d in sorted(old)])


def load(date: str, session: str) -> dict | None:
    return _read(entry_path(date, session))


# ---------------------------------------------------------------------------
# 스크리너
# ---------------------------------------------------------------------------
def save_screens(sc: dict, date: str) -> None:
    _write(DIR / "screens" / f"{date}.json", sc)
    _write(DIR / "screens" / "latest.json", sc)


def latest_screens() -> dict | None:
    return _read(DIR / "screens" / "latest.json")


def previous_screens(before: str) -> dict | None:
    files = sorted(p for p in (DIR / "screens").glob("20*.json") if p.stem < before)
    return _read(files[-1]) if files else None


def new_entrants(cur: dict, prev: dict | None) -> dict:
    """스타일별로 오늘 새로 들어온 종목. {('US','Momentum'): [names]}"""
    out = {}
    for mkt in ("US", "KR"):
        for style, v in (cur.get(mkt) or {}).items():
            if not isinstance(v, dict):
                continue
            before = {p["symbol"] for p in (((prev or {}).get(mkt) or {}).get(style) or {}).get("picks", [])}
            new = [p for p in v.get("picks", []) if p["symbol"] not in before]
            if new and prev:
                out[f"{mkt} · {style}"] = new
    return out


# ---------------------------------------------------------------------------
# 세션 발송 상태 (tick 이 중복 발송을 막는 데 사용)
# ---------------------------------------------------------------------------
def status() -> dict:
    return _read(DIR / "status.json", {}) or {}


def session_done(date: str, session: str) -> str | None:
    return (status().get(date) or {}).get(session)


def mark(date: str, session: str, state: str) -> None:
    st = status()
    st.setdefault(date, {})[session] = state
    keep = sorted(st)[-60:]  # 최근 60일만
    _write(DIR / "status.json", {k: st[k] for k in keep})
