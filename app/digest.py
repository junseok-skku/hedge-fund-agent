"""텔레그램 3회 다이제스트 (08:00 Pre-Open / 12:00 Lunch / 16:00 Close).

원칙: '정보 나열'이 아니라 '읽고 바로 써먹을 수 있는' 형태.
  1) 맨 위 한 줄 콜(Call) — 오늘/지금 시장을 한 문장으로
  2) Key Takeaways 3개 — 무엇이, 누가, 왜 (LLM 있으면 데스크 톤으로, 없으면 규칙 기반)
  3) 섹션별 핵심만 3~5줄 + 링크
"""
from __future__ import annotations

import datetime as dt
import logging
import re

from . import config as C
from . import service as S
from .analysis import market_color as MC
from .analysis import open_model as OM
from .analysis.desk_llm import call_llm
from .data import calendar as CAL
from .data import news as N

log = logging.getLogger(__name__)
KST = dt.timezone(dt.timedelta(hours=9))
SESSIONS = {
    "preopen": {"title": "🌅 Pre-Open Color", "time": (8, 0)},
    "lunch": {"title": "🍱 Lunch Digest", "time": (12, 0)},
    "close": {"title": "🔔 Korea Close Wrap", "time": (16, 0)},
}
WD = "월화수목금토일"


def _r(rows, sym):
    return next((r for r in rows or [] if r.get("symbol") == sym), {})


def _p(v, d=1):
    return "—" if v is None else f"{v:+.{d}f}%"


def _arrow(v):
    return "▲" if (v or 0) > 0 else "▼" if (v or 0) < 0 else "■"


def kr_traded_today(kr_ov: dict) -> bool:
    """오늘 한국장이 열렸는지. 데이터가 아예 없으면(조회 실패) 열린 것으로 간주해 발송은 유지."""
    k = _r(kr_ov.get("indices"), "^KS11")
    return not k.get("asof") or k.get("asof") == dt.datetime.now(KST).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# 데이터 수집
# ---------------------------------------------------------------------------
def collect(session: str) -> dict:
    us_ov = S.us_overview()
    us_wl = S.us_watchlist()
    kr_ov = S.kr_overview()
    kr_wl = S.kr_watchlist()
    st = S.street(7)
    # 점심·마감은 새로 계산하지 않고 아침에 실제로 낸 예상과 비교한다
    imp = S.korea_implied() if session == "preopen" else S.morning_implied(dt.datetime.now(KST).strftime("%Y-%m-%d"))
    hours = {"preopen": 14, "lunch": 5, "close": 6}[session]
    us_news = N.collect(tuple(C.US_NEWS_FEEDS.items()), hours=hours, limit=40)
    kr_news = N.collect(tuple(C.KR_NEWS_FEEDS.items()), hours=hours, limit=40)
    events = CAL.upcoming(hours=20 if session != "close" else 16)
    return dict(us_ov=us_ov, us_wl=us_wl, kr_ov=kr_ov, kr_wl=kr_wl, st=st, imp=imp,
                us_news=us_news, kr_news=kr_news, events=events)


def metrics(d: dict) -> dict:
    ix, mac, kix = d["us_ov"]["indices"], d["us_ov"]["macro"], d["kr_ov"]["indices"]
    fl = (d["kr_ov"].get("market_flows") or {}).get("KOSPI") or []
    tnx = _r(mac, "^TNX")
    return {
        "regime": MC.regime(d["us_ov"]),
        "spx": _r(ix, "^GSPC").get("chg_pct"), "ndx": _r(ix, "^NDX").get("chg_pct"), "sox": _r(ix, "^SOX").get("chg_pct"),
        "vix": _r(ix, "^VIX").get("last"), "us10y": tnx.get("last"),
        "us10y_bp": (tnx.get("chg") or 0) * 100 if tnx.get("chg") is not None else None,
        "usdkrw": _r(mac, "KRW=X").get("last"), "usdkrw_chg": _r(mac, "KRW=X").get("chg_pct"),
        "kospi": _r(kix, "^KS11").get("last"), "kospi_chg": _r(kix, "^KS11").get("chg_pct"),
        "kosdaq_chg": _r(kix, "^KQ11").get("chg_pct"),
        "kospi_implied": d["imp"].get("kospi_implied_pct"),
        "implied_model": d["imp"].get("model"), "ewy_pct": d["imp"].get("ewy_pct"),
        "foreign_kospi_eok": fl[-1].get("외국인합계") if fl else None,
        "inst_kospi_eok": fl[-1].get("기관합계") if fl else None,
        "retail_kospi_eok": fl[-1].get("개인") if fl else None,
        "foreign_date": fl[-1].get("date") if fl else None,
        "es_fut": _r(d["us_ov"]["futures"], "ES=F").get("chg_pct"),
    }


# ---------------------------------------------------------------------------
# 섹션 빌더
# ---------------------------------------------------------------------------
def _flow_names(wl, keys, n=4, kr=False):
    out = []
    for r in wl:
        sc = r.get("scores") or {}
        if not sc:
            continue
        k = max(sc, key=sc.get)
        if sc[k] >= 1.5 and k in keys:
            nm = r["name"] if kr else r["symbol"]
            out.append((keys[k], f"{nm} {_p(r.get('chg_pct'))}"))
    grouped: dict = {}
    for lab, s in out:
        grouped.setdefault(lab, []).append(s)
    return [f"• <b>{lab}</b>: " + ", ".join(v[:n]) for lab, v in grouped.items()]


def _events_lines(events, n=5):
    return [f"• {e['time']} {e['flag']} {e['title']}" + (f" (예상 {e['forecast']} / 이전 {e['previous']})" if e['forecast'] else "")
            for e in events[:n]]


def _top_movers(wl, n=3, kr=False):
    v = [r for r in wl if r.get("chg_pct") is not None]
    v.sort(key=lambda r: r["chg_pct"], reverse=True)
    f = (lambda r: f"{r['name'] if kr else r['symbol']} {_p(r['chg_pct'])}")
    return ", ".join(map(f, v[:n])), ", ".join(map(f, v[::-1][:n]))


def rule_takeaways(session: str, d: dict, m: dict) -> list[str]:
    t = []
    if session == "preopen":
        if m["kospi_implied"] is not None:
            t.append(OM.text(m["kospi_implied"]))
        if m["sox"] is not None and abs(m["sox"]) >= 1:
            t.append(f"SOX {m['sox']:+.1f}% → 삼성전자·SK하이닉스 {'외인 바스켓 매수' if m['sox'] > 0 else '매도/헤지'} 플로우 주목")
        if m["us10y_bp"] is not None and abs(m["us10y_bp"]) >= 5:
            t.append(f"미 10년물 {m['us10y_bp']:+.0f}bp → {'성장주 부담' if m['us10y_bp'] > 0 else '성장주 우호'}")
        if m["usdkrw_chg"] is not None and abs(m["usdkrw_chg"]) >= 0.4:
            t.append(f"원/달러 {m['usdkrw_chg']:+.2f}% → 외인 현물 {'매도 압력' if m['usdkrw_chg'] > 0 else '유입 우호'}")
        if d["events"]:
            e = d["events"][0]
            t.append(f"오늘 핵심 일정: {e['time']} {e['title']}")
    elif session == "lunch":
        if m["kospi_chg"] is not None:
            t.append(f"KOSPI 오전 {m['kospi_chg']:+.2f}% / KOSDAQ {_p(m['kosdaq_chg'], 2)}" +
                     (f" — 아침 예상({m['kospi_implied']:+.1f}%) 대비 {'강함' if m['kospi_chg'] > m['kospi_implied'] else '약함'}"
                      if m["kospi_implied"] is not None else ""))
        up, dn = _top_movers(d["kr_wl"], kr=True)
        t.append(f"워치리스트 강세: {up} / 약세: {dn}")
        if m["es_fut"] is not None:
            t.append(f"미 선물(ES) {m['es_fut']:+.2f}%, 원/달러 {_p(m['usdkrw_chg'], 2)} — 오후 외인 방향성 변수")
    else:
        if m["kospi_chg"] is not None:
            fx = (f", 외인 {m['foreign_kospi_eok']:+,.0f}억 · 기관 {m['inst_kospi_eok'] or 0:+,.0f}억 · 개인 {m['retail_kospi_eok'] or 0:+,.0f}억"
                  if m["foreign_kospi_eok"] is not None else "")
            t.append(f"KOSPI {m['kospi_chg']:+.2f}% 마감{fx}")
        ft = d["kr_ov"].get("foreign_top") or {}
        if ft.get("buy"):
            t.append("외인 순매수 상위: " + ", ".join(x["name"] for x in ft["buy"][:3]) +
                     " / 순매도: " + ", ".join(x["name"] for x in ft["sell"][:3]))
        cover = [r["name"] for r in d["kr_wl"] if (r.get("scores") or {}).get("foreign_short_cover", 0) >= 1.5]
        if cover:
            t.append("숏커버 성격 상승: " + ", ".join(cover[:4]) + " — 잔고 추이로 지속성 체크")
        if d["events"]:
            t.append(f"오늘 밤 체크: {d['events'][0]['time']} {d['events'][0]['title']}")
    return t[:4] or ["뚜렷한 드라이버 없음 — 종목별 장세"]


def _investor_lines(d: dict, today_only: bool = False) -> list[str]:
    """시장별 외인·기관·개인 순매수. today_only: 장중에 전일 수치가 오늘 것처럼 나가지 않게."""
    today = dt.datetime.now(KST).strftime("%Y-%m-%d")
    out = []
    for mkt, rows in (d["kr_ov"].get("market_flows") or {}).items():
        if rows and (not today_only or rows[-1].get("date") == today):
            x = rows[-1]
            out.append(f"{mkt} 수급(억): 외인 {x.get('외국인합계', 0):+,.0f} · 기관 {x.get('기관합계', 0):+,.0f} · 개인 {x.get('개인', 0):+,.0f}")
    return out


def body_sections(session: str, d: dict, m: dict) -> list[str]:
    L: list[str] = []
    ix, mac = d["us_ov"]["indices"], d["us_ov"]["macro"]
    if session == "preopen":
        L.append("<b>🇺🇸 Overnight</b>")
        L.append(f"S&amp;P {_p(m['spx'])} · NDX {_p(m['ndx'])} · SOX {_p(m['sox'])} · VIX {m['vix'] or 0:.1f}")
        L.append(f"10Y {m['us10y'] or 0:.2f}% ({(m['us10y_bp'] or 0):+.0f}bp) · USDKRW {m['usdkrw'] or 0:,.0f} ({_p(m['usdkrw_chg'], 2)})")
        fl = _flow_names(d["us_wl"], MC.US_LABEL_KEYS | {}, n=4)
        fl = [x for x in fl if "Beta" not in x]
        if fl:
            L.append("\n<b>🔄 US Flow Color</b> <i>(tape-implied)</i>")
            L += fl[:4]
        acts = d["st"].get("us_actions") or []
        if acts:
            L.append("\n<b>🏦 Street</b>")
            for s in acts[:4]:
                act = {"up": "↑Upgrade", "down": "↓Downgrade", "init": "Initiate"}.get(s["action"], s["action"])
                pt = f", PT {s['prior_pt']:,.0f}→{s['pt']:,.0f}" if s.get("pt") and s.get("prior_pt") and s["pt"] != s["prior_pt"] else ""
                L.append(f"• {s['house']} {s['symbol']} {act} {s.get('to_grade') or ''}{pt}")
        ra = []
        for r in d["us_wl"]:
            if r.get("kr_read_across") and abs(r.get("chg_pct") or 0) >= 2:
                ra.append(f"{r['symbol']} {_p(r['chg_pct'])} → {', '.join(x.split(' ', 1)[1] for x in r['kr_read_across'][:2])}")
        if ra:
            L.append("\n<b>🇰🇷 Read-across</b>")
            L += [f"• {x}" for x in ra[:4]]
    elif session == "lunch":
        L.append("<b>🇰🇷 오전 장</b>")
        for r in d["kr_ov"]["indices"][:2]:
            L.append(f"{r['name']} {r.get('last') or 0:,.2f} ({_p(r.get('chg_pct'), 2)})")
        L += _investor_lines(d, today_only=True)
        fl = _flow_names(d["kr_wl"], {"technical": "기술적 돌파/이탈"}, kr=True)
        L += fl
        up, dn = _top_movers(d["kr_wl"], n=4, kr=True)
        L.append(f"• 강세: {up}\n• 약세: {dn}")
        L.append(f"\n<b>🌏 Cross-asset</b>\nES {_p(m['es_fut'], 2)} · NQ {_p(_r(d['us_ov']['futures'], 'NQ=F').get('chg_pct'), 2)} · USDKRW {_p(m['usdkrw_chg'], 2)}")
    else:
        L.append("<b>🇰🇷 마감</b>")
        for r in d["kr_ov"]["indices"][:2]:
            L.append(f"{r['name']} {r.get('last') or 0:,.2f} ({_p(r.get('chg_pct'), 2)})")
        L += _investor_lines(d)
        fl = _flow_names(d["kr_wl"], MC.KR_LABEL_KEYS, kr=True)
        if fl:
            L.append("\n<b>🔄 Flow Color</b>")
            L += fl[:5]
    if d["events"]:
        L.append("\n<b>🗓 Next (KST)</b>")
        L += _events_lines(d["events"])
    hn, seen = [], set()
    for n in N.house_mentions(d["kr_news"] + d["us_news"]):
        if n["title"] not in seen:
            seen.add(n["title"])
            hn.append(n)
    if hn:
        L.append("\n<b>📰 외국계 하우스 코멘트</b>")
        L += [f"• [{'/'.join(n['houses'])}] {n['title']}" for n in hn[:3]]
    return L


DIGEST_TASK = """너는 외국계 IB agency S&T 데스크 세일즈 트레이더다. 아래 DRAFT(규칙 기반)와 DATA를 보고
고객(HF/롱온리)에게 보낼 '{title}'의 맨 위 부분만 써라. 형식(정확히 지켜라):
CALL: <오늘/지금 시장을 한 문장으로, 40자 내외>
1. <핵심 takeaway — 무엇이 움직였고 누가(플로우) 왜, 수치 포함, 60자 이내>
2. <...>
3. <...>
VIEW: <데스크 관점 2문장: 오늘 고객 플로우 예상 또는 포지셔닝 시사점>
규칙: 숫자는 DRAFT/DATA 값만 사용, 새 수치 창작 금지. 한국어, 업계 용어(short covering, real money, beta 등) 허용.
- 수급을 말할 땐 외인만 보지 말고 기관(inst)·개인(retail)이 반대편에서 받았는지까지 함께 본다.
- kospi_implied 는 KOSPI '시가' 예상치(%)다. 절대값 0.5 미만이면 보합권으로 쓰고 방향을 단정하지 마라.
- kospi_implied 와 S&P·SOX 방향이 엇갈리면 이유를 지어내지 말고 '신호가 엇갈린다'고 써라.

DRAFT:
{draft}

DATA:
"""


_NUM = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?")


def _nums(text: str) -> set[str]:
    out = set()
    for t in _NUM.findall(text or ""):
        try:
            v = abs(float(t.replace(",", "").lstrip("+")))
        except ValueError:
            continue
        out.add(f"{v:.2f}")
    return out


def _allowed(*sources) -> set[str]:
    """DATA/DRAFT 에 있는 숫자 + 반올림 변형(정수·소수 1~2자리). 10 미만 정수는 항상 허용(순번·'3일' 등)."""
    ok = {f"{i:.2f}" for i in range(10)}
    for src in sources:
        for t in _NUM.findall(src or ""):
            try:
                v = abs(float(t.replace(",", "").lstrip("+")))
            except ValueError:
                continue
            for nd in (0, 1, 2):
                ok.add(f"{round(v, nd):.2f}")
            ok.add(f"{round(v * 100):.2f}")  # 10Y 0.05 → 5bp 같은 단위 변환
    return ok


def verify_numbers(lines: list[str], allowed: set[str]) -> list[bool]:
    """LLM 문장 속 숫자가 모두 데이터에 있는지 (환각 수치 차단)."""
    return [_nums(x) <= allowed for x in lines]


def _parse_llm(txt: str) -> tuple[str | None, list[str], str | None]:
    call, tk, view = None, [], None
    for line in (txt or "").splitlines():
        s = line.replace("**", "").replace("__", "").strip().lstrip("-• ").strip()
        if s.upper().startswith("CALL:"):
            call = s[5:].strip()
        elif s[:2] in ("1.", "2.", "3.") or s[:3] in ("1) ", "2) ", "3) "):
            tk.append(s[2:].strip(" .)"))
        elif s.upper().startswith("VIEW:"):
            view = s[5:].strip()
    return call, tk[:3], view


def build(session: str, extra: list[str] | None = None, link: str | None = None) -> dict:
    """extra: 본문 끝에 붙일 HTML 줄(스크리너 신규 진입 등), link: 대시보드/아카이브 URL"""
    import html

    d = collect(session)
    if session != "preopen" and not kr_traded_today(d["kr_ov"]):  # 휴장: LLM 호출 전에 중단
        return {"session": session, "kr_open": False}
    m = metrics(d)
    now = dt.datetime.now(KST)
    title = SESSIONS[session]["title"]
    rule_tk = rule_takeaways(session, d, m)
    sections = body_sections(session, d, m) + (extra or [])
    draft = "\n".join(rule_tk) + "\n" + "\n".join(sections)
    payload = {"metrics": m, "us_watchlist": [{k: r.get(k) for k in ("symbol", "chg_pct", "label")} for r in d["us_wl"]],
               "kr_watchlist": [{k: r.get(k) for k in ("name", "chg_pct", "label", "flows")} for r in d["kr_wl"]],
               "headlines": [n["title"] for n in (d["us_news"][:12] + d["kr_news"][:12])]}
    txt, engine = call_llm(DIGEST_TASK.format(title=title, draft=draft), payload)
    call, tk, view = _parse_llm(txt) if txt else (None, [], None)
    if tk:  # 수치 검증: 데이터에 없는 숫자가 들어간 문장은 버리고 규칙 기반 문장으로 대체
        import json as _json
        allowed = _allowed(draft, _json.dumps(payload, ensure_ascii=False, default=str))
        ok = verify_numbers(tk, allowed)
        bad = ok.count(False) + (0 if not call or verify_numbers([call], allowed)[0] else 1)
        if bad:
            log.warning("LLM 수치 검증 실패 %d건 → 해당 문장 제외", bad)
        tk = [x for x, good in zip(tk, ok) if good]
        if call and not verify_numbers([call], allowed)[0]:
            call = None
        if view and not verify_numbers([view], allowed)[0]:
            view = None
        if len(tk) < 2:  # 남은 게 거의 없으면 규칙 기반으로
            tk, call, view = [], None, None
            engine = f"rule-based ({engine} 수치 검증 실패)"
        elif bad:
            engine = f"{engine} · 검증 {bad}건 제외"
    if not tk:
        tk, engine = rule_tk, engine if engine.startswith("rule") else "rule-based"
    if not call:
        call = rule_tk[0]
        if tk is rule_tk and len(tk) > 1:  # 콜과 1번 takeaway 중복 방지
            tk = rule_tk[1:]

    H = [f"<b>{title}</b> | {now:%m/%d}({WD[now.weekday()]}) {now:%H:%M}",
         "━━━━━━━━━━━━",
         f"🎯 <b>{html.escape(call)}</b>  <i>[{m['regime']}]</i>", "",
         "<b>📌 Key Takeaways</b>"]
    H += [f"{i}. {html.escape(x)}" for i, x in enumerate(tk, 1)]
    if view:
        H += ["", f"💬 <i>{html.escape(view)}</i>"]
    H += [""] + sections
    if link:
        H += ["", f'👉 <a href="{html.escape(link)}#color">대시보드</a> · <a href="{html.escape(link)}#archive">아카이브</a> · <a href="{html.escape(link)}#screener">스크리너</a>']
    H.append(f"<i>engine: {html.escape(engine)}</i>")
    tg = "\n".join(H)
    md = (f"## {title} — {now:%Y-%m-%d %H:%M}\n\n**{call}** [{m['regime']}]\n\n### Key Takeaways\n"
          + "\n".join(f"{i}. {x}" for i, x in enumerate(tk, 1))
          + (f"\n\n> {view}" if view else "") + "\n\n### Detail\n"
          + "\n".join(_strip_html(x) for x in sections))
    return {"session": session, "date": now.strftime("%Y-%m-%d"), "generated": now.isoformat(timespec="minutes"),
            "title": title, "call": call, "takeaways": tk, "view": view, "engine": engine,
            "metrics": m, "telegram_html": tg, "markdown": md, "kr_open": kr_traded_today(d["kr_ov"])}


def _md_to_html(md: str) -> str:
    import html
    s = html.escape(md, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<![\w])_(.+?)_(?![\w])", r"<i>\1</i>", s)
    return re.sub(r"(?m)^- ", "• ", s)


def entry_html(e: dict, link: str | None = None) -> str:
    """아카이브 항목 → 텔레그램 HTML. 저장된 원문이 있으면 그대로, 없으면(2026-12-16 이전) 같은 형식으로 재구성."""
    import html
    if e.get("telegram_html"):
        return e["telegram_html"]
    now = dt.datetime.fromisoformat(e["generated"])
    H = [f"<b>{e['title']}</b> | {now:%m/%d}({WD[now.weekday()]}) {now:%H:%M}", "━━━━━━━━━━━━",
         f"🎯 <b>{html.escape(e.get('call') or '')}</b>  <i>[{(e.get('metrics') or {}).get('regime', '')}]</i>", "",
         "<b>📌 Key Takeaways</b>"]
    H += [f"{i}. {html.escape(x)}" for i, x in enumerate(e.get("takeaways") or [], 1)]
    if e.get("view"):
        H += ["", f"💬 <i>{html.escape(e['view'])}</i>"]
    md = e.get("markdown") or ""
    if "### Detail\n" in md:
        H += ["", _md_to_html(md.split("### Detail\n", 1)[1]).strip()]
    if link:
        H += ["", f'👉 <a href="{html.escape(link)}#color">대시보드</a> · <a href="{html.escape(link)}#archive">아카이브</a> · <a href="{html.escape(link)}#screener">스크리너</a>']
    return "\n".join(H)


def _strip_html(s: str) -> str:
    import html
    import re
    s = re.sub(r"</?b>", "**", s)
    s = re.sub(r"</?i>", "_", s)
    return html.unescape(re.sub(r"<[^>]+>", "", s)).replace("• ", "- ")


# ---------------------------------------------------------------------------
# Weekly wrap (금요일 마감 후) — 한 주 동안 데스크 해석이 어떻게 움직였는지
# ---------------------------------------------------------------------------
WEEKLY_TASK = """너는 외국계 IB agency S&T 데스크 세일즈 트레이더다. 이번 주 매일 아침/점심/마감에 보낸 콜(ARCHIVE)과
주간 수치(DRAFT)를 보고 'Weekly Wrap'을 써라. 형식(정확히):
CALL: <이번 주를 한 문장으로>
1. <해석의 흐름: 주초 → 주말로 시장 내러티브가 어떻게 바뀌었나>
2. <수급: 외국인·기관·개인 중 누가 시장을 움직였나, 수치 포함>
3. <우리 아침 콜의 적중/빗나감과 그 이유>
VIEW: <다음 주 체크포인트·포지셔닝 2문장>
규칙: 숫자는 DRAFT/ARCHIVE 값만 사용. 한국어.

DRAFT:
{draft}

DATA:
"""


def weekly(rows: list[dict], link: str | None = None, daily: list[dict] | None = None) -> dict | None:
    import html

    now = dt.datetime.now(KST)
    start = (now - dt.timedelta(days=now.weekday())).strftime("%Y-%m-%d")
    wk = [r for r in rows if r["date"] >= start and r["session"] in SESSIONS]  # 매시 노트는 제외
    closes = [r for r in wk if r["session"] == "close"]
    if not closes:
        return None
    # 확정치(daily.json)가 있으면 그것으로, 없으면 마감 세션에 기록된 값으로
    days_ = [x for x in daily or [] if x["date"] >= start and x.get("chg") is not None] or [
        {"date": r["date"], "chg": r["m"].get("kospi_chg") or 0, "close": r["m"].get("kospi"), "foreign": r["m"].get("foreign_kospi_eok"),
         "inst": r["m"].get("inst_kospi_eok"), "retail": r["m"].get("retail_kospi_eok")} for r in closes]
    cum = 1.0
    for x in days_:
        cum *= 1 + x["chg"] / 100
    sums = {k: sum(x.get(k) or 0 for x in days_) for k in ("foreign", "inst", "retail")}
    sc = OM.score(wk, daily or [])
    regimes = [r.get("regime") for r in closes if r.get("regime")]
    tk = [f"KOSPI 주간 {(cum - 1) * 100:+.2f}% (마감 {days_[-1].get('close') or 0:,.2f})",
          f"KOSPI 주간 수급: 외인 {sums['foreign']:+,.0f}억 · 기관 {sums['inst']:+,.0f}억 · 개인 {sums['retail']:+,.0f}억",
          "레짐 흐름: " + " → ".join(regimes) if regimes else "레짐 데이터 없음",
          (f"아침 방향 예상: 시가 {sc['open_hits']}/{sc['calls']} · 종가 {sc['close_hits']}/{sc['calls']} 적중"
           + (f" (보합권 {sc['flat']}일 제외)" if sc["flat"] else "")) if sc["calls"] else "아침 방향 예상 적중률: 집계 중"]
    draft = "\n".join(tk)
    arch = [{"date": r["date"], "session": r["session"], "call": r["call"], "takeaways": r.get("takeaways")} for r in wk]
    txt, engine = call_llm(WEEKLY_TASK.format(draft=draft), {"archive": arch})
    call, ltk, view = _parse_llm(txt) if txt else (None, [], None)
    tk2 = ltk or tk
    call = call or tk[0]
    days, final = [], {x["date"]: x["chg"] for x in days_}
    for c in closes:
        d0 = dt.date.fromisoformat(c["date"])
        days.append(f"• {WD[d0.weekday()]} {_p(final.get(c['date'], c['m'].get('kospi_chg')), 2)} — {html.escape(c['call'] or '')}")
    title = "🗂 Weekly Wrap"
    H = [f"<b>{title}</b> | {start} ~ {now:%m/%d}", "━━━━━━━━━━━━", f"🎯 <b>{html.escape(call)}</b>", "",
         "<b>📌 This Week</b>"] + [f"{i}. {html.escape(x)}" for i, x in enumerate(tk2, 1)]
    if view:
        H += ["", f"💬 <i>{html.escape(view)}</i>"]
    H += ["", "<b>📅 일별 마감 콜</b>"] + days
    if ltk:
        H += ["", "<b>📏 수치</b>"] + [f"• {html.escape(x)}" for x in tk]
    if link:
        H += ["", f'👉 <a href="{html.escape(link)}#archive">아카이브에서 추세 보기</a>']
    md = (f"## {title} — {start} ~ {now:%Y-%m-%d}\n\n**{call}**\n\n### This Week\n"
          + "\n".join(f"{i}. {x}" for i, x in enumerate(tk2, 1)) + (f"\n\n> {view}" if view else "")
          + "\n\n### 일별 마감 콜\n" + "\n".join(_strip_html(x) for x in days)
          + "\n\n### 수치\n" + "\n".join(f"- {x}" for x in tk))
    last = closes[-1]
    return {"session": "weekly", "date": now.strftime("%Y-%m-%d"), "generated": now.isoformat(timespec="minutes"),
            "title": title, "call": call, "takeaways": tk2, "view": view, "engine": engine,
            "metrics": {"regime": last.get("regime"), **last["m"]}, "telegram_html": "\n".join(H), "markdown": md,
            "kr_open": True}
