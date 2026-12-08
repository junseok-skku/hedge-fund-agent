"""스냅샷의 Market Color 를 텔레그램으로 전송.

환경변수
  TELEGRAM_BOT_TOKEN  (필수) @BotFather 에서 받은 토큰
  TELEGRAM_CHAT_ID    (선택) 없으면 봇에게 마지막으로 메시지를 보낸 채팅으로 자동 전송
  PAGES_URL           (선택) 전체 대시보드 링크
  SESSION_LABEL       (선택) 예: "Morning (US close)"
실행: python scripts/notify_telegram.py
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
API = f"https://api.telegram.org/bot{TOKEN}"


def md_to_tg(md: str) -> str:
    """간단 마크다운 → 텔레그램 HTML."""
    out = []
    for line in md.splitlines():
        t = html.escape(line.rstrip())
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"(^|\s)_(.+?)_(?=\s|$)", r"\1<i>\2</i>", t)
        if re.match(r"^#{1,3}\s", t):
            t = "\n<b>" + re.sub(r"</?b>", "", re.sub(r"^#{1,3}\s", "", t)) + "</b>"
        elif re.match(r"^\s*[-*]\s", t):
            t = "• " + re.sub(r"^\s*[-*]\s", "", t)
        elif t.startswith("&gt; "):
            t = "<i>" + t[5:] + "</i>"
        out.append(t)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def chunks(text: str, n: int = 3900):
    buf = ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > n:
            yield buf
            buf = ""
        buf += line + "\n"
    if buf.strip():
        yield buf


def resolve_chat_id() -> str | None:
    cid = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if cid:
        return cid
    r = requests.get(f"{API}/getUpdates", timeout=20).json()
    for u in reversed(r.get("result", [])):
        msg = u.get("message") or u.get("channel_post") or {}
        if msg.get("chat", {}).get("id"):
            print(f"[telegram] chat id auto-detected: {msg['chat']['id']} (TELEGRAM_CHAT_ID 로 고정 권장)")
            return str(msg["chat"]["id"])
    print("[telegram] chat id 없음 — 텔레그램에서 봇에게 /start 를 먼저 보내세요.")
    return None


def main() -> int:
    if not TOKEN:
        print("[telegram] TELEGRAM_BOT_TOKEN 미설정 — 전송 생략")
        return 0
    chat = resolve_chat_id()
    if not chat:
        return 1
    data = json.loads((ROOT / "site" / "data" / "api_color.json").read_text(encoding="utf-8"))
    label = os.getenv("SESSION_LABEL", "Market Color")
    body = f"<b>📊 {html.escape(label)}</b>\n" + md_to_tg(data.get("markdown", ""))
    url = os.getenv("PAGES_URL", "").strip()
    if url:
        body += f'\n\n👉 <a href="{html.escape(url)}">전체 대시보드 (차트·워치리스트·수급·노트)</a>'
    # 여러 곳으로 발송: 콤마 구분 (개인 chat id, 채널 @username 등)
    for target in [c.strip() for c in chat.split(",") if c.strip()]:
        for part in chunks(body):
            r = requests.post(f"{API}/sendMessage", timeout=20, data={
                "chat_id": target, "text": part, "parse_mode": "HTML", "disable_web_page_preview": "true",
            })
            if not r.ok:  # HTML 파싱 실패 시 plain text 로 재시도
                r = requests.post(f"{API}/sendMessage", timeout=20,
                                  data={"chat_id": target, "text": re.sub(r"<[^>]+>", "", html.unescape(part))})
            if not r.ok:
                print(f"[telegram] {target} 발송 실패: {r.text[:200]}")
                break
        else:
            print(f"[telegram] sent → {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
