import sys,datetime as dt,json,logging,base64
sys.path.insert(0,".")
logging.basicConfig(level=logging.WARNING)
from app import ficc as F, ficc_card as C
from app.data import rates as R
which=sys.argv[1]
if which=="close":
    D="2026-12-23"
    F._now=lambda: dt.datetime(2026,12,23,18,15,tzinfo=F.KST)
    h,u=R.ktb_history,R.ust_history
    R.ktb_history=lambda: {k:{d:v for d,v in s.items() if d<=D} for k,s in h().items()}
    R.ust_history=lambda: {k:{d:v for d,v in s.items() if d<D} for k,s in u().items()}
n=F.build(which,link="https://junseok-skku.github.io/hedge-fund-agent/")
n.pop("_raw",None)
print("#####H",F.N.collect(tuple(F.NEWS.items()), hours=14, limit=40) and [x["title"] for x in F.N.collect(tuple(F.NEWS.items()), hours=14, limit=40)][:22])
print("#####J"+json.dumps(n,ensure_ascii=False,default=str))
im=C.render(n["card"]); print("#####P"+(base64.b64encode(im).decode() if im else "NONE"))
