"""전역 설정: 워치리스트, 뉴스 피드, 환경 변수.

워치리스트/피드는 여기만 수정하면 대시보드 전체에 반영됩니다.
"""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # python-dotenv 없으면 OS 환경변수만 사용
    pass

# ---------------------------------------------------------------------------
# API keys (모두 선택 사항: 없으면 해당 기능만 graceful degrade)
# ---------------------------------------------------------------------------
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5")
LLM_EFFORT = os.getenv("LLM_EFFORT", "medium")  # low | medium | high

# 무료 대안: 로컬 오픈소스 LLM (Ollama). 예) OLLAMA_MODEL=qwen2.5:7b
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "32768"))  # 프롬프트가 잘리지 않도록 충분히 (RAM 부족하면 16384)
OLLAMA_TEMPERATURE = float(os.getenv("OLLAMA_TEMPERATURE", "0.3"))


# 무료 클라우드 LLM: Google Gemini API 무료 티어 (aistudio.google.com 에서 키 발급, 카드 불필요)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "")  # 비우면 사용 가능한 최신 Flash 모델 자동 선택
# 기타 OpenAI 호환 무료/저가 API (Groq, OpenRouter 등)
OPENAI_COMPAT_BASE_URL = os.getenv("OPENAI_COMPAT_BASE_URL", "")
OPENAI_COMPAT_API_KEY = os.getenv("OPENAI_COMPAT_API_KEY", "")
OPENAI_COMPAT_MODEL = os.getenv("OPENAI_COMPAT_MODEL", "")


def llm_provider() -> str:
    if os.getenv("NO_LLM"):  # 대시보드 스냅샷 등: LLM 생략 (무료 한도·시간 절약)
        return "none"
    if ANTHROPIC_API_KEY:
        return "claude"
    if GEMINI_API_KEY:
        return "gemini"
    if OPENAI_COMPAT_BASE_URL and OPENAI_COMPAT_API_KEY and OPENAI_COMPAT_MODEL:
        return "openai_compat"
    if OLLAMA_MODEL:
        return "ollama"
    return "none"


KRX_OPENAPI_KEY = os.getenv("KRX_OPENAPI_KEY", "")  # openapi.krx.co.kr AUTH_KEY
# pykrx(>=1.2) 는 data.krx.co.kr 로그인 필요: KRX_ID / KRX_PW 환경변수를 pykrx 가 직접 읽음
KRX_ID = os.getenv("KRX_ID", "")

# 휴대폰 등 다른 기기에서 접속할 때 쓰는 비밀번호 (설정 시 브라우저 로그인 창)
DASH_PASSWORD = os.getenv("DASH_PASSWORD", "")

CACHE_TTL_SEC = int(os.getenv("CACHE_TTL_SEC", "300"))

# ---------------------------------------------------------------------------
# US market
# ---------------------------------------------------------------------------
US_INDICES = {
    "^GSPC": "S&P 500",
    "^IXIC": "Nasdaq Comp",
    "^NDX": "Nasdaq 100",
    "^DJI": "Dow Jones",
    "^RUT": "Russell 2000",
    "^SOX": "PHLX Semis (SOX)",
    "^VIX": "VIX",
}
US_FUTURES = {"ES=F": "S&P Fut", "NQ=F": "Nasdaq Fut"}
MACRO = {
    "^TNX": "UST 10Y (%)",
    "^FVX": "UST 5Y (%)",
    "DX-Y.NYB": "DXY",
    "KRW=X": "USD/KRW",
    "JPY=X": "USD/JPY",
    "CL=F": "WTI",
    "GC=F": "Gold",
    "HG=F": "Copper",
    "BTC-USD": "Bitcoin",
}
# 한국 시장 overnight proxy: EWY(MSCI Korea ETF) 가 가장 직접적인 시그널
KOREA_PROXIES = {"EWY": "iShares MSCI Korea", "FLKR": "Franklin FTSE Korea"}
SECTOR_ETFS = {
    "XLK": "Tech", "SMH": "Semis", "XLF": "Financials", "XLE": "Energy",
    "XLV": "Health", "XLY": "Cons Disc", "XLI": "Industrials", "XLC": "Comm Svcs",
}
# 종목별 벤치마크 (베타 조정 잔차 계산용). 없으면 SPY
SECTOR_OF = {
    "NVDA": "SMH", "AMD": "SMH", "AVGO": "SMH", "MU": "SMH", "TSM": "SMH", "INTC": "SMH",
    "AAPL": "XLK", "MSFT": "XLK", "ORCL": "XLK",
    "GOOGL": "XLC", "META": "XLC", "NFLX": "XLC",
    "AMZN": "XLY", "TSLA": "XLY",
    "JPM": "XLF", "GS": "XLF", "MS": "XLF", "BAC": "XLF",
    "XOM": "XLE", "LLY": "XLV",
}
US_WATCHLIST = os.getenv(
    "US_WATCHLIST",
    "NVDA,AAPL,MSFT,AMZN,GOOGL,META,TSLA,AVGO,AMD,MU,TSM,JPM,PLTR",
).split(",")

# 미국 종목 → 연관 한국 종목 (overnight read-across)
KR_READ_ACROSS = {
    "NVDA": ["000660 SK하이닉스", "005930 삼성전자"],
    "MU": ["000660 SK하이닉스", "005930 삼성전자"],
    "AVGO": ["000660 SK하이닉스"],
    "TSM": ["005930 삼성전자", "042700 한미반도체"],
    "AMD": ["000660 SK하이닉스"],
    "TSLA": ["373220 LG에너지솔루션", "006400 삼성SDI", "247540 에코프로비엠"],
    "AAPL": ["011070 LG이노텍", "009150 삼성전기"],
    "LLY": ["196170 알테오젠", "068270 셀트리온"],
    "^SOX": ["000660 SK하이닉스", "005930 삼성전자"],
}

# ---------------------------------------------------------------------------
# Korea market
# ---------------------------------------------------------------------------
KR_INDICES_YF = {"^KS11": "KOSPI", "^KQ11": "KOSDAQ", "^KS200": "KOSPI 200"}
KR_WATCHLIST = {
    "005930": "삼성전자",
    "000660": "SK하이닉스",
    "373220": "LG에너지솔루션",
    "207940": "삼성바이오로직스",
    "005380": "현대차",
    "012450": "한화에어로스페이스",
    "105560": "KB금융",
    "035420": "NAVER",
    "068270": "셀트리온",
    "042700": "한미반도체",
    "247540": "에코프로비엠",  # KOSDAQ
    "196170": "알테오젠",  # KOSDAQ
}
KOSDAQ_CODES = {"247540", "196170", "086520", "028300", "058470"}

# ---------------------------------------------------------------------------
# News (RSS). 필요 시 추가/교체
# ---------------------------------------------------------------------------
US_NEWS_FEEDS = {
    "CNBC Markets": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
    "CNBC Top News": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
    "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
    "Yahoo Finance": "https://finance.yahoo.com/news/rssindex",
    "Nasdaq Markets": "https://www.nasdaq.com/feed/rssoutbound?category=Markets",
}
KR_NEWS_FEEDS = {
    "한국경제 증권": "https://www.hankyung.com/feed/finance",
    "매일경제 증권": "https://www.mk.co.kr/rss/50200011/",
    "연합뉴스 경제": "https://www.yna.co.kr/rss/economy.xml",
    "연합인포맥스": "https://news.einfomax.co.kr/rss/allArticle.xml",
}
