"""텔레그램 발송 공용 모듈.

환경변수
  TELEGRAM_BOT_TOKEN  @BotFather 토큰 (없으면 발송 생략)
  TELEGRAM_CHAT_ID    콤마 구분 여러 곳 가능 (개인 chat id, 채널 @username). 없으면 getUpdates 로 자동 탐지
"""
from __future__ import annotations

import html
import logging
import os
import re

import requests

log = logging.getLogger(__name__)


def _token() -> str:
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def _api() -> str:
    return f"https://api.telegram.org/bot{_token()}"


def chunks(text: str, n: int = 3900):
    buf = ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > n:
            yield buf
            buf = ""
        buf += line + "\n"
    if buf.strip():
        yield buf


def targets() -> list[str]:
    cid = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not cid:
        try:
            r = requests.get(f"{_api()}/getUpdates", timeout=20).json()
            for u in reversed(r.get("result", [])):
                msg = u.get("message") or u.get("channel_post") or {}
                if msg.get("chat", {}).get("id"):
                    cid = str(msg["chat"]["id"])
                    print(f"[telegram] chat id auto-detected: {cid}")
                    break
        except Exception as e:  # noqa: BLE001
            log.warning("getUpdates failed: %s", e)
    return [c.strip() for c in cid.split(",") if c.strip()]


def find_channels() -> list[tuple[str, str, str]]:
    """최근 24시간 업데이트에서 봇이 들어간 채널·그룹의 (id, 종류, 이름). 개인 채팅은 제외(로그가 공개라서).
    offset 을 주지 않으므로 업데이트를 소비하지 않는다."""
    out: dict[str, tuple[str, str, str]] = {}
    try:
        r = requests.get(f"{_api()}/getUpdates", timeout=20).json()
        if not r.get("ok"):
            print(f"[telegram] getUpdates 실패: {r.get('description')}")
        for u in r.get("result", []):
            for key in ("my_chat_member", "channel_post", "edited_channel_post", "message"):
                chat = (u.get(key) or {}).get("chat") or {}
                if chat.get("type") in ("channel", "group", "supergroup") and chat.get("id"):
                    out[str(chat["id"])] = (str(chat["id"]), chat["type"], chat.get("title", ""))
    except Exception as e:  # noqa: BLE001
        print(f"[telegram] getUpdates 오류: {e}")
    return list(out.values())


def send(text_html: str, silent: bool = False) -> bool:
    """HTML 메시지 발송 (4096자 제한 → 자동 분할, HTML 파싱 실패 시 plain text 재시도)."""
    if not _token():
        print("[telegram] TELEGRAM_BOT_TOKEN 미설정 — 발송 생략")
        print(text_html)
        return False
    tg = targets()
    if not tg:
        print("[telegram] chat id 없음 — 봇에게 /start 를 먼저 보내세요.")
        return False
    ok_all = True
    for target in tg:
        for part in chunks(text_html):
            data = {"chat_id": target, "text": part, "parse_mode": "HTML",
                    "disable_web_page_preview": "true", "disable_notification": "true" if silent else "false"}
            r = requests.post(f"{_api()}/sendMessage", timeout=20, data=data)
            if not r.ok:
                log.warning("HTML send failed (%s) → plain retry", r.text[:200])
                r = requests.post(f"{_api()}/sendMessage", timeout=20, data={
                    "chat_id": target, "text": re.sub(r"<[^>]+>", "", html.unescape(part)),
                    "disable_notification": data["disable_notification"]})
            if not r.ok:
                print(f"[telegram] {target} 발송 실패: {r.text[:200]}")
                ok_all = False
                break
        else:
            print(f"[telegram] sent → {target}")
    return ok_all


def pages_url() -> str:
    url = os.getenv("PAGES_URL", "").strip()
    if not url and os.getenv("GITHUB_REPOSITORY"):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
        url = f"https://{owner.lower()}.github.io/{repo}/"
    return url
