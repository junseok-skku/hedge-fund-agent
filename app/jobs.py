"""스케줄 작업 CLI (GitHub Actions 에서 실행).

  python -m app.jobs session preopen|lunch|close|auto [--no-wait] [--no-send]
  python -m app.jobs session h10|h11|h13|h14|h15|hourly [--no-wait] [--no-send]   # 장중 매시 노트 (무음)
  python -m app.jobs alerts [--dry]
  python -m app.jobs screens        # 스크리너만 갱신

session: (preopen 은 스크리너 먼저 갱신) → 목표 시각 직전까지 대기 → 다이제스트 생성 → 정각 발송 → archive/ 저장
GitHub Actions 크론은 5~30분씩 늦게 시작하는 경우가 많아, 워크플로를 일찍 시작시키고 여기서 정각까지 기다린다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import logging
import sys
import time

from . import archive as A
from . import digest as D
from . import hourly as HR
from . import telegram as T

log = logging.getLogger("jobs")
KST = dt.timezone(dt.timedelta(hours=9))
BUILD_LEAD_MIN = {"preopen": 12, "lunch": 12, "close": 8}  # 최신 Gemini 모델 응답 대기 여유
# close 는 15:52 수집: 시세가 약 20분 늦어 15:48 에 모으면 동시호가 전 지수가 '마감'으로 나간다 (12/22 5,158 vs 실제 5,173)
HOURLY_LEAD_MIN = 10
HOURLY_STALE_MIN = 25  # 정각보다 이만큼 늦게 시작하면 이미 지난 정보라 발송 생략


def _now():
    return dt.datetime.now(KST)


def _sleep_until(t: dt.datetime, why: str) -> None:
    sec = (t - _now()).total_seconds()
    if sec > 0:
        print(f"[jobs] {why}: {t:%H:%M} KST 까지 {sec / 60:.1f}분 대기")
        time.sleep(sec)


def auto_session(now: dt.datetime) -> str:
    h = now.hour + now.minute / 60
    return "preopen" if h < 10 else "lunch" if h < 14 else "close"


def update_screens() -> list[str]:
    """스크리너 갱신 → archive 저장 → 신규 진입 종목 HTML 줄 반환."""
    from .analysis import screener

    today = _now().strftime("%Y-%m-%d")
    try:
        sc = screener.all_screens()
    except Exception as e:  # noqa: BLE001
        log.warning("screener failed: %s", e)
        return []
    if not (sc.get("US") or sc.get("KR")):
        return []
    prev = A.previous_screens(today)
    A.save_screens(sc, today)
    new = A.new_entrants(sc, prev)
    if not new:
        return []
    out = ["\n<b>🧪 스크리너 신규 진입</b>"]
    for style, picks in list(new.items())[:6]:
        out.append(f"• {html.escape(style)}: " + ", ".join(html.escape(p.get("name") or p["symbol"]) for p in picks[:4]))
    return out


def update_daily(close: dict | None = None) -> None:
    """일별 확정 시계열 갱신. close: 마감 다이제스트의 metrics → 오늘 행을 잠정치로 추가."""
    from . import service as S

    today = _now().strftime("%Y-%m-%d")
    try:
        rows = [r for r in S.kr_daily() if r["date"] < today]
        if close and close.get("kospi"):
            rows.append({"date": today, "close": close["kospi"], "chg": close.get("kospi_chg"), "prov": True,
                         **({"foreign": close.get("foreign_kospi_eok"), "inst": close.get("inst_kospi_eok"),
                             "retail": close.get("retail_kospi_eok")} if close.get("foreign_date") == today else {})})
        A.save_daily(rows)
    except Exception as e:  # noqa: BLE001
        log.warning("daily series update failed: %s", e)


def run_session(session: str, wait: bool = True, send: bool = True, force: bool = False, note: str = "") -> int:
    now = _now()
    if session == "auto":
        session = auto_session(now)
    today = now.strftime("%Y-%m-%d")
    done = A.session_done(today, session)
    if done and not force:
        print(f"[jobs] {today} {session} 이미 처리됨 ({done}) — 생략 (재발송은 force)")
        return 0
    hh, mm = D.SESSIONS[session]["time"]
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    extra = update_screens() if session == "preopen" else []
    if wait:
        _sleep_until(target - dt.timedelta(minutes=BUILD_LEAD_MIN[session]), "데이터 수집 시작")
    link = T.pages_url() or None
    dg = D.build(session, extra=extra, link=link)
    if session != "preopen" and not dg["kr_open"]:
        print(f"[jobs] 오늘 한국장 휴장 — {session} 발송 생략")
        A.mark(today, session, "skipped-holiday")
        return 0
    if wait:
        _sleep_until(target, "발송")
    if note:  # 정정·재발송 안내 한 줄 (맨 위)
        dg["telegram_html"] = f"📌 <i>{html.escape(note)}</i>\n\n" + dg["telegram_html"]
    print(dg["telegram_html"])
    ok = T.send(dg["telegram_html"]) if send else False
    A.save(dg)
    update_daily(dg["metrics"] if session == "close" else None)
    if send:
        A.mark(today, session, "sent" if ok else "send-failed")
    if session == "close" and _now().weekday() == 4:  # 금요일: 주간 정리
        wk = D.weekly(A.index(), link=link, daily=A.daily())
        if wk:
            if send:
                T.send(wk["telegram_html"])
            A.save(wk)
    return 0


def run_hourly(slot: str, wait: bool = True, send: bool = True, force: bool = False, note: str = "") -> int:
    """장중 매시 노트 (무음 발송). slot: h10|h11|h13|h14|h15|hourly(지금 시각 기준)."""
    now = _now()
    if slot == "hourly":
        slot = HR.slot_for(now) or ""
        if not slot:
            print(f"[hourly] {now:%H:%M} 은 장중 슬롯(10·11·13·14·15시 ±25분)이 아님 — 생략")
            return 0
    today = now.strftime("%Y-%m-%d")
    done = A.session_done(today, slot)
    if done and not force:
        print(f"[hourly] {today} {slot} 이미 처리됨 ({done}) — 생략")
        return 0
    hh, mm = HR.SLOTS[slot]
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if not force and now > target + dt.timedelta(minutes=HOURLY_STALE_MIN):
        print(f"[hourly] {slot} 정각보다 {(now - target).seconds // 60}분 늦음 — 생략")
        A.mark(today, slot, "skipped-late")
        return 0
    if wait:
        _sleep_until(target - dt.timedelta(minutes=HOURLY_LEAD_MIN), "데이터 수집 시작")
    dg = HR.build(slot, link=T.pages_url() or None)
    if not dg["kr_open"]:
        print(f"[hourly] 오늘 한국장 휴장 — {slot} 생략")
        A.mark(today, slot, "skipped-holiday")
        return 0
    if wait:
        _sleep_until(target, "발송")
    if note:
        dg["telegram_html"] = f"📌 <i>{html.escape(note)}</i>\n\n" + dg["telegram_html"]
    print(dg["telegram_html"])
    ok = T.send(dg["telegram_html"], silent=True) if send else False
    A.save(dg)
    if not A.daily():  # 첫 도입 시 한 번만 — 평소에는 세션(08·12·16시)이 갱신
        update_daily()
    if send:
        A.mark(today, slot, "sent" if ok else "send-failed")
    return 0


def run_alerts(dry: bool = False) -> int:
    from . import alerts

    res = alerts.run(dry=dry)
    if not res:
        print("[alerts] 새 알림 없음")
        return 0
    msg, silent = res
    print(msg)
    if not dry:
        T.send(msg, silent=silent)
    return 0


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("session")
    s.add_argument("which", nargs="?", default="auto", choices=["auto", *D.SESSIONS, "hourly", *HR.SLOTS])
    s.add_argument("--no-wait", action="store_true")
    s.add_argument("--no-send", action="store_true")
    s.add_argument("--force", action="store_true", help="이미 발송한 세션도 다시 실행")
    s.add_argument("--note", default="", help="메시지 맨 위에 붙일 안내 한 줄")
    a = sub.add_parser("alerts")
    a.add_argument("--dry", action="store_true")
    sub.add_parser("screens")
    sub.add_parser("weekly")
    sub.add_parser("llmtest")
    sub.add_parser("tgtest")
    sub.add_parser("tgfind")
    sub.add_parser("tgwelcome")
    sub.add_parser("dataprobe")
    rp = sub.add_parser("tgrepost")
    rp.add_argument("date")
    rp.add_argument("session")
    d_ = sub.add_parser("tgdelete")
    d_.add_argument("ids", nargs="*", type=int)
    ns = ap.parse_args(argv)
    if ns.cmd == "session" and (ns.which == "hourly" or ns.which in HR.SLOTS):
        return run_hourly(ns.which, wait=not ns.no_wait, send=not ns.no_send, force=ns.force, note=ns.note)
    if ns.cmd == "session":
        return run_session(ns.which, wait=not ns.no_wait, send=not ns.no_send, force=ns.force, note=ns.note)
    if ns.cmd == "alerts":
        return run_alerts(ns.dry)
    if ns.cmd == "tgdelete":  # 채널에서 봇이 올린 글 삭제
        T.delete_channel_messages(ns.ids)
        return 0
    if ns.cmd == "tgrepost":  # 아카이브 세션을 채널에만 다시 올림 (맨 위에 안내 한 줄)
        e = A.load(ns.date, ns.session)
        if not e:
            print(f"[tgrepost] {ns.date} {ns.session} 없음")
            return 1
        hh, mm = D.SESSIONS[ns.session]["time"] if ns.session in D.SESSIONS else HR.SLOTS.get(ns.session, (16, 0))
        when = "오늘" if ns.date == _now().strftime("%Y-%m-%d") else f"{ns.date[5:7]}/{ns.date[8:]}"
        ampm = "오전" if hh < 12 else "낮" if hh == 12 else "오후"
        note = f"📌 <i>채널 개설 전, {when} {ampm} {hh if hh <= 12 else hh - 12}시에 나간 {e.get('title', '')} 입니다.</i>"
        return 0 if T.send(note + "\n\n" + D.entry_html(e, link=T.pages_url() or None), channels_only=True) else 1
    if ns.cmd == "dataprobe":  # 원/달러·EWY 등 원본 시세 점검용 (데이터 이상치 조사)
        import yfinance as yf
        from .data import us_market as US
        syms = ("KRW=X", "EWY", "^KS11", "^GSPC", "SPY", "NVDA", "005930.KS", "ES=F", "^TNX")
        hist = US.history(syms, "3mo")
        for sym in syms:
            df = hist.get(sym)
            print(f"[probe] {sym} via history(): " + ("none" if df is None else df["Close"].tail(6).round(2).to_string().replace("\n", " | ")))
            try:
                t = yf.Ticker(sym)
                h = t.history(period="10d", interval="1d", auto_adjust=False)["Close"].tail(6).round(2)
                print(f"[probe] {sym} via Ticker.history: " + h.to_string().replace("\n", " | "))
                fi = t.fast_info
                t0 = time.monotonic()
                print(f"[probe] {sym} fast_info last={fi.get('lastPrice')} prev={fi.get('previousClose')} regPrev={fi.get('regularMarketPreviousClose')} ({time.monotonic() - t0:.1f}s)")
            except Exception as e:  # noqa: BLE001
                print(f"[probe] {sym} ticker failed: {e}")
        for r in US.quote_table({"KRW=X": "USD/KRW", "^KS11": "KOSPI", "^KQ11": "KOSDAQ", "^GSPC": "S&P", "EWY": "EWY", "ES=F": "ES"}):
            print(f"[probe] quote_table {r['symbol']}: last={r.get('last')} chg_pct={r.get('chg_pct')}")
        return 0
    if ns.cmd == "tgwelcome":  # 채널 환영 메시지 올리고 고정
        return 0 if T.post_welcome() else 1
    if ns.cmd == "tgfind":  # 봇이 관리자로 추가된 채널/그룹의 chat id 찾기 (비공개 채널용)
        found = T.find_channels()
        for cid, kind, title in found:
            print(f"[tgfind] {kind} id={cid} title={title}")
        for t in T.targets():
            if t.startswith(("-", "@")):
                r = T.requests.get(f"{T._api()}/getChat", params={"chat_id": t}, timeout=20).json()
                pin = (r.get("result") or {}).get("pinned_message") or {}
                print(f"[tgfind] {t} ok={r.get('ok')} pinned={pin.get('message_id')} {(pin.get('text') or '')[:25]!r} {r.get('description', '')}")
        if not found:
            print("[tgfind] 채널을 못 찾음: 봇을 채널 관리자로 추가한 뒤(24시간 이내) 채널에 아무 글이나 하나 올리고 다시 실행")
        return 0
    if ns.cmd == "tgtest":  # 채널/친구 추가 후 연결 확인용
        ok = T.send("✅ <b>Desk Market Color</b> 연결 테스트\n매일 평일 08:00 Pre-Open · 12:00 Lunch · 16:00 Close 에 마켓 칼라가 올라옵니다.\n"
                    + (f'<a href="{T.pages_url()}">대시보드 보기</a>' if T.pages_url() else ""), silent=True)
        return 0 if ok else 1
    if ns.cmd == "llmtest":
        from .analysis.desk_llm import call_llm
        t0 = time.monotonic()
        txt, eng = call_llm("한 문장으로 답해: 오늘 KOSPI 가 1% 올랐고 외국인이 5천억 순매수했다. 데스크 한 줄 코멘트는?\nDATA:\n", {"kospi_chg": 1.0})
        print(f"[llmtest] engine={eng} ({time.monotonic() - t0:.0f}s)\n{txt}")
        return 0 if txt else 1
    if ns.cmd == "weekly":
        wk = D.weekly(A.index(), link=T.pages_url() or None, daily=A.daily())
        if wk:
            T.send(wk["telegram_html"])
            A.save(wk)
        return 0
    print(update_screens())
    return 0


if __name__ == "__main__":
    sys.exit(main())
