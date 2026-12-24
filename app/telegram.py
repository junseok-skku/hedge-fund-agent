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


WELCOME_HTML = """👋 <b>J’s Market Color 에 오신 걸 환영합니다</b>

글로벌 IB 세일즈&amp;트레이딩 데스크의 <b>"마켓 칼라"</b> 스타일로, 오늘 시장에서 <b>무엇이 · 왜 · 누구 돈으로</b> 움직였는지 짧게 정리해 드리는 채널입니다.

🌅 <b>평일 08:00 Pre-Open</b>
밤사이 미국장 · 금리 · 환율, 월가 투자의견 변화, 한국장 read-across

🍱 <b>12:00 Lunch</b>
오전장 흐름, 강세·약세 종목, 선물·환율

🔔 <b>16:00 Close</b>
마감 정리, 외국인·기관·개인 수급, 내일 일정, 외국계 하우스 코멘트

📅 <b>금요일 16:00 Weekly Wrap</b> 한 주 정리
<i>(한국 휴장일에는 Lunch · Close 쉬어요)</i>

📊 차트 · 스크리너 · 지난 칼라 아카이브는 대시보드에서
{link}

ℹ️ 공개된 시장 데이터와 뉴스를 바탕으로 정리합니다. 공부·참고용이며 <b>투자 권유가 아닙니다.</b>"""


def _is_channel(target: str) -> bool:
    return target.startswith(("-", "@"))


def post_welcome() -> bool:
    """채널(id 가 -100… 또는 @… 인 대상)에 환영 메시지. 이미 고정된 환영 메시지가 있으면 그 글을 수정(고정 유지),
    없으면 새로 올리고 상단 고정."""
    link = pages_url()
    text = WELCOME_HTML.replace("{link}", f'<a href="{link}">{link}</a>' if link else "")
    ok_all = True
    for target in [t for t in targets() if _is_channel(t)]:
        try:
            pin = (requests.get(f"{_api()}/getChat", params={"chat_id": target}, timeout=20)
                   .json().get("result", {}).get("pinned_message") or {})
        except Exception as e:  # noqa: BLE001
            print(f"[telegram] getChat 오류: {e}")
            pin = {}
        print(f"[telegram] pinned now: message {pin.get('message_id')} ({(pin.get('text') or '')[:20]!r})")
        if "환영합니다" in (pin.get("text") or ""):
            e = requests.post(f"{_api()}/editMessageText", timeout=20, data={
                "chat_id": target, "message_id": pin["message_id"], "text": text, "parse_mode": "HTML",
                "disable_web_page_preview": "true"})
            if e.ok or "not modified" in e.text:
                print(f"[telegram] welcome edited → {target} (message {pin['message_id']})")
                continue
            print(f"[telegram] 수정 실패 → 새로 올림: {e.text[:200]}")
        r = requests.post(f"{_api()}/sendMessage", timeout=20, data={
            "chat_id": target, "text": text, "parse_mode": "HTML",
            "disable_web_page_preview": "true", "disable_notification": "true"})
        if not r.ok:
            print(f"[telegram] {target} 환영 메시지 실패: {r.text[:200]}")
            ok_all = False
            continue
        mid = r.json()["result"]["message_id"]
        print(f"[telegram] welcome sent → {target} (message {mid})")
        p = requests.post(f"{_api()}/pinChatMessage", timeout=20, data={
            "chat_id": target, "message_id": mid, "disable_notification": "true"})
        print(f"[telegram] pin → {'ok' if p.ok else 'failed: ' + p.text[:200]}")
    return ok_all


def delete_channel_messages(ids: list[int]) -> None:
    """채널에서 봇이 올린 글 삭제 (예: 예전 환영 메시지)."""
    for target in [t for t in targets() if _is_channel(t)]:
        for mid in ids:
            r = requests.post(f"{_api()}/deleteMessage", timeout=20, data={"chat_id": target, "message_id": mid})
            print(f"[telegram] delete {target} message {mid} → {'ok' if r.ok else r.text[:150]}")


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


def send(text_html: str, silent: bool = False, channels_only: bool = False) -> bool:
    """HTML 메시지 발송 (4096자 제한 → 자동 분할, HTML 파싱 실패 시 plain text 재시도)."""
    if not _token():
        print("[telegram] TELEGRAM_BOT_TOKEN 미설정 — 발송 생략")
        print(text_html)
        return False
    tg = targets()
    if not tg:
        print("[telegram] chat id 없음 — 봇에게 /start 를 먼저 보내세요.")
        return False
    if channels_only:
        tg = [t for t in tg if _is_channel(t)]
    ok_all = True
    for target in tg:
        body = text_html
        if _is_channel(target):  # 채널(구독자용)에는 내부 정보(engine 줄)를 빼고 보냄
            body = re.sub(r"\n?<i>engine: [^<]*</i>", "", body)
        for part in chunks(body):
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


def send_photo(png: bytes, caption_html: str, silent: bool = False) -> bool:
    """사진 + 설명. 설명이 한도(1,024자)를 넘거나 사진이 실패하면 글은 따로 보낸다."""
    if not _token() or not targets():
        return send(caption_html, silent=silent)
    fits = len(html.unescape(re.sub(r"<[^>]+>", "", caption_html))) <= 1000
    ok_all = True
    for target in targets():
        data = {"chat_id": target, "disable_notification": "true" if silent else "false"}
        if fits:
            data.update(caption=caption_html, parse_mode="HTML")
        r = requests.post(f"{_api()}/sendPhoto", timeout=60, data=data, files={"photo": ("ficc.png", png, "image/png")})
        if not r.ok:
            log.warning("photo failed (%s) → text only", r.text[:200])
        if not (r.ok and fits):
            t = requests.post(f"{_api()}/sendMessage", timeout=20, data={"chat_id": target, "text": caption_html, "parse_mode": "HTML",
                                                                          "disable_web_page_preview": "true", "disable_notification": "true" if r.ok else data["disable_notification"]})
            if not t.ok:
                print(f"[telegram] {target} 발송 실패: {t.text[:200]}")
                ok_all = False
                continue
        print(f"[telegram] sent → {target}")
    return ok_all


def pages_url() -> str:
    url = os.getenv("PAGES_URL", "").strip()
    if not url and os.getenv("GITHUB_REPOSITORY"):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
        url = f"https://{owner.lower()}.github.io/{repo}/"
    return url
