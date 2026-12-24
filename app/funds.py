"""펀드 딥다이브 채널 발송 (주식 채널과 완전히 분리).

  python -m app.funds deep   [--send] [--force]   # 다음 편 (화·목 19:00 KST)
  python -m app.funds recap  [--send] [--force]   # 최근 7일치 복습 퀴즈 (토 10:00 KST)
  python -m app.funds test   --send               # 채널 연결 확인

원고는 funds/NN-slug.txt 에 미리 조사해 둔 글만 쓴다 (자동 생성 없음). 순서는 funds/plan.json.
환경변수: FUND_CHANNEL_ID (채널), FUND_OWNER_ID (출처 목록과 안내를 받을 본인 chat id)
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import sys
from pathlib import Path

from . import telegram as T

ROOT = Path(__file__).resolve().parent.parent / "funds"
KST = dt.timezone(dt.timedelta(hours=9))
EQUITY_CHANNEL = "-1005825971754"  # J's market color: 여기로는 절대 보내지 않음


def path(item: dict) -> Path:
    return ROOT / f"{item['no']:02d}-{item['slug']}.txt"


def parse(text: str) -> dict:
    out: dict = {"asof": "", "parts": [], "quiz": [], "sources": []}
    head, *blocks = ("\n" + text.replace("\r\n", "\n")).split("\n=== ")
    for line in head.splitlines():
        if line.startswith("asof:"):
            out["asof"] = line[5:].strip()
    for block in blocks:
        kind, _, body = block.partition("\n")
        kind, body = kind.strip(), body.strip()
        if kind == "part":
            out["parts"].append(body)
        elif kind == "quiz":
            for line in body.splitlines():
                if line.startswith("Q:"):
                    out["quiz"].append({"q": line[2:].strip(), "a": ""})
                elif line.startswith("A:"):
                    out["quiz"][-1]["a"] = line[2:].strip()
        elif kind == "sources":
            for line in body.splitlines():
                claim, name, date, url = (x.strip() for x in line.split(" | "))
                out["sources"].append({"claim": claim, "name": name, "date": date, "url": url})
        else:
            raise ValueError(f"알 수 없는 구역: {kind}")
    return out


def load_plan() -> list[dict]:
    return json.loads((ROOT / "plan.json").read_text(encoding="utf-8"))


def load_state() -> dict:
    return json.loads((ROOT / "state.json").read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    (ROOT / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def next_item(plan: list[dict], state: dict) -> dict | None:
    return next((p for p in plan if p["slug"] not in state["sent"]), None)


def sources_html(item: dict, doc: dict) -> str:
    """본인에게만 보내는 출처 목록. 채널에는 링크를 넣지 않는다."""
    esc = html.escape
    lines = [f"🔖 <b>#{item['no']} {esc(item['name'])} 출처</b> <i>({doc['asof']} 기준)</i>", ""]
    lines += [f"• {esc(s['claim'])}: <a href=\"{esc(s['url'])}\">{esc(s['name'])}</a> ({esc(s['date'])})"
              for s in doc["sources"]]
    return "\n".join(lines)


def recap_html(items: list[tuple[dict, dict]]) -> str:
    esc = html.escape
    lines = ["🧠 <b>주간 복습 퀴즈</b>", "<i>먼저 소리 내어 답하고, 가려진 부분을 눌러 확인하세요.</i>"]
    for item, doc in items:
        lines += ["", f"<b>#{item['no']} {esc(item['name'])}</b>"]
        for i, qa in enumerate(doc["quiz"], 1):
            lines += [f"{i}. {esc(qa['q'])}", f"<tg-spoiler>{esc(qa['a'])}</tg-spoiler>"]
    return "\n".join(lines)


def _send(target: str, text: str) -> bool:
    # 대상이 비면 telegram.targets() 가 최근 대화방을 자동 탐지하므로, 여기서 먼저 막는다
    if not target or EQUITY_CHANNEL in target:
        print("[funds] 보낼 곳이 없거나 주식 채널입니다. 발송 안 함")
        return False
    os.environ["TELEGRAM_CHAT_ID"] = target
    return T.send(text)


def run(kind: str, send: bool = False, force: bool = False, now: dt.datetime | None = None) -> int:
    channel = os.getenv("FUND_CHANNEL_ID", "").strip()
    owner = os.getenv("FUND_OWNER_ID", "").strip()
    today = (now or dt.datetime.now(KST)).date()
    plan, state = load_plan(), load_state()

    if kind == "test":
        msg = "✅ 펀드 딥다이브 채널 연결 확인"
        print(msg)
        return 0 if not send or _send(channel, msg) else 1

    if kind == "deep":
        if today.isoformat() in state["sent"].values() and not force:
            print("[funds] 오늘 이미 보냄")
            return 0
        item = next_item(plan, state)
        if not item:
            print("[funds] 라인업을 모두 보냄")
            return 0
        if not path(item).exists():
            msg = f"📝 펀드 딥다이브 #{item['no']} {item['name']} 원고가 아직 없어 오늘은 쉽니다."
            print(msg)
            if send and state.get("notified") != today.isoformat() and _send(owner, msg):
                state["notified"] = today.isoformat()
                save_state(state)
            return 0
        doc = parse(path(item).read_text(encoding="utf-8"))
        messages, note = doc["parts"], sources_html(item, doc)
    else:
        week = f"{today.isocalendar().year}-W{today.isocalendar().week:02d}"
        if week in state["recaps"] and not force:
            print("[funds] 이번 주 복습은 이미 보냄")
            return 0
        since = (today - dt.timedelta(days=6)).isoformat()
        items = [(p, parse(path(p).read_text(encoding="utf-8")))
                 for p in plan if state["sent"].get(p["slug"], "") >= since]
        if not items:
            print("[funds] 복습할 편이 없음")
            return 0
        messages, note = [recap_html(items)], ""

    for m in messages:
        print(m + "\n")
    print(note)
    if not send:
        return 0
    for i, m in enumerate(messages):
        if not _send(channel, m):
            if i == 0:
                return 1  # 아무것도 안 나갔으므로 다음 tick 이 다시 시도
            _send(owner, f"⚠️ 펀드 딥다이브가 {i}/{len(messages)}번째까지만 발송됐습니다.")
            break
    if kind == "deep":
        state["sent"][item["slug"]] = today.isoformat()
    else:
        state["recaps"][week] = today.isoformat()
    save_state(state)  # 채널에 나간 순간 기록 → 같은 편이 두 번 가지 않게
    if note:
        _send(owner, note)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["deep", "recap", "test"])
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--force", action="store_true")
    ns = ap.parse_args()
    sys.exit(run(ns.kind, ns.send, ns.force))
