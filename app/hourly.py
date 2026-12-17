"""Hourly Color — 한국장 중 매시 정각(10·11·13·14·15시) 마켓 업데이트.

08:00 Pre-Open / 12:00 Lunch / 16:00 Close 사이를 메우는 짧은 장중 노트.
핵심은 '직전 노트 대비 무엇이 바뀌었나'(지수·수급·업종의 1시간 변화)와 그에 대한 데스크 해석.

구성: 콜 → takeaways 3 → view → 지수 → 수급(잠정) → 업종 바스켓 → 주요 종목 → Cross-asset → 최근 헤드라인
LLM 은 직전 노트의 콜/takeaways 를 함께 받아 하루 내러티브를 이어 쓴다. 숫자 검증은 digest 와 동일.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import logging

from . import archive as A
from . import config as C
from . import digest as D
from .analysis.desk_llm import call_llm
from .data import kr_market as kr
from .data import news as N
from .data import us_market as us

log = logging.getLogger(__name__)
KST = dt.timezone(dt.timedelta(hours=9))
SLOTS = {f"h{h}": (h, 0) for h in (10, 11, 13, 14, 15)}
WD = D.WD

# 업종/테마 바스켓 — 대표 종목 단순 평균 등락률 (Yahoo 심볼)
SECTOR_BASKETS = {
    "반도체": {"005930.KS": "삼성전자", "000660.KS": "SK하이닉스", "042700.KS": "한미반도체", "000990.KS": "DB하이텍"},
    "2차전지": {"373220.KS": "LG에너지솔루션", "006400.KS": "삼성SDI", "003670.KS": "포스코퓨처엠",
              "247540.KQ": "에코프로비엠", "086520.KQ": "에코프로"},
    "자동차": {"005380.KS": "현대차", "000270.KS": "기아", "012330.KS": "현대모비스"},
    "조선": {"009540.KS": "HD한국조선해양", "042660.KS": "한화오션", "010140.KS": "삼성중공업"},
    "방산": {"012450.KS": "한화에어로스페이스", "079550.KS": "LIG넥스원", "064350.KS": "현대로템", "047810.KS": "한국항공우주"},
    "전력/원전": {"034020.KS": "두산에너빌리티", "267260.KS": "HD현대일렉트릭", "010120.KS": "LS ELECTRIC"},
    "인터넷": {"035420.KS": "NAVER", "035720.KS": "카카오"},
    "바이오": {"207940.KS": "삼성바이오로직스", "068270.KS": "셀트리온", "196170.KQ": "알테오젠"},
    "금융": {"105560.KS": "KB금융", "055550.KS": "신한지주", "086790.KS": "하나금융지주"},
}
ASIA = {"^N225": "닛케이", "^HSI": "항셍", "000300.SS": "CSI300", "^TWII": "대만"}
CROSS = {"KRW=X": "USD/KRW", "ES=F": "ES", "NQ=F": "NQ", "^TNX": "UST10Y"}
HR_SEND_HOUR = {"lunch": 12, "close": 16}
MAX_STOCK_MOVE = 31.0      # 가격제한폭(±30%) 밖이면 잘못된 시세
MAX_INDEX_JUMP_1H = 4.0    # 직전 노트 대비 지수 등락률 변화가 이보다 크면 의심


def _p(v, d=1):
    return "—" if v is None else f"{v:+.{d}f}%"


def _eok(v):
    return "—" if v is None else f"{v:+,.0f}"


def _r(rows, sym):
    return next((r for r in rows or [] if r.get("symbol") == sym), {})


def slot_for(now: dt.datetime) -> str | None:
    """지금 시각에 해당하는(정각 -25분 ~ +25분) 슬롯."""
    for name, (h, m) in SLOTS.items():
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if abs((now - t).total_seconds()) <= 25 * 60:
            return name
    return None


def title_of(slot: str) -> str:
    h, m = SLOTS[slot]
    return f"⏱ Hourly Color {h:02d}:{m:02d}"


# ---------------------------------------------------------------------------
# 데이터
# ---------------------------------------------------------------------------
def _stock_moves() -> dict[str, dict]:
    """바스켓 + 워치리스트 종목 실시간 등락률. {yf_symbol: {name, chg_pct}}"""
    names: dict[str, str] = {}
    for b in SECTOR_BASKETS.values():
        names.update(b)
    for code, nm in C.KR_WATCHLIST.items():
        names.setdefault(kr.yf_symbol(code), nm)
    out = {}
    for sym, nm in names.items():
        lq = us.live_quote(sym)
        if not lq:
            continue
        last, prev = lq
        chg = (last / prev - 1) * 100
        if abs(chg) > MAX_STOCK_MOVE:
            log.warning("%s 등락률 %.1f%% — 시세 이상으로 제외", sym, chg)
            continue
        out[sym] = {"symbol": sym, "name": nm, "last": last, "chg_pct": round(chg, 2)}
    return out


def _today_flows(market: str, today: str) -> dict | None:
    rows = D.S._safe(kr.market_investor_flows, market, default=[]) or []
    if rows and rows[-1].get("date") == today:
        return rows[-1]
    return None


def _previous(today: str, slot: str) -> dict | None:
    """오늘 이 슬롯보다 앞서 나간 직전 장중 노트(hourly 또는 lunch). Pre-Open 은 전일 수치라 비교 대상에서 제외.
    같은 슬롯 재실행(force·테스트)이 자기 자신과 비교하지 않도록 발송 순서(ORDER)로 거른다."""
    cur = A.ORDER.get(slot, 99)
    rows = [r for r in A.index() if r["date"] == today and r["session"] not in ("preopen", "weekly")
            and A.ORDER.get(r["session"], 99) < cur]
    if not rows:
        return None
    rows.sort(key=lambda r: A.ORDER.get(r["session"], 99))
    return A.load(today, rows[-1]["session"])


def collect(now: dt.datetime, slot: str) -> dict:
    today = now.strftime("%Y-%m-%d")
    kix = D.S._safe(us.quote_table, C.KR_INDICES_YF, default=[]) or []
    cross = D.S._safe(us.quote_table, CROSS, default=[]) or []
    asia = D.S._safe(us.quote_table, ASIA, default=[]) or []
    moves = _stock_moves()
    news = market_headlines(N.collect(tuple(C.KR_NEWS_FEEDS.items()), hours=1.5, limit=40))
    return dict(today=today, kix=kix, cross=cross, asia=asia, moves=moves, news=news,
                flows={"KOSPI": _today_flows("KOSPI", today), "KOSDAQ": _today_flows("KOSDAQ", today)},
                prev=_previous(today, slot))


MARKET_KW = ("코스피", "코스닥", "증시", "외국인", "외인", "기관", "개인", "순매수", "순매도", "공매도", "환율", "원/달러", "원·달러",
             "반도체", "2차전지", "배터리", "자동차", "조선", "방산", "원전", "전력", "바이오", "금융주", "은행주", "특징주",
             "급등", "급락", "상한가", "목표가", "HBM", "AI", "엔비디아", "나스닥", "선물")


def market_headlines(items: list[dict], n: int = 12) -> list[dict]:
    """일반 경제 기사보다 주식시장·종목 관련 헤드라인을 우선 (바스켓 종목명·업종·시장 키워드 매칭 수 → 최신순)."""
    names = {nm for b in SECTOR_BASKETS.values() for nm in b.values()} | set(C.KR_WATCHLIST.values())
    kws = tuple(names) + MARKET_KW
    scored = [(sum(k in (it.get("title") or "") for k in kws), i, it) for i, it in enumerate(items)]
    hit = [it for sc, i, it in sorted(scored, key=lambda x: (-x[0], x[1])) if sc > 0]
    return (hit or items[:2])[:n]


def sectors(moves: dict) -> list[dict]:
    out = []
    for nm, members in SECTOR_BASKETS.items():
        v = [moves[s]["chg_pct"] for s in members if s in moves]
        if len(v) >= max(2, len(members) // 2):
            best = max((moves[s] for s in members if s in moves), key=lambda r: abs(r["chg_pct"]))
            out.append({"name": nm, "chg_pct": round(sum(v) / len(v), 2), "lead": best["name"], "lead_chg": best["chg_pct"]})
    return sorted(out, key=lambda r: r["chg_pct"], reverse=True)


def metrics(d: dict) -> dict:
    ks, kq, k2 = (_r(d["kix"], s) for s in ("^KS11", "^KQ11", "^KS200"))
    krw = _r(d["cross"], "KRW=X")
    fk, fq = d["flows"]["KOSPI"] or {}, d["flows"]["KOSDAQ"] or {}
    m = {
        "kospi": ks.get("last"), "kospi_chg": ks.get("chg_pct"), "kosdaq": kq.get("last"), "kosdaq_chg": kq.get("chg_pct"),
        "k200_chg": k2.get("chg_pct"), "usdkrw": krw.get("last"), "usdkrw_chg": krw.get("chg_pct"),
        "es_fut": _r(d["cross"], "ES=F").get("chg_pct"), "nq_fut": _r(d["cross"], "NQ=F").get("chg_pct"),
        "foreign_kospi_eok": fk.get("외국인합계"), "inst_kospi_eok": fk.get("기관합계"), "retail_kospi_eok": fk.get("개인"),
        "foreign_kosdaq_eok": fq.get("외국인합계"), "inst_kosdaq_eok": fq.get("기관합계"), "retail_kosdaq_eok": fq.get("개인"),
        "foreign_date": d["today"] if fk else None,
        "sectors": {s["name"]: s["chg_pct"] for s in sectors(d["moves"])},
    }
    kc, fx = m["kospi_chg"], m["usdkrw_chg"]
    if kc is not None and kc >= 0.5 and (fx is None or fx <= 0.1):
        m["regime"] = "RISK-ON"
    elif kc is not None and kc <= -0.5 and (fx is None or fx >= -0.1):
        m["regime"] = "RISK-OFF"
    else:
        m["regime"] = "MIXED"
    return m


def deltas(m: dict, prev: dict | None) -> dict:
    """직전 노트 대비 변화. 지수 변화가 비정상적으로 크면(시세 오류 의심) 비교하지 않음."""
    if not prev:
        return {}
    pm = prev.get("metrics") or {}
    ses = prev.get("session") or ""
    hh = HR_SEND_HOUR.get(ses) or (int(ses[1:]) if ses[1:].isdigit() else None)
    out = {"since": f"{hh}시" if hh else (prev.get("generated") or "")[11:16], "since_title": prev.get("title")}
    for k in ("kospi_chg", "kosdaq_chg", "usdkrw_chg"):
        if m.get(k) is not None and pm.get(k) is not None:
            out[k] = round(m[k] - pm[k], 2)
    if abs(out.get("kospi_chg") or 0) > MAX_INDEX_JUMP_1H:
        log.warning("KOSPI 1h 변화 %.2f%%p — 비교 생략", out["kospi_chg"])
        return {"since": out["since"], "since_title": out["since_title"]}
    for k in ("foreign_kospi_eok", "inst_kospi_eok", "retail_kospi_eok", "foreign_kosdaq_eok"):
        if m.get(k) is not None and pm.get(k) is not None and pm.get("foreign_date") == m.get("foreign_date"):
            out[k] = round(m[k] - pm[k])
    ps = pm.get("sectors") or {}
    sd = {n: round(v - ps[n], 2) for n, v in (m.get("sectors") or {}).items() if n in ps}
    if sd:
        out["sectors"] = dict(sorted(sd.items(), key=lambda kv: kv[1], reverse=True))
    return out


# ---------------------------------------------------------------------------
# 본문
# ---------------------------------------------------------------------------
def _dp(v):
    if v is None:
        return ""
    return "보합" if abs(v) < 0.005 else f"{v:+.2f}%p"


def rule_takeaways(d: dict, m: dict, dl: dict, secs: list[dict]) -> list[str]:
    t = []
    if m["kospi_chg"] is not None:
        s = f"KOSPI {_p(m['kospi_chg'], 2)} / KOSDAQ {_p(m['kosdaq_chg'], 2)}"
        if dl.get("kospi_chg") is not None:
            s += f" — {dl['since']} 대비 {_dp(dl['kospi_chg'])}"
        t.append(s)
    if m["foreign_kospi_eok"] is not None:
        s = f"KOSPI 외인 {_eok(m['foreign_kospi_eok'])}억 · 기관 {_eok(m['inst_kospi_eok'])}억 (잠정)"
        if dl.get("foreign_kospi_eok"):
            s += f", 외인 {dl['since']} 이후 {_eok(dl['foreign_kospi_eok'])}억"
        t.append(s)
    if len(secs) >= 2:
        t.append(f"업종: {secs[0]['name']} {_p(secs[0]['chg_pct'])} 강세 / {secs[-1]['name']} {_p(secs[-1]['chg_pct'])} 약세")
    if m["usdkrw_chg"] is not None and m["es_fut"] is not None:
        t.append(f"원/달러 {_p(m['usdkrw_chg'], 2)}, ES {_p(m['es_fut'], 2)}")
    return t[:4] or ["뚜렷한 장중 드라이버 없음 — 종목별 장세"]


def body(d: dict, m: dict, dl: dict, secs: list[dict]) -> list[str]:
    L = ["<b>📈 지수</b>"]
    for sym, key in (("^KS11", "kospi_chg"), ("^KQ11", "kosdaq_chg")):
        r = _r(d["kix"], sym)
        if r.get("last") is not None:
            extra = f" · {dl['since']} 대비 {_dp(dl[key])}" if dl.get(key) is not None else ""
            L.append(f"{r['name']} {r['last']:,.2f} ({_p(r.get('chg_pct'), 2)}){extra}")
    if any(m.get(k) is not None for k in ("foreign_kospi_eok", "foreign_kosdaq_eok")):
        L.append("\n<b>💰 수급</b> <i>(잠정, 억원)</i>")
        for mk, sfx in (("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")):
            f = m.get(f"foreign_{sfx}_eok")
            if f is None:
                continue
            s = f"{mk}: 외인 {_eok(f)} · 기관 {_eok(m.get(f'inst_{sfx}_eok'))} · 개인 {_eok(m.get(f'retail_{sfx}_eok'))}"
            if dl.get(f"foreign_{sfx}_eok"):
                s += f"  <i>(외인 {dl['since']} 이후 {_eok(dl[f'foreign_{sfx}_eok'])})</i>"
            L.append(s)
    if secs:
        L.append("\n<b>🏭 업종</b>")
        fmt = lambda s: f"{s['name']} {_p(s['chg_pct'])}"  # noqa: E731
        L.append("• 강세: " + ", ".join(fmt(s) for s in secs[:3]))
        L.append("• 약세: " + ", ".join(fmt(s) for s in secs[::-1][:3]))
        sd = dl.get("sectors") or {}
        k = list(sd.items())
        if len(k) >= 2 and k[0][1] - k[-1][1] >= 0.3:
            L.append(f"• {dl['since']} 이후 모멘텀: ▲{k[0][0]} {_dp(k[0][1])} · ▼{k[-1][0]} {_dp(k[-1][1])}")
    mv = sorted(d["moves"].values(), key=lambda r: r["chg_pct"], reverse=True)
    if mv:
        f = lambda r: f"{r['name']} {_p(r['chg_pct'])}"  # noqa: E731
        L.append("\n<b>⭐ 주요 종목</b>")
        L.append("• 강세: " + ", ".join(map(f, mv[:4])))
        L.append("• 약세: " + ", ".join(map(f, mv[::-1][:4])))
    cx = []
    krw = _r(d["cross"], "KRW=X")
    if krw.get("last") is not None:
        cx.append(f"USDKRW {krw['last']:,.1f} ({_p(krw.get('chg_pct'), 2)})")
    for sym, nm in (("ES=F", "ES"), ("NQ=F", "NQ")):
        if _r(d["cross"], sym).get("chg_pct") is not None:
            cx.append(f"{nm} {_p(_r(d['cross'], sym)['chg_pct'], 2)}")
    asia = [f"{nm} {_p(_r(d['asia'], s).get('chg_pct'))}" for s, nm in ASIA.items() if _r(d["asia"], s).get("chg_pct") is not None]
    if cx or asia:
        L.append("\n<b>🌏 Cross-asset</b>")
        if cx:
            L.append(" · ".join(cx))
        if asia:
            L.append(" · ".join(asia))
    if d["news"]:
        L.append("\n<b>📰 최근 헤드라인</b>")
        L += [f"• {html.escape(n['title'])}" for n in d["news"][:3]]
    return L


HOURLY_TASK = """너는 외국계 IB agency S&T 데스크 세일즈 트레이더다. 한국장 중 매시 고객(HF/롱온리)에게 보내는
'{title}'의 맨 위 부분만 써라. PREV 는 직전에 보낸 노트다 — 그때와 비교해 '무엇이 바뀌었나'를 중심으로,
오늘 하루 내러티브가 이어지게 써라(예: 오전 외인 매도 → 지금은 둔화/가속). 형식(정확히 지켜라):
CALL: <지금 시장을 한 문장으로, 40자 내외>
1. <지수·수급 변화 — 누가 사고/파나, 직전 대비 증감, 수치 포함, 60자 이내>
2. <업종/종목 로테이션 — 어디로 돈이 움직이나, 60자 이내>
3. <드라이버 — 환율·선물·아시아·헤드라인 중 지금 가격을 설명하는 것, 60자 이내>
VIEW: <남은 장 데스크 관점 2문장: 예상 고객 플로우, 체크할 레벨/이벤트>
규칙: 숫자는 DRAFT/DATA 값만 사용, 새 수치 창작 금지. 수급은 장중 잠정치임. 한국어, 업계 용어 허용.

PREV:
{prev}

DRAFT:
{draft}

DATA:
"""


def build(slot: str, link: str | None = None) -> dict:
    now = dt.datetime.now(KST)
    d = collect(now, slot)
    title = title_of(slot)
    kr_ov = {"indices": d["kix"]}
    if not D.kr_traded_today(kr_ov):
        return {"session": slot, "kr_open": False}
    m = metrics(d)
    secs = sectors(d["moves"])
    dl = deltas(m, d["prev"])
    rule_tk = rule_takeaways(d, m, dl, secs)
    sections = body(d, m, dl, secs)
    draft = "\n".join(rule_tk) + "\n" + "\n".join(sections)
    prev = d["prev"] or {}
    prev_txt = (f"[{prev.get('title')} {prev.get('generated', '')[11:16]}] {prev.get('call')}\n" +
                "\n".join(prev.get("takeaways") or [])) if prev else "(오늘 첫 장중 노트)"
    payload = {"metrics": {k: v for k, v in m.items() if k != "sectors"}, "sectors": secs, "change_since_prev": dl,
               "stocks": sorted(d["moves"].values(), key=lambda r: -abs(r["chg_pct"]))[:12],
               "asia": [{k: r.get(k) for k in ("name", "chg_pct")} for r in d["asia"]],
               "headlines": [n["title"] for n in d["news"][:12]]}
    txt, engine = call_llm(HOURLY_TASK.format(title=title, prev=prev_txt, draft=draft), payload)
    call, tk, view = D._parse_llm(txt) if txt else (None, [], None)
    if tk:
        allowed = D._allowed(draft, prev_txt, json.dumps(payload, ensure_ascii=False, default=str))
        ok = D.verify_numbers(tk, allowed)
        bad = ok.count(False)
        tk = [x for x, good in zip(tk, ok) if good]
        if call and not D.verify_numbers([call], allowed)[0]:
            call, bad = None, bad + 1
        if view and not D.verify_numbers([view], allowed)[0]:
            view, bad = None, bad + 1
        if len(tk) < 2:
            tk, call, view = [], None, None
            engine = f"rule-based ({engine} 수치 검증 실패)"
        elif bad:
            engine = f"{engine} · 검증 {bad}건 제외"
    if not tk:
        tk, engine = rule_tk, engine if engine.startswith("rule") else "rule-based"
    if not call:
        call = rule_tk[0]
        if tk is rule_tk and len(tk) > 1:
            tk = rule_tk[1:]

    H = [f"<b>{title}</b> | {now:%m/%d}({WD[now.weekday()]}) {now:%H:%M}", "━━━━━━━━━━━━",
         f"🎯 <b>{html.escape(call)}</b>  <i>[{m['regime']}]</i>", ""]
    H += [f"{i}. {html.escape(x)}" for i, x in enumerate(tk, 1)]
    if view:
        H += ["", f"💬 <i>{html.escape(view)}</i>"]
    H += [""] + sections
    if link:
        H += ["", f'👉 <a href="{html.escape(link)}#color">오늘의 타임라인</a> · <a href="{html.escape(link)}#archive">아카이브</a>']
    H.append(f"<i>engine: {html.escape(engine)}</i>")
    md = (f"## {title} — {now:%Y-%m-%d %H:%M}\n\n**{call}** [{m['regime']}]\n\n### Key Takeaways\n"
          + "\n".join(f"{i}. {x}" for i, x in enumerate(tk, 1))
          + (f"\n\n> {view}" if view else "") + "\n\n### Detail\n"
          + "\n".join(D._strip_html(x) for x in sections))
    return {"session": slot, "date": d["today"], "generated": now.isoformat(timespec="minutes"),
            "title": title, "call": call, "takeaways": tk, "view": view, "engine": engine,
            "metrics": m, "deltas": dl, "telegram_html": "\n".join(H), "markdown": md, "kr_open": True}
