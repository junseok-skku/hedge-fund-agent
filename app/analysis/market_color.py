"""Market Color — 데스크 스타일 마켓 컬러 생성기.

LLM 없이도 동작하는 규칙 기반(template) 작성기. 데이터에서 '무엇이 움직였고, 누가 움직였고,
오늘 고객 플로우가 어디로 갈지'를 데스크 메신저 톤으로 조립한다.
LLM(Claude 또는 로컬 Ollama)이 설정돼 있으면 이 초안 + 데이터를 넘겨 문장을 다듬게 한다.
"""
from __future__ import annotations

from collections import defaultdict

from . import open_model

US_LABEL_KEYS = {
    "short_covering": "Short covering",
    "long_inflow": "Real money/HF long 유입 (추정)",
    "options_flow": "Call 수요/감마",
    "event_gap": "이벤트 갭 (뉴스 repricing)",
    "distribution": "Supply/분산 매도",
    "beta_macro": "Beta 동행",
    "technical": "Technical 레벨",
}
KR_LABEL_KEYS = {
    "foreign_short_cover": "외인 숏커버",
    "foreign_long": "외인 롱 유입",
    "program_arb": "금투(프로그램) 주도",
    "domestic_inst": "연기금/투신 매수",
    "retail": "개인 추격",
    "foreign_selling": "외인 매도",
    "new_short": "신규 숏 빌드",
    "technical": "Technical 레벨",
}


def _p(v, d=1):
    return "n/a" if v is None else f"{v:+.{d}f}%"


def _row(rows, sym):
    return next((r for r in rows or [] if r.get("symbol") == sym), {})


def _primary(scores: dict, floor: float = 1.5) -> str | None:
    if not scores:
        return None
    k = max(scores, key=scores.get)
    return k if scores[k] >= floor else None


def regime(us: dict) -> str:
    spx = _row(us["indices"], "^GSPC").get("chg_pct") or 0
    vix = _row(us["indices"], "^VIX").get("chg_pct") or 0
    if spx >= 0.5 and vix < 0:
        return "RISK-ON"
    if spx <= -0.5 and vix > 0:
        return "RISK-OFF"
    return "MIXED"


def build(us: dict, us_wl: list[dict], street: list[dict], us_house_news: list[dict],
          kr: dict, kr_wl: list[dict], kr_house_news: list[dict], implied: dict) -> str:
    L: list[str] = []
    ix, mac, sec = us.get("indices", []), us.get("macro", []), us.get("sectors", [])
    spx, ndx, sox, vix = (_row(ix, s) for s in ("^GSPC", "^NDX", "^SOX", "^VIX"))
    tnx, krw, dxy, wti = (_row(mac, s) for s in ("^TNX", "KRW=X", "DX-Y.NYB", "CL=F"))
    tnx_bp = (tnx.get("chg") or 0) * 100 if tnx.get("chg") is not None else None

    # ---------------- Headline
    head = [f"SPX {_p(spx.get('chg_pct'), 2)}", f"NDX {_p(ndx.get('chg_pct'), 2)}", f"SOX {_p(sox.get('chg_pct'), 2)}"]
    if tnx.get("last") is not None:
        head.append(f"UST10Y {tnx['last']:.2f}% ({tnx_bp:+.0f}bp)")
    if vix.get("last") is not None:
        head.append(f"VIX {vix['last']:.1f}")
    if krw.get("last") is not None:
        head.append(f"USDKRW {krw['last']:,.1f} ({_p(krw.get('chg_pct'), 2)})")
    if implied.get("kospi_implied_pct") is not None:
        head.append(f"**KOSPI implied {_p(implied['kospi_implied_pct'], 2)}**")
    L.append(f"## [{regime(us)}] " + " | ".join(head))

    # ---------------- US tape
    L.append("\n## US Tape")
    valid_sec = [r for r in sec if r.get("chg_pct") is not None]
    if valid_sec:
        srt = sorted(valid_sec, key=lambda r: r["chg_pct"], reverse=True)
        n_up = sum(r["chg_pct"] > 0 for r in valid_sec)
        L.append(
            f"- 섹터 {len(valid_sec)}개 중 {n_up}개 상승. Leaders: "
            + ", ".join(f"{r['name']} {_p(r['chg_pct'])}" for r in srt[:2])
            + " / Laggards: " + ", ".join(f"{r['name']} {_p(r['chg_pct'])}" for r in srt[-2:])
        )
        if sox.get("chg_pct") is not None and spx.get("chg_pct") is not None:
            rel = sox["chg_pct"] - spx["chg_pct"]
            if abs(rel) >= 1:
                L.append(f"- Semis가 SPX 대비 {rel:+.1f}%p {'outperform' if rel > 0 else 'underperform'} → 한국 반도체 read-across 핵심 변수")
    macro_bits = []
    if tnx_bp is not None:
        macro_bits.append(f"10Y {tnx_bp:+.0f}bp")
    for r, nm in ((dxy, "DXY"), (wti, "WTI")):
        if r.get("chg_pct") is not None:
            macro_bits.append(f"{nm} {_p(r['chg_pct'])}")
    if macro_bits:
        L.append("- Macro: " + ", ".join(macro_bits))

    # ---------------- US flow color
    groups: dict[str, list[str]] = defaultdict(list)
    for r in us_wl:
        k = _primary(r.get("scores") or {})
        if not k or k == "beta_macro":
            continue
        bits = [f"{r['symbol']} {_p(r.get('chg_pct'))}"]
        extra = []
        if r.get("vol_ratio"):
            extra.append(f"vol {r['vol_ratio']:.1f}x")
        if k == "short_covering" and r.get("short_pct_float"):
            extra.append(f"SI {r['short_pct_float']:.1f}%")
            if r.get("short_chg_pct") is not None:
                extra.append(f"SI m/m {r['short_chg_pct']:+.0f}%")
        groups[k].append(bits[0] + (f" ({', '.join(extra)})" if extra else ""))
    beta_names = [r["symbol"] for r in us_wl if _primary(r.get("scores") or {}) in (None, "beta_macro")]
    L.append("\n## US Flow Color (tape-implied)")
    if groups:
        for k, names in groups.items():
            L.append(f"- **{US_LABEL_KEYS[k]}**: " + ", ".join(names))
    if beta_names:
        L.append(f"- 나머지({', '.join(beta_names[:8])})는 대체로 베타/지수 동행, 고유 플로우 시그널 약함")
    L.append("- _US는 투자자별 수급 비공개 → 거래량·종가위치·베타잔차·공매도잔고·옵션 기반 추정_")

    # ---------------- Street research
    recent = sorted(street, key=lambda x: x["date"], reverse=True)[:12]
    if recent or us_house_news or kr_house_news:
        L.append("\n## Street (Major Houses)")
    for s in recent:
        grade = s.get("to_grade") or ""
        if s.get("from_grade") and s.get("from_grade") != s.get("to_grade"):
            grade = f"{s['from_grade']} → {s['to_grade']}"
        pt = ""
        if s.get("pt"):
            pt = f", PT ${s['prior_pt']:,.0f} → ${s['pt']:,.0f}" if s.get("prior_pt") and s["prior_pt"] != s["pt"] else f", PT ${s['pt']:,.0f}"
        act = {"up": "Upgrade", "down": "Downgrade", "init": "Initiate", "main": "Maintain", "reit": "Reiterate"}.get(s.get("action"), s.get("action") or "")
        L.append(f"- {s['date']} **{s['house']}** {s['symbol']}: {act} {grade}{pt}")
    seen = set()
    for n in (us_house_news[:4] + kr_house_news[:6]):
        if n["title"] in seen:
            continue
        seen.add(n["title"])
        L.append(f"- [{'/'.join(n['houses'])}] {n['title']} _({n['source']})_")

    # ---------------- Korea
    L.append("\n## Korea")
    for r in kr.get("indices", []):
        if r.get("chg_pct") is not None:
            L.append(f"- {r['name']} {r['last']:,.2f} ({_p(r['chg_pct'], 2)}, 5D {_p(r.get('chg_5d_pct'))})")
    fl = (kr.get("market_flows") or {}).get("KOSPI") or []
    if fl:
        last = fl[-1]
        f5, i5, p5 = (sum((x.get(k) or 0) for x in fl[-5:]) for k in ("외국인합계", "기관합계", "개인"))
        L.append(
            f"- KOSPI 수급({last['date']}): 외인 {last.get('외국인합계', 0):+,.0f}억 / 기관 {last.get('기관합계', 0):+,.0f}억 / "
            f"개인 {last.get('개인', 0):+,.0f}억, 5일 누적 외인 {f5:+,.0f}억 / 기관 {i5:+,.0f}억 / 개인 {p5:+,.0f}억"
        )
    ft = kr.get("foreign_top") or {}
    if ft.get("buy"):
        L.append("- 외인 순매수 Top: " + ", ".join(f"{x['name']} {x['net_buy_eok']:+,.0f}억" for x in ft["buy"][:5]))
        L.append("- 외인 순매도 Top: " + ", ".join(f"{x['name']} {x['net_buy_eok']:+,.0f}억" for x in ft["sell"][:5]))
    kg: dict[str, list[str]] = defaultdict(list)
    for r in kr_wl:
        k = _primary(r.get("scores") or {})
        if not k:
            continue
        f = r.get("flows") or {}
        extra = []
        if f.get("foreign_1d_eok") is not None:
            extra.append(f"외인 {f['foreign_1d_eok']:+,.0f}억")
        if f.get("short_bal_chg_5d_pct") is not None:
            extra.append(f"공매도잔고 5D {f['short_bal_chg_5d_pct']:+.1f}%")
        kg[k].append(f"{r['name']} {_p(r.get('chg_pct'))}" + (f" ({', '.join(extra)})" if extra else ""))
    for k, names in kg.items():
        L.append(f"- **{KR_LABEL_KEYS[k]}**: " + ", ".join(names))

    # ---------------- Into the open
    L.append("\n## Desk Thoughts / Into the Open")
    t = []
    sc, kc = sox.get("chg_pct"), krw.get("chg_pct")
    if implied.get("kospi_implied_pct") is not None:
        g = implied["kospi_implied_pct"]
        t.append(open_model.text(g) + (" — 갭 크기 감안 시초 차익실현/추격 주문 혼재 가능" if abs(g) >= 1.5 else ""))
    if sc is not None and sc >= 1.5:
        sc_names = [r["symbol"] for r in us_wl if r["symbol"] in ("NVDA", "MU", "AVGO", "AMD", "TSM") and _primary(r.get("scores") or {}) == "short_covering"]
        t.append("SOX 강세 → 삼성전자/SK하이닉스 외인 바스켓·패시브 매수 문의 예상"
                 + (f". 단 {', '.join(sc_names)} 움직임은 숏커버 성격 → 지속성 확인 필요" if sc_names else ""))
    elif sc is not None and sc <= -1.5:
        t.append("SOX 약세 → 반도체 대형주 외인 매도 및 헤지(KOSPI200 선물 매도) 수요 주의")
    if kc is not None and kc >= 0.5:
        t.append(f"원화 약세(USDKRW {kc:+.2f}%) → 외인 현물 매도 압력, 수출주(자동차/조선) 상대 강세 가능")
    elif kc is not None and kc <= -0.5:
        t.append(f"원화 강세(USDKRW {kc:+.2f}%) → 외인 현물 유입에 우호적, 내수/금융 관심")
    if tnx_bp is not None and abs(tnx_bp) >= 8:
        t.append(f"미 10년물 {tnx_bp:+.0f}bp → " + ("성장주/바이오 밸류에이션 부담" if tnx_bp > 0 else "성장주/바이오 rerating 우호"))
    if vix.get("last") and vix["last"] >= 20:
        t.append(f"VIX {vix['last']:.1f} — 변동성 구간, 롱온리 관망·HF 헤지 수요 우위")
    cover = [r["name"] for r in kr_wl if _primary(r.get("scores") or {}) == "foreign_short_cover"]
    if cover:
        t.append(f"전일 숏커버 종목({', '.join(cover)}) 잔고 추가 감소 여부 체크 — 커버 소진 시 되밀림 리스크")
    if fl:
        streak = 0
        for x in reversed(fl):
            v = x.get("외국인합계") or 0
            if streak == 0:
                streak = 1 if v > 0 else -1 if v < 0 else 0
            elif (v > 0) == (streak > 0) and v != 0:
                streak += 1 if streak > 0 else -1
            else:
                break
        if abs(streak) >= 3:
            t.append(f"외인 KOSPI {abs(streak)}일 연속 순{'매수' if streak > 0 else '매도'} — 추세 지속 여부가 오늘 관전 포인트")
    L += [f"- {x}" for x in (t or ["뚜렷한 오버나이트 드라이버 없음 — 종목별 장세 예상"])]
    L.append("\n> 투자 권유가 아닌 시장 코멘터리 (데이터 기반 자동 생성)")
    return "\n".join(L)


COLOR_TASK = """아래는 규칙 기반으로 자동 생성한 'Market Color' 초안과 원 데이터다.
글로벌 IB agency 데스크 세일즈 트레이더가 고객(HF/롱온리)에게 보내는 아침 market color 메시지처럼 다시 써라.
- 초안의 숫자는 그대로 유지하고, 데이터에 없는 수치는 만들지 마라.
- 구성: 1줄 헤드라인 → US tape → flow color(누가/왜) → Street research → Korea → Into the open(오늘 예상 고객 플로우).
- 간결한 bullet, 업계 용어(short covering, real money, beta, PT 등) 사용, 한국어.

DRAFT:
"""
