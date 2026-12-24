import requests,re,json
from concurrent.futures import ThreadPoolExecutor
UA={"User-Agent":"Mozilla/5.0"}
def show(n,f,c=2500):
    try: r=str(f())[:c]
    except Exception as e: r=f"ERR {type(e).__name__} {str(e)[:300]}"
    print("\n=====",n,"\n"+r,flush=True)
g=lambda u,**k: requests.get(u,headers=UA,timeout=20,**k)
def kofia(d):
    t=requests.post("https://www.kofiabond.or.kr/proframeWeb/XMLSERVICES/",headers={**UA,"Content-Type":"text/xml"},data=f"""<?xml version="1.0" encoding="utf-8"?><message><proframeHeader><pfmAppName>BIS-KOFIABOND</pfmAppName><pfmSvcName>BISLastAskPrcROPSrchSO</pfmSvcName><pfmFnName>listDay</pfmFnName></proframeHeader><systemHeader></systemHeader><BISComDspDatDTO><val1>{d}</val1></BISComDspDatDTO></message>""",timeout=25).text
    return "\n".join(" | ".join(f"{k}={v.strip()}" for k,v in re.findall(r"<(val\d+)>([^<]+)</",b)) for b in t.split("<BISComDspDatDTO>")[1:])

from pykrx.website.comm import webio
from pykrx.website.krx.krxio import KrxWebIo
class X(KrxWebIo):
    b=""
    @property
    def bld(self): return self.b
    def fetch(self,b,**k): self.b="dbms/MDC/STAT/standard/"+b; return self.read(**k)
x=X()
s=webio.get_session()


def js():
    t=s.session.get("https://data.krx.co.kr/contents/MDC/STAT/standard/MDCSTAT131.jsp",headers=s.get_headers(),timeout=25).text
    i=t.index("13101"); return "\n".join(l for l in t[max(0,i-7000):i+3500].splitlines() if l.strip())
show("js submit",js,11000)
def res():
    r=s.session.get("https://data.krx.co.kr/comm/bldAttendant/executeForResourceBundle.cmd",headers=s.get_headers(),params=dict(baseName="krx.mdc.i18n.component",key="B173.bld",locale="ko"),timeout=25).json()
    return r["result"]["output"]
show("B173",res,4000)
try: opts=[list(o.values()) for o in res()]
except Exception: opts=[]
for v,n in [o[:2] for o in opts]:
    if "국채" in n or "달러" in n:
        for k in ("isuCd","prodId","both"):
            p={"isuCd":v,"prodId":v} if k=="both" else {k:v}
            show(f"13101 {n} {v} {k}",lambda:[(r["INVST_TP_NM"],r["NETBID_TRDVOL"]) for r in x.fetch("MDCSTAT13101",locale="ko_KR",inqTpCd="1",prtType="QTY",prtCheck="SUN",aggBasTpCd="",share="1",money="1",strtDd="20261217",endDd="20261217",**p)["output"]],500)
