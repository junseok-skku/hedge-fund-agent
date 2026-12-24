import sys,datetime as dt,json,logging
sys.path.insert(0,".")
logging.basicConfig(level=logging.INFO,format="%(levelname)s %(name)s: %(message)s")
from app import ficc as F
from app.data import rates as R
which=sys.argv[1]
if which=="close":
    D="2026-12-23"
    F._now=lambda: dt.datetime(2026,12,23,18,15,tzinfo=F.KST)
    h,u=R.ktb_history,R.ust_history
    R.ktb_history=lambda: {k:{d:v for d,v in s.items() if d<=D} for k,s in h().items()}
    R.ust_history=lambda: {k:{d:v for d,v in s.items() if d<D} for k,s in u().items()}
n=F.build(which,link="https://example.com/")
raw=n.get("_raw")
print("READY",n["ready"]); print("#####NOTE"); print(n.get("telegram_html")); print("#####METRICS"); print(json.dumps(n["metrics"],ensure_ascii=False))
if raw:
    print("flows",json.dumps({k:v[-6:] for k,v in raw["flows"].items()}))
    print("fut",raw["fut"]); print("auc",raw["ktb_auc"],raw["ust_auc"]); print("kofia",R.kofia_close("2026-12-23"))
    if which=="close":
        F.save(n)
        print("#####SERIES"); print((F.DIR/"series.json").read_text())
        print("#####ENTRY"); print((F.DIR/"2026/2026-12-23_close.json").read_text().replace("\n",""))
