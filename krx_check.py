"""KRX 로그인 진단 스크립트 (비밀번호는 출력하지 않음).

실행:  .venv\\Scripts\\python krx_check.py      (Mac: .venv/bin/python krx_check.py)
"""
import os
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
uid, pw = os.getenv("KRX_ID", ""), os.getenv("KRX_PW", "")

print("== .env 읽은 값 점검 ==")
print(f"KRX_ID: '{uid}'  (길이 {len(uid)})")
print(f"KRX_PW 길이: {len(pw)}")
if pw != pw.strip():
    print("  ⚠ 비밀번호 앞/뒤에 공백이 있습니다.")
if pw[:1] in "\"'" or pw[-1:] in "\"'":
    print("  ⚠ 비밀번호에 따옴표가 섞여 들어갔습니다.")
for ch in "#$\\=\"' ":
    if ch in pw:
        print(f"  ⚠ 비밀번호에 특수문자 '{ch}' 포함 → .env 에서 KRX_PW='비밀번호' 처럼 작은따옴표로 감싸세요.")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
PAGE = "https://data.krx.co.kr/contents/MDC/COMS/client/MDCCOMS001.cmd"
s = requests.Session()
s.get(PAGE, headers={"User-Agent": UA}, timeout=15)
s.get("https://data.krx.co.kr/contents/MDC/COMS/client/view/login.jsp?site=mdc",
      headers={"User-Agent": UA, "Referer": PAGE}, timeout=15)
payload = {"mbrNm": "", "telNo": "", "di": "", "certType": "", "mbrId": uid, "pw": pw}
r = s.post("https://data.krx.co.kr/contents/MDC/COMS/client/MDCCOMS001D1.cmd",
           data=payload, headers={"User-Agent": UA, "Referer": PAGE}, timeout=15)
print("\n== KRX 서버 응답 ==")
print("HTTP", r.status_code)
try:
    d = r.json()
    print("error_code   :", d.get("_error_code"))
    print("error_message:", d.get("_error_message"))
    if d.get("_error_code") == "CD011":
        payload["skipDup"] = "Y"
        d = s.post("https://data.krx.co.kr/contents/MDC/COMS/client/MDCCOMS001D1.cmd",
                   data=payload, headers={"User-Agent": UA, "Referer": PAGE}, timeout=15).json()
        print("(중복로그인 재시도) error_code:", d.get("_error_code"), d.get("_error_message"))
    print("\n결과:", "✅ 로그인 성공 (CD001)" if d.get("_error_code") == "CD001" else "❌ 로그인 실패")
except ValueError:
    print("JSON 아님:", r.text[:300])
