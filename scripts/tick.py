"""스케줄러 두뇌 — 15분마다 호출되어 '지금 무엇을 돌릴지' 판단 후 각 워크플로를 실행(dispatch)한다.

왜 필요한가: GitHub Actions 자체 예약(cron)은 '최선 노력'이라 몇 시간씩 늦거나 아예 누락된다.
그래서 외부 크론(cron-job.org)이 이 tick 워크플로를 15분마다 깨우고, tick 이 판단한다.
(GitHub 자체 cron 도 백업으로 tick 을 깨우게 해 둠 — 늦게라도 오면 빠진 세션을 보충)

판단 규칙 (KST, 평일)
- 세션: 창(window) 안에 있고, 오늘 그 세션을 아직 안 보냈고(archive/status.json), 실행 중인 세션이 없으면 → session.yml 실행
    preopen 07:15~10:30 (08:00 발송) / lunch 11:15~13:30 (12:00) / close 15:15~18:30 (16:00)
    창 시작 직후 실행되면 정각까지 기다렸다 발송, 늦게 깨어나면 즉시 발송
    한 번의 tick 에서는 하나만 실행 (발송 시각이 이른 것 우선)
- 알림: 월 07:00 ~ 토 07:00 → alerts.yml (중복 방지는 alerts 쪽 상태 파일이 담당)
- 펀드 딥다이브: funds/state.json 의 enabled 가 true 일 때만 화·목 19:00~22:00, 토 10:00~13:00 → funds.yml
- 대시보드: 한국장 08:45~16:15, 미국장 22:15~06:45 에 마지막 실행 후 25분 이상 지났으면 → dashboard.yml
표준 라이브러리만 사용 (pip 설치 없이 몇 초 만에 끝남).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
REPO = os.environ.get("GITHUB_REPOSITORY", "junseok-skku/hedge-fund-agent")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
ROOT = Path(__file__).resolve().parent.parent
DRY = "--dry" in sys.argv

SESSIONS = {  # name: (window start, window end)
    "preopen": (dt.time(7, 15), dt.time(10, 30)),
    "lunch": (dt.time(11, 15), dt.time(13, 30)),
    "close": (dt.time(15, 15), dt.time(18, 30)),
}
# FICC 노트(별도 채널): 08:30 / 18:15 발송. 창이 열리자마자 띄우고 ficc.py 가 정각까지 기다린다
FICC = {"morning": (dt.time(8, 0), dt.time(10, 45)), "close": (dt.time(17, 45), dt.time(21, 30))}
SEND_AT = {"preopen": dt.time(8, 0), "lunch": dt.time(12, 0), "close": dt.time(16, 0)}


def api(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def active_runs(workflow: str) -> list[dict]:
    out = []
    for st in ("queued", "in_progress", "waiting", "pending"):
        out += api("GET", f"/actions/workflows/{workflow}/runs?status={st}&per_page=20").get("workflow_runs", [])
    return out


def last_run_age_min(workflow: str) -> float:
    runs = api("GET", f"/actions/workflows/{workflow}/runs?per_page=1").get("workflow_runs", [])
    if not runs:
        return 1e9
    t = dt.datetime.fromisoformat(runs[0]["created_at"].replace("Z", "+00:00"))
    return (dt.datetime.now(dt.timezone.utc) - t).total_seconds() / 60


def dispatch(workflow: str, inputs: dict | None = None) -> None:
    print(f"[tick] → {workflow} {inputs or ''}")
    if not DRY:
        api("POST", f"/actions/workflows/{workflow}/dispatches", {"ref": "main", "inputs": inputs or {}})


def session_status(date: str, sub: str = "") -> dict:
    try:
        return (json.loads((ROOT / "archive" / sub / "status.json").read_text(encoding="utf-8")) or {}).get(date, {})
    except Exception:  # noqa: BLE001
        return {}


def fund_due(now: dt.datetime, state: dict) -> str | None:
    """지금 보낼 펀드 채널 글: deep(화·목) / recap(토) / None."""
    if not state.get("enabled"):
        return None
    t, wd, today = now.time(), now.weekday(), now.strftime("%Y-%m-%d")
    if today < state.get("start", ""):  # 첫 발송일 전
        return None
    if wd in (1, 3) and in_window(t, dt.time(19, 0), dt.time(22, 0)):
        return None if today in state["sent"].values() or state.get("notified") == today else "deep"
    if wd == 5 and in_window(t, dt.time(10, 0), dt.time(13, 0)):
        return None if today in state["recaps"].values() else "recap"
    return None


def in_window(t: dt.time, a: dt.time, b: dt.time) -> bool:
    return a <= t <= b if a <= b else (t >= a or t <= b)


def main() -> int:
    now = dt.datetime.now(KST)
    t, wd = now.time(), now.weekday()
    print(f"[tick] {now:%Y-%m-%d %H:%M} KST (weekday {wd})")

    # 1) 세션
    if wd < 5:
        done = session_status(now.strftime("%Y-%m-%d"))
        for name in sorted(SESSIONS, key=SEND_AT.get):
            a, b = SESSIONS[name]
            if not in_window(t, a, b):
                continue
            if done.get(name):
                print(f"[tick] {name}: 이미 처리 ({done[name]})")
                continue
            if active_runs("session.yml"):
                print(f"[tick] {name}: 세션 실행 중 — 대기")
            else:
                dispatch("session.yml", {"session": name, "wait": "true", "send": "true", "force": "false"})
            break

        # FICC (에쿼티 세션과 독립)
        fdone = session_status(now.strftime("%Y-%m-%d"), "ficc")
        for name, (a, b) in FICC.items():
            if in_window(t, a, b) and not fdone.get(name) and not active_runs("ficc.yml"):
                dispatch("ficc.yml", {"session": name, "wait": "true", "send": "true", "force": "false"})

    # 2) 알림 (월 07:00 ~ 토 07:00)
    market_week = (wd == 0 and t >= dt.time(7, 0)) or (1 <= wd <= 4) or (wd == 5 and t < dt.time(7, 0))
    if market_week and not active_runs("alerts.yml"):
        dispatch("alerts.yml")

    # 3) 대시보드 (장중 30분 간격)
    kr_hours = wd < 5 and in_window(t, dt.time(8, 45), dt.time(16, 15))
    us_hours = (wd < 5 and t >= dt.time(22, 15)) or (1 <= wd <= 5 and t <= dt.time(6, 45))
    if (kr_hours or us_hours) and last_run_age_min("dashboard.yml") >= 25 and not active_runs("dashboard.yml"):
        dispatch("dashboard.yml")

    # 4) 펀드 딥다이브 (별도 채널)
    try:
        fund = fund_due(now, json.loads((ROOT / "funds" / "state.json").read_text(encoding="utf-8")))
        if fund and not active_runs("funds.yml"):
            dispatch("funds.yml", {"kind": fund, "send": "true"})
    except Exception as e:  # noqa: BLE001  (펀드 쪽 문제로 다른 발송이 멈추지 않게)
        print(f"[tick] funds 확인 실패: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
