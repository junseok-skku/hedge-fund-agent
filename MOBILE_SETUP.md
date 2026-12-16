# 휴대폰으로 받아보기 (GitHub Actions + Pages + Telegram)

PC 가 꺼져 있어도 매일 08:00 / 12:00 / 16:00 (KST, 월–금) 에 GitHub 가 데이터를 모아
① 전체 대시보드를 웹페이지(GitHub Pages)로 올리고 ② Market Color + 링크를 텔레그램으로 보냅니다.
(GitHub 무료 스케줄은 혼잡 시 5–30분 늦게 실행될 수 있습니다.)

## 1. 텔레그램 봇
1. 텔레그램에서 `@BotFather` → `/newbot` → 이름 지정 → **봇 토큰** 복사
2. 만든 봇과의 대화창을 열고 `/start` 전송 (이래야 봇이 나에게 메시지를 보낼 수 있음)

## 2. GitHub 저장소
- 이 폴더 전체를 GitHub 저장소로 올립니다 (`.env`, `.venv`, `site` 는 .gitignore 로 제외됨).
- 무료 계정에서 Pages 를 쓰려면 저장소가 **Public** 이어야 합니다. 비밀번호·키는 코드에 없고 Secrets 에만 저장됩니다.

## 3. Secrets 등록 (저장소 → Settings → Secrets and variables → Actions → New repository secret)
| 이름 | 값 |
|---|---|
| `TELEGRAM_BOT_TOKEN` | 1번의 봇 토큰 (필수) |
| `KRX_ID`, `KRX_PW` | data.krx.co.kr 계정 (한국 수급·공매도) |
| `KRX_OPENAPI_KEY` | KRX Open API 키 (선택) |
| `ANTHROPIC_API_KEY` | Claude API 키 (선택, 없으면 규칙 기반 노트) |
| `TELEGRAM_CHAT_ID` | (선택) 08/12/16시 다이제스트 받는 곳. 콤마로 여러 곳 가능: `930798173,@내채널` |
| `TELEGRAM_ALERT_CHAT_ID` | (선택) 수시 Desk alert 받는 곳. 비우면 본인에게만 |

모델 변경은 Settings → Variables 에 `LLM_MODEL` (기본 `claude-sonnet-5-5`).

## 4. Pages 켜기
Settings → Pages → Build and deployment → Source: **GitHub Actions**

## 5. 첫 실행
Actions 탭 → "Desk sessions" → **Run workflow**. 5–10분 후 텔레그램 도착 + `https://<아이디>.github.io/<저장소>/` 에서 대시보드 확인.

## 참고
- 스냅샷이라 티커 즉석 검색·Refresh 는 PC 버전에서만.
- GitHub 서버(미국)에서 KRX/Yahoo 접속이 막히면 해당 패널이 비어 있을 수 있음 → Actions 로그 확인.
- Public 저장소는 60일간 커밋이 없으면 스케줄이 자동 중지됨 → Actions 탭에서 다시 Enable.

## 무료 LLM (Gemini) 연결 — 텔레그램 문장 품질 향상
1. https://aistudio.google.com 접속 → 구글 로그인 → **Get API key → Create API key**
2. 저장소 → Settings → Secrets and variables → Actions → New repository secret
   - Name: `GEMINI_API_KEY` / Secret: 발급받은 키
3. Actions → **Desk sessions** → Run workflow 로 테스트 (session: auto, wait: 끔)

## 스케줄
- Desk sessions: 08:00 / 12:00 / 16:00 KST (일찍 시작해서 정각에 발송)
- Desk alerts: 30분 간격, 중요 이벤트만. 01:00–07:00 은 무음 알림
- Dashboard refresh: 장중(09:00–15:30, 23:00–06:30 KST) 30분마다 대시보드만 갱신


## 친구들도 받게 하기 (텔레그램 채널)

1. 텔레그램 → 새 채널 만들기 → 공개 채널로 하고 주소(@아이디) 정하기
2. 채널 설정 → 관리자 → 관리자 추가 → 내 봇 검색 → "메시지 게시" 권한 켜기
3. GitHub repo → Settings → Secrets and variables → Actions → New repository secret
   - Name: `TELEGRAM_CHAT_ID`
   - Secret: `930798173,@채널아이디` (본인 + 채널 둘 다)
4. 친구들에게 `t.me/채널아이디` 링크 공유 → 구독하면 08/12/16시 메시지가 감
   (수시 알림은 기본적으로 본인에게만 감)

### 비공개 채널일 때
비공개 채널은 @주소가 없어서 숫자 ID(-100으로 시작)를 쓴다.
1. 채널 만들 때 "비공개 채널" 선택 → 봇을 관리자로 추가("메시지 게시" 켜기) → 채널에 아무 글이나 하나 올리기
2. Actions → Desk sessions → Run workflow → session: `tgfind` → 로그의 `[tgfind] channel id=-100...` 확인 (24시간 이내에 실행)
3. 그 ID를 `TELEGRAM_CHAT_ID`에 `930798173,-100...` 형태로 넣고 `tgtest`로 확인
4. 친구 초대: 채널 정보 → 초대 링크(t.me/+...) 공유. "가입 요청 승인"을 켜면 한 명씩 승인 가능
