# Hedge Fund Agent — Agency S&T Desk Dashboard (MVP)

외국계 IB(GS/MS/JPM/BofA)의 **agency(고객 주문 중개) Equity Sales & Trading 데스크** 관점으로
간밤 미국장과 한국장을 읽는 개인용 웹 대시보드입니다.
"뉴스 X → 주가 상승"이 아니라 **"이 움직임은 누가 만들었나? (숏커버 / 신규 롱 / 베타 / 프로그램 / 개인)"** 에 초점을 둡니다.

## 핵심: 텔레그램 Market Color (하루 3회 + 이벤트 알림)

| 시간 (KST, 평일) | 메시지 | 내용 |
|---|---|---|
| 08:00 | 🌅 Pre-Open Color | 한 줄 콜 · Key Takeaways 3 · 간밤 미국 · US Flow Color · Street · 한국 read-across · 오늘 일정 · 스크리너 신규 진입 |
| 12:00 | 🍱 Lunch Digest | 오전장 vs 아침 예상 · 워치리스트 강/약세 · 미 선물/환율 |
| 16:00 | 🔔 Close Wrap | 마감 · 투자자별 수급 · 숏커버/외인 플로우 · 오늘 밤 일정 (금요일엔 🗂 Weekly Wrap 추가) |
| 30분마다 | 🚨 Desk Alert | 고중요 지표 30분 전 예고 → 발표 후 ES·10Y·환율 반응, 선물·VIX·금리·환율·KOSPI 급변, 워치리스트 ±5%, 매크로/기업 뉴스 |

- LLM: `GEMINI_API_KEY`(무료) → 데스크 톤 문장. 없으면 규칙 기반(수치는 동일).
- **KOSPI 출발 예상** (`app/analysis/open_model.py`): 원화 환산 EWY ÷ KOSPI 시가의 최근 10거래일 평균 비율로 적정 시가를 구해 전일 종가와 비교. ±0.5% 이내는 보합권(방향 콜 없음).
  2023-01 ~ 2026-12 일봉 검증(`python scripts/backtest_open.py`): 시가 방향 65% → 77%, 종가 방향 60% → 69%. 방향 콜을 낸 날만 보면 시가 86%, 종가 76%.
- 일별 KOSPI 시가·종가와 외국인·기관·개인 순매수 확정치는 `archive/daily.json` 에 매일 아침 갱신 (대시보드 추세·적중률의 기준).
- 휴장일엔 Lunch/Close 생략. 각 세션 결과는 `archive/` 에 커밋되어 웹 **Archive** 탭에서 추세·적중률과 함께 볼 수 있음.
- **Short** 탭: 한국 공매도 거래·잔고 추세와 종목별 해석. 매일 08:00 세션 때 계산해 `archive/short/` 에 저장하고, 30분 갱신은 저장본을 씀 (거래소 조회 한도 보호).
- 워크플로: `.github/workflows/session.yml`, `alerts.yml`. 로컬 테스트: `python -m app.jobs session preopen --no-wait --no-send`, `python -m app.jobs alerts --dry`.

## 펀드 딥다이브 채널 (주식 채널과 별도)
- 화·목 19:00 펀드 상품 하나(LP 세일즈 관점: 구조·보수·규제·논란·딜 방식), 토 10:00 복습 퀴즈. 라인업 `funds/plan.json`, 원고 `funds/NN-slug.txt`(직접 조사한 글만), 코드 `app/funds.py`.
- 채널에는 [공식]/[보도]/[계산]/[해석] 표시만 나가고, 출처 링크 목록은 본인에게만 따로 발송.
- 1~12주는 유명한 상품 24개로 입문(화 헤지펀드, 목 PEF·사모시장), 이후 최신 뉴스 중심으로 전환 예정.
- 채널은 `funds.yml` 의 `FUND_CHANNEL_ID`, 끄려면 `funds/state.json` 의 `enabled` 를 `false` 로.

## 스크리너 (HF 스타일)
US 대형주 ~120 / KR KOSPI200+KOSDAQ150 에서 Quality-Value · Momentum(12-1) · Trend Template · Pullback · Short Squeeze(US) · Street Revision(US) · Foreign Accumulation(KR) · Short Covering(KR).
데이터: US 펀더멘털 = Yahoo Finance(yfinance), KR PER/PBR/EPS/BPS·외국인 순매수·공매도 잔고 = KRX(pykrx). 상세 재무(매출·영업이익 성장)는 DART OpenAPI(무료 키)로 확장 가능.

## 모듈

| 탭 | 내용 | 데이터 |
|---|---|---|
| ① Overnight Feed | 간밤 미국 뉴스 수집 → 데스크 모닝 노트 (Overnight wrap, US flow color, **EWY·환율 기반 KOSPI implied open**, 섹터 read-across, 오늘 예상 고객 주문 흐름, 리스크) | RSS(CNBC/MarketWatch/Yahoo/Nasdaq), yfinance, Claude |
| ② US Market | S&P/Nasdaq/Dow/Russell/SOX/VIX, 금리·달러·원자재, 섹터 ETF, **워치리스트 flow attribution** (행 클릭 시 상세 근거) | yfinance (가격, FINRA 공매도 잔고, 기관 보유, 옵션 체인) |
| ④ Market Color | 데스크 메신저 톤 market color (헤드라인 → US tape → flow color → Street research → Korea → Into the open). **API 키 없이 규칙 기반으로 작성**, Claude/Ollama 가 있으면 문장 다듬기 | 위 데이터 전체 |
| ③ Korea Market | KOSPI/KOSDAQ, 시장 투자자별 순매수, 외국인·기관 순매수 상위, **종목별 수급+공매도 잔고 기반 attribution**, 국내 뉴스 요약 노트 | yfinance, pykrx(KRX), KRX Open API, RSS(한경/매경/연합/인포맥스) |

## Street Research (외국계 메이저 하우스)
- US: Yahoo Finance 투자의견 변경 이력에서 GS/MS/JPM/BofA/Citi/UBS/Barclays/DB/Jefferies/Bernstein/HSBC/Nomura/Macquarie 등만 필터 → 등급·목표가 변경
- KR: 국내 뉴스 RSS 에서 '골드만/모건스탠리/JP모건/…' + '목표가/투자의견/상향…' 이 함께 나오는 기사 추출
- 리포트 원문은 유료(고객 전용)라 접근 불가 — 공개된 등급/목표가 변경과 언론 보도만 사용

## Flow attribution 로직 (app/analysis/flow.py)

**미국** — 투자자별 수급이 공개되지 않으므로 프록시로 *추정*하고 근거를 함께 표시
- 거래량 배수(20일 평균 대비), **CLV**(종가가 일중 range 어디서 끝났는지: 고가 마감 = MOC/VWAP 매수 우위)
- **베타 조정 잔차**: 섹터 ETF(SMH/XLK…) 대비 β로 기대수익을 빼고 남은 idiosyncratic 움직임(σ)
- **공매도 잔고**(% float, days-to-cover, 전월 대비 변화 — FINRA 월 2회, 약 2주 lag)
- **옵션**: 최근 만기 Put/Call 거래량·OI, 콜 거래량/OI(신규 콜 매수·감마)
- 갭 vs 장중 흐름: 갭 후 밀리면 "supply into strength", 갭만 있고 장중 추가 없음 = 이벤트 repricing
- → 라벨: 숏커버링 / 기관·HF 롱 유입 / 베타·매크로 / 콜옵션(감마) / 기술적 돌파 / 분산 / 이벤트 갭

**한국** — KRX 실데이터 기반
- 외국인(+기타외국인) 순매수 1일·5일·연속일수, 거래대금 대비 비중
- 기관 세부: **금융투자(프로그램/차익·헤지)**, 연기금, 투신, 사모 / 개인
- **공매도 잔고 5영업일 변화**(T+2 공시) + 당일 공매도 거래 비중
- → 라벨: 외국인 숏커버링(상승 + 잔고 감소 + 외인 순매수) / 외국인 롱 유입 / 금융투자 주도 / 국내 기관 / 개인 추격 / 외국인 매도 / 신규 숏 빌드

점수·임계값은 모두 `flow.py` 안에 있어 쉽게 튜닝할 수 있습니다.

## 실행

Python 3.10+ 필요.

```bash
# macOS / Linux
./run.sh
# Windows
run.bat
```

처음 실행하면 가상환경을 만들고 패키지를 설치한 뒤 `.env` 를 생성합니다. 브라우저에서 **http://localhost:8000** 을 여세요.
(수동: `pip install -r requirements.txt` → `uvicorn app.main:app --reload`)

## API 키 (.env) — 모두 선택 사항

| 변수 | 용도 | 없으면 |
|---|---|---|
| `ANTHROPIC_API_KEY` | 데스크 노트 생성(Claude, 기본 `claude-opus-5-5`). platform.claude.com 에서 발급 | 규칙 기반 요약으로 대체 |
| `OLLAMA_MODEL` | 무료 로컬 LLM (ollama.com). Claude 키 없을 때 노트/마켓컬러 작성 | 규칙 기반 |
| `KRX_ID` / `KRX_PW` | data.krx.co.kr 무료 회원 계정. pykrx(≥1.2)가 로그인해야 **투자자별 순매수·공매도** 조회 가능 | 한국 수급/공매도 비활성 (가격·기술적만) |
| `KRX_OPENAPI_KEY` | openapi.krx.co.kr 인증키 + '유가증권/코스닥 일별매매정보' 이용신청 → 거래대금·등락 상위 | 해당 패널 비어 있음 |

yfinance·RSS 는 키가 필요 없습니다.

## 커스터마이즈
- 워치리스트, 뉴스 피드, 미국→한국 read-across 매핑: `app/config.py`
- 노트 프롬프트(데스크 톤/섹션 구성): `app/analysis/desk_llm.py`
- US 탭 상단 입력창에 티커를 넣으면 즉석 분석

## 주의 / 한계
- 미국 종목의 "HF 유입/숏커버"는 공개 데이터 기반 **추정**입니다 (실제 프라임브로커 데이터 아님).
- FINRA 공매도 잔고와 KRX 공매도 잔고는 공시 lag 가 있습니다.
- yfinance 는 비공식 API 라 가끔 rate-limit/스키마 변경이 있습니다. 캐시 TTL 5분, 우상단 Refresh 로 캐시 초기화.
- 투자 권유가 아닌 학습/리서치용 도구입니다.

## 다음 확장 아이디어
- KOSPI200 선물 외국인 포지션·프로그램 매매(차익/비차익), 원/달러 NDF
- CFTC COT(레버리지 펀드 포지션), ETF 자금 유출입(EWY/SMH creation/redemption)
- 장 시작 전 자동 실행 + 텔레그램/슬랙 알림, 노트 히스토리 저장

## 무료 로컬 LLM (Ollama) 설정

1. ollama.com/download → Windows 설치 (트레이에 상주)
2. 사양에 맞는 모델 다운로드 (작업관리자 → 성능 → 메모리 / GPU '전용 GPU 메모리' 확인)

| 사양 | 추천 모델 | 비고 |
|---|---|---|
| RAM 16GB, GPU 없음/작음 | `qwen3.5:9b` | CPU 로도 동작, 노트 1개 수 분 |
| GPU VRAM 12–16GB | `qwen3.5:9b` 또는 `gemma4:12b` | 빠름 |
| GPU VRAM 24GB 또는 RAM 32GB+ | `qwen3.5:27b` 또는 `gemma4:26b` | 품질 크게 향상 (CPU 면 느림) |

3. `.env` 에 `OLLAMA_MODEL=<모델명>` 추가 → run.bat 재시작
4. 성능 튜닝 (선택, cmd 에서 1회 실행 후 Ollama 재시작):
   `setx OLLAMA_FLASH_ATTENTION 1` / `setx OLLAMA_KV_CACHE_TYPE q8_0` → 긴 컨텍스트 메모리 사용량 감소
- Ollama 사용 시 노트는 '규칙 기반 초안 → LLM 이 다듬기' 방식으로 작성 (소형 모델의 숫자 오류·누락 방지)

## FICC 데스크 노트 (별도 채널)

- `app/ficc.py`, 워크플로 `ficc.yml`: 평일 08:30 Morning · 18:15 Close. 에쿼티 다이제스트와 발송 대상·아카이브(`archive/ficc/`)·실행 그룹이 분리돼 있음
- 메시지는 요약 그림 한 장(`app/ficc_card.py`, 헤드리스 크롬) + 짧은 글. 세부 수치는 대시보드 ⑧ FICC 탭에만 둠. 그림 생성이 실패하면 글만 발송
- 발송 대상은 `TELEGRAM_FICC_CHAT_ID` 뿐(기본값은 `ficc.yml` 에 고정한 비공개 채널). 비어 있으면 저장만 하고 보내지 않음. 봇을 따로 쓰려면 `TELEGRAM_FICC_BOT_TOKEN` 추가
- 연결 확인: Actions → FICC desk note → `test`
- 금통위·FOMC 날짜는 `app/ficc.py` 의 `MEETINGS` 에서 매년 갱신
