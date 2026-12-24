"""Desk note 생성 — Claude API 로 'agency S&T 데스크 모닝 노트' 작성.

ANTHROPIC_API_KEY 가 없으면 규칙 기반(rule-based) 노트로 대체한다.
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar

import requests

import re

import time

from ..config import (ANTHROPIC_API_KEY, GEMINI_API_KEY, GEMINI_MODEL, LLM_EFFORT, LLM_MODEL, OLLAMA_MODEL,
                      OLLAMA_NUM_CTX, OLLAMA_TEMPERATURE, OLLAMA_URL, OPENAI_COMPAT_API_KEY,
                      OPENAI_COMPAT_BASE_URL, OPENAI_COMPAT_MODEL, llm_provider)

log = logging.getLogger(__name__)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}

DESK_SYSTEM = """당신은 글로벌 투자은행(GS/MS/JPM/BofA급) 서울/홍콩 Equity Sales & Trading 데스크의 시니어 세일즈 트레이더다.
당신의 데스크는 prop 이 아닌 agency(고객 주문 중개) 비즈니스다. 고객은 외국계 헤지펀드, 롱온리, 퀀트, 국내 기관이다.
따라서 '방향성 콜'보다 'flow color'가 핵심이다: 누가 사고/팔았는지, 그 움직임이 숏커버인지 신규 롱인지, 베타인지 종목 고유인지,
오늘 장에서 고객들이 어떤 주문을 낼 가능성이 높은지(예: 반도체 패시브 바스켓 매수, 2차전지 숏 추가, 원화 약세에 따른 외국인 매도 등).

규칙
- 제공된 JSON 데이터와 뉴스 헤드라인에 근거해서만 말한다. 수치를 인용할 땐 데이터의 값을 그대로 쓴다. 데이터에 없는 수치를 지어내지 않는다.
- 미국 수급은 공개 데이터가 아니므로 '추정' 임을 명시하고 근거(거래량 배수, CLV, 베타 잔차, 공매도 잔고, 옵션 P/C)를 든다.
- 한국 수급은 KRX 실데이터(외국인/기관/개인 순매수, 공매도 잔고)가 있으면 그것을 우선한다.
- 단순 '뉴스 X → 주가 상승' 서술 금지. 항상 '가격 움직임 → 플로우 해석 → 고객 포지셔닝/오늘 예상 주문' 순서로 연결한다.
- 문체: 한국어, 데스크 메신저/모닝노트 톤. 간결한 bullet. 영어 업계 용어(short covering, real money, beta, gamma, MOC 등)는 그대로 사용 가능.
- 투자 권유가 아닌 시장 코멘터리임."""

_system: ContextVar[str] = ContextVar("desk_system", default=DESK_SYSTEM)


@contextmanager
def use_system(prompt: str):
    """이 블록 안의 call_llm 은 다른 데스크 역할(예: FICC)의 시스템 프롬프트를 쓴다."""
    tok = _system.set(prompt)
    try:
        yield
    finally:
        _system.reset(tok)


OVERNIGHT_TASK = """아래 데이터로 '오버나이트 모닝 노트'를 작성하라. 마크다운, 다음 섹션 순서를 지켜라:

## 1. Overnight Wrap (3~5 bullets)
지수/금리/달러/유가/VIX 핵심 움직임과 드라이버 뉴스.
## 2. US Flow Color
워치리스트 중 의미 있는 움직임 3~6개: 각 종목의 플로우 해석(숏커버/롱 유입/베타/옵션/분산)과 근거 수치.
## 3. Korea Open Read-across
EWY·USD/KRW 기반 KOSPI 시가 갭 추정(데이터의 implied 값 사용, flat=true 면 보합권으로 쓰고 방향을 단정하지 말 것), SOX→삼성전자/하이닉스 등 섹터 read-across,
외국인 수급 예상 방향(원화/금리/위험선호 기준).
## 4. 오늘 데스크 예상 주문 흐름 (Client Flow Expectations)
어떤 고객 유형이 무엇을 할 가능성이 큰지 3~5 bullets.
## 5. Key Risks / 체크할 일정
## 6. 핵심 뉴스 요약 (헤드라인 5~8개, 각 1줄 + 한국 시장 함의)

DATA:
"""

KR_TASK = """아래 데이터로 '한국 증시 데스크 노트'를 작성하라. 마크다운, 섹션:

## 1. Market Wrap
KOSPI/KOSDAQ 움직임, 시장 전체 투자자별 순매수(외국인/기관/개인) 해석.
## 2. Flow Color by Name
워치리스트·외국인 순매수/순매도 상위 종목에서 의미 있는 4~6개: 외국인 롱 유입 vs 숏커버(공매도 잔고 변화) vs 프로그램(금융투자) vs 개인, 근거 수치 포함.
## 3. 국내 주요 뉴스 요약 (5~8개, 각 1줄 + 수급/섹터 함의)
## 4. 내일/다음 세션 관전 포인트

DATA:
"""


def _call_claude(task: str, payload: dict) -> str | None:
    import anthropic

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    kwargs = dict(
        model=LLM_MODEL,
        max_tokens=16000,
        system=_system.get(),
        output_config={"effort": LLM_EFFORT},
        messages=[{"role": "user", "content": task + json.dumps(payload, ensure_ascii=False, default=str)}],
    )
    if LLM_MODEL in FALLBACK_MODELS:  # 정책상 거절 시 서버가 다른 모델로 자동 재시도 (Haiku 는 미지원)
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    resp = client.beta.messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        return None
    return "".join(b.text for b in resp.content if b.type == "text").strip() or None


def _call_ollama(task: str, payload: dict) -> str | None:
    """로컬 Ollama (무료). https://ollama.com 설치 후 `ollama pull qwen2.5:7b`."""
    r = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": OLLAMA_MODEL,
            "stream": False,
            "keep_alive": "30m",  # 모델을 메모리에 유지 → 연속 호출 빠르게
            "options": {"temperature": OLLAMA_TEMPERATURE, "num_ctx": OLLAMA_NUM_CTX},
            "messages": [
                {"role": "system", "content": _system.get()},
                {"role": "user", "content": task + json.dumps(payload, ensure_ascii=False, default=str)},
            ],
        },
        timeout=600,
    )
    r.raise_for_status()
    txt = (r.json().get("message") or {}).get("content", "")
    txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.S)  # reasoning 모델의 사고 과정 제거
    return txt.strip() or None


GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
_gemini_model_cache: dict = {}
# 마지막으로 성공한 모델을 저장 → 다음 실행부터 바로 그 모델 사용 (타임아웃 나는 모델에서 시간 낭비 방지)
from pathlib import Path as _Path
_GOOD_MODEL_FILE = _Path(__file__).resolve().parents[2] / "archive" / "llm_model.json"


def _good_model() -> str | None:
    try:
        return json.loads(_GOOD_MODEL_FILE.read_text(encoding="utf-8")).get("gemini")
    except Exception:  # noqa: BLE001
        return None


def _save_good_model(m: str) -> None:
    try:
        if _good_model() != m:
            _GOOD_MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
            _GOOD_MODEL_FILE.write_text(json.dumps({"gemini": m}), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _version_key(mid: str):
    nums = re.findall(r"\d+(?:\.\d+)?", mid.split("/")[-1])
    return [float(n) for n in nums[:2]] or [0.0]


# Gemini 4 세대는 원소 이름(Hydrogen/Neon/Carbon/Argon)으로 나온다. 2026-12 기준 무료 API 는 Hydrogen 만 가능,
# Carbon/Neon/Argon 은 유료 전용이라 후보에서 뺀다. (모르는 새 이름이 생기면 일단 후보에 넣고, 무료 한도 0이면 즉시 건너뜀)
PAID_ONLY = ("carbon", "neon", "argon")


def gemini_models() -> list[str]:
    """GEMINI_MODEL 미지정 시 후보 순서 (항상 '무료로 쓸 수 있는 가장 최신 모델'부터):
    최신 세대(Gemini 4 Hydrogen 등) → 최신 3.x Flash 2개 → (마지막 보험) Flash-Lite.
    무료 티어는 최신 모델이 과부하(503)·지연이 잦아서, 실패하면 다음 후보로 넘어간다."""
    if GEMINI_MODEL:
        return [GEMINI_MODEL]
    if "list" in _gemini_model_cache:
        return _gemini_model_cache["list"]
    out = []
    try:
        r = requests.get(f"{GEMINI_BASE}/models", headers={"Authorization": f"Bearer {GEMINI_API_KEY}"}, timeout=20)
        ids = [m.get("id", "").replace("models/", "") for m in r.json().get("data", [])]
        log.info("Gemini models available: %s", [i for i in ids if "gemini" in i])
        bad = ("image", "tts", "audio", "live", "embedding", "exp", "native", "computer", "preview",
               "thinking", "transcribe", "translate", "robotics", "omni", "banana", "decision", "latest")
        ok = sorted([i for i in ids if i.startswith("gemini-") and not any(b in i for b in bad)],
                    key=_version_key, reverse=True)
        nextgen = [i for i in ok if _version_key(i)[0] >= 4 and "flash" not in i and "pro" not in i
                   and not any(p in i for p in PAID_ONLY)]
        flash = [i for i in ok if "flash" in i and "lite" not in i][:2]
        lite = [i for i in ok if "flash" in i and "lite" in i][:1]
        out = nextgen[:2] + flash + lite
        if not out:  # 정식 모델이 없으면 preview 라도
            out = [i for i in ids if "gemini" in i and "flash" in i][:3]
    except Exception as e:  # noqa: BLE001
        log.info("gemini model list failed: %s", e)
    out = out or ["gemini-flash-latest"]
    _gemini_model_cache["list"] = out
    log.info("Gemini model candidates: %s", out)
    return out


def gemini_model() -> str:
    return gemini_models()[0]


GEMINI_BUDGET_SEC = 480  # 한 번의 노트 생성에 쓰는 최대 시간 (넘으면 규칙 기반으로)


_gemini_failed: set = set()  # 이번 실행에서 실패한 모델 → 같은 실행의 다음 호출에선 뒤로 미룸 (시간 낭비 방지)


def _call_gemini(task: str, payload: dict) -> tuple[str | None, str]:
    last = None
    t0 = time.monotonic()
    models = gemini_models()
    for m in [x for x in models if x not in _gemini_failed] + [x for x in models if x in _gemini_failed]:
        if time.monotonic() - t0 > GEMINI_BUDGET_SEC:
            log.warning("Gemini 시간 예산 초과 → 규칙 기반")
            break
        try:
            # 큰 모델(Pro/Flash)은 응답이 느릴 수 있어 넉넉히 기다리고, Lite 는 짧게
            txt = _call_openai_compat(GEMINI_BASE, GEMINI_API_KEY, m, task, payload,
                                      extra={"reasoning_effort": "low"},
                                      timeout=60 if "lite" in m else 150, retries_5xx=1)
            if txt:
                _save_good_model(m)
                return txt, f"gemini:{m}"
        except (requests.HTTPError, requests.Timeout, requests.ConnectionError) as e:
            last = e
            _gemini_failed.add(m)
            log.warning("Gemini %s failed: %s → 다음 모델 시도", m, e)
    if last:
        raise last
    return None, "rule-based"


def _call_openai_compat(base: str, key: str, model: str, task: str, payload: dict,
                        extra: dict | None = None, timeout: int = 180, retries_5xx: int = 2) -> str | None:
    """OpenAI 호환 chat/completions (Gemini 무료 티어, Groq, OpenRouter 등)."""
    body = {**(extra or {}),
        "model": model,
        "temperature": 0.4,
        "messages": [
            {"role": "system", "content": _system.get()},
            {"role": "user", "content": task + json.dumps(payload, ensure_ascii=False, default=str)},
        ],
    }
    for attempt in range(3):
        r = requests.post(f"{base.rstrip('/')}/chat/completions", json=body,
                          headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
        if r.status_code == 400 and extra and attempt == 0:  # reasoning_effort 미지원 모델 → 옵션 빼고 재시도
            body = {k: v for k, v in body.items() if k not in extra}
            continue
        if r.status_code == 429 and re.search(r"limit:\s*0\b", r.text):
            r.raise_for_status()  # 무료 티어에서 이 모델은 사용 불가 → 바로 다음 모델로
        if r.status_code == 429 and attempt < 2:  # 무료 티어 분당 한도 → 잠시 대기 후 재시도
            time.sleep(25)
            continue
        if r.status_code in (500, 502, 503, 504) and attempt < retries_5xx:  # 일시적 과부하
            time.sleep(8 * (attempt + 1))
            continue
        r.raise_for_status()
        break
    txt = r.json()["choices"][0]["message"]["content"] or ""
    txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.S)
    return txt.strip() or None


def call_llm(task: str, payload: dict) -> tuple[str | None, str]:
    """(markdown, engine). 키/모델 없으면 (None, 'rule-based')."""
    prov = llm_provider()
    if prov == "none":
        return None, "rule-based"
    try:
        if prov == "claude":
            txt, name = _call_claude(task, payload), f"claude:{LLM_MODEL}"
        elif prov == "gemini":
            txt, name = _call_gemini(task, payload)
        elif prov == "openai_compat":
            txt = _call_openai_compat(OPENAI_COMPAT_BASE_URL, OPENAI_COMPAT_API_KEY, OPENAI_COMPAT_MODEL, task, payload)
            name = f"api:{OPENAI_COMPAT_MODEL}"
        else:
            txt, name = _call_ollama(task, payload), f"ollama:{OLLAMA_MODEL}"
        return txt, name if txt else "rule-based"
    except Exception as e:  # noqa: BLE001
        log.warning("LLM call failed (%s): %s", prov, e)
        return None, f"rule-based (LLM 오류: {str(e)[:80]})"


# ---------------------------------------------------------------------------
# Rule-based fallback
# ---------------------------------------------------------------------------
def _row(rows, sym):
    return next((r for r in rows if r.get("symbol") == sym), {})


def rule_based_overnight(p: dict) -> str:
    idx, mac = p.get("us_indices", []), p.get("macro", [])
    imp = p.get("korea_implied", {})
    L = ["## 1. Overnight Wrap"]
    for r in idx:
        if r.get("chg_pct") is not None:
            L.append(f"- **{r['name']}** {r['last']:,.2f} ({r['chg_pct']:+.2f}%, 5D {(r.get('chg_5d_pct') or 0):+.1f}%)")
    for sym in ("^TNX", "DX-Y.NYB", "KRW=X", "CL=F"):
        r = _row(mac, sym)
        if r.get("chg_pct") is not None:
            L.append(f"- {r['name']} {r['last']:,.2f} ({r['chg_pct']:+.2f}%)")
    L.append("\n## 2. US Flow Color (rule-based)")
    for t in p.get("us_watchlist", [])[:8]:
        L.append(f"- **{t['symbol']}** {(t.get('chg_pct') or 0):+.2f}% → {t['label']} [{t['confidence']}]")
    L.append("\n## 3. Korea Open Read-across")
    if imp.get("kospi_implied_pct") is not None:
        L.append(
            f"- EWY {(imp.get('ewy_pct') or 0):+.2f}%, USD/KRW {(imp.get('usdkrw_pct') or 0):+.2f}% → "
            f"원화 기준 KOSPI implied **{(imp.get('kospi_implied_pct') or 0):+.2f}%**"
        )
    sox = _row(idx, "^SOX")
    if sox.get("chg_pct") is not None:
        L.append(f"- SOX {sox['chg_pct']:+.2f}% → 삼성전자/SK하이닉스 시초 방향 read-across")
    L.append("\n## 6. 핵심 뉴스 (헤드라인)")
    for n in p.get("headlines", [])[:8]:
        L.append(f"- [{n['source']}] {n['title']}")
    L.append("\n> ℹ ANTHROPIC_API_KEY 또는 무료 로컬 LLM(OLLAMA_MODEL)을 설정하면 데스크 톤의 해석 노트로 업그레이드됩니다.")
    return "\n".join(L)


def rule_based_kr(p: dict) -> str:
    L = ["## 1. Market Wrap"]
    for r in p.get("kr_indices", []):
        if r.get("chg_pct") is not None:
            L.append(f"- **{r['name']}** {r['last']:,.2f} ({r['chg_pct']:+.2f}%)")
    for mkt, rows in p.get("market_flows", {}).items():
        if rows:
            r = rows[-1]
            L.append(
                f"- {mkt} 순매수(억) {r['date']}: 외국인 {r.get('외국인합계', 0):+,.0f} / 기관 {r.get('기관합계', 0):+,.0f} / 개인 {r.get('개인', 0):+,.0f}"
            )
    L.append("\n## 2. Flow Color by Name (rule-based)")
    for t in p.get("kr_watchlist", []):
        L.append(f"- **{t['name']}** {(t.get('chg_pct') or 0):+.2f}% → {t['label']} [{t['confidence']}]")
    L.append("\n## 3. 국내 주요 뉴스 (헤드라인)")
    for n in p.get("headlines", [])[:8]:
        L.append(f"- [{n['source']}] {n['title']}")
    L.append("\n> ℹ ANTHROPIC_API_KEY 또는 무료 로컬 LLM(OLLAMA_MODEL)을 설정하면 데스크 톤의 해석 노트로 업그레이드됩니다.")
    return "\n".join(L)


REWRITE_HINT = """
(참고: 아래 DRAFT 는 같은 데이터로 자동 생성한 규칙 기반 초안이다. 숫자는 DRAFT/DATA 그대로 쓰고, 해석과 연결을 보강해 위 섹션 구조로 다시 써라.)
DRAFT:
{draft}

"""


def _with_draft(task: str, draft: str) -> str:
    # 로컬 소형 모델은 원 데이터에서 바로 추론하는 것보다 초안을 다듬을 때 품질이 훨씬 좋다
    return task.replace("DATA:\n", REWRITE_HINT.format(draft=draft) + "DATA:\n") if llm_provider() != "claude" else task


def overnight_note(payload: dict) -> dict:
    txt, eng = call_llm(_with_draft(OVERNIGHT_TASK, rule_based_overnight(payload)), payload)
    return {"markdown": txt or rule_based_overnight(payload), "engine": eng}


def kr_note(payload: dict) -> dict:
    txt, eng = call_llm(_with_draft(KR_TASK, rule_based_kr(payload)), payload)
    return {"markdown": txt or rule_based_kr(payload), "engine": eng}
