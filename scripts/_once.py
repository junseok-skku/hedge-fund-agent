import json, os, sys, requests
sys.path.insert(0, os.getcwd())
from app import ficc as F, ficc_card as C, telegram as T
n = F.build("morning", link=T.pages_url() or None)
m = n["metrics"]; print("kr", m["kr_date"], "us", m["us_date"], m["flow10"][-3:]); print(n["telegram_html"]); print(json.dumps(n["card"], ensure_ascii=False))
assert m["kr_date"] == "2026-12-23" and m["flow10"][-1][0] == "2026-12-23"
img = C.render(n["card"]); assert img
chat = os.environ["TELEGRAM_FICC_CHAT_ID"]
for i in range(12, 0, -1):  # 봇이 마지막으로 올린 글(잘못된 모닝 노트)만 제자리에서 교체
    r = requests.post(f"{T._api()}/editMessageMedia", timeout=60, files={"p": ("ficc.png", img, "image/png")},
                      data={"chat_id": chat, "message_id": i, "media": json.dumps({"type": "photo", "media": "attach://p", "caption": n["telegram_html"], "parse_mode": "HTML"})})
    print("edit", i, r.ok, "" if r.ok else r.json().get("description"))
    if r.ok:
        break
else:
    sys.exit(1)
