import sys,json; sys.path.insert(0,".")
import logging; logging.basicConfig(level=logging.WARNING)
from app.data import rates as R
h=R.ktb_history()
for k in("2","3","5","10","20","30","AA","CD"): 
    s=h.get(k) or {}; print("KRX",k,[(d,s[d]) for d in sorted(s)[-3:]])
f=R.futures_flows()
for k,v in f.items(): print("FLOW",k,v[-6:])
print("FUT",R.futures_quote("2026-12-24"))
u=R.ust_history(); print("UST",{k:[(d,s[d]) for d in sorted(s)[-3:]] for k,s in u.items() if k in("2","5","10","30","3")})
print("KOFIA",R.kofia_close("2026-12-24"))
