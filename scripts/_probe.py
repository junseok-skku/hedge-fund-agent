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

def txt(u,n=0,**k):
    t=(requests.post(u,headers=UA,timeout=20,data=k) if k else g(u)).text
    t=re.sub(r"(?s)<(script|style|header|nav|footer).*?</\1>","",t); t=re.sub(r"<[^>]+>","|",t); return re.sub(r"[\s|]*\|[\s|]*","|",t)
def raw(u): 
    t=g(u).text; return re.findall(r"(?s)<form.*?</form>",t)[:3], re.findall(r"url\s*:\s*['\"][^'\"]+",t)[:10], re.findall(r"action\s*=\s*['\"][^'\"]+",t)[:10]
for p in ["ntndbtFtslTrend.do","bidResult.do","stsBidResult.do","mnbyIsuCldr.do","isuNdReprchsPblanc.do"]:
    show("moef "+p,lambda:txt("https://ktb.moef.go.kr/"+p)[-3500:],3500)
    show("moef raw "+p,lambda:raw("https://ktb.moef.go.kr/"+p),2500)
show("td raw up",lambda:json.dumps([{k:v for k,v in x.items() if v} for x in g("https://www.treasurydirect.gov/TA_WS/securities/upcoming?format=json").json() if x["securityType"]!="Bill"][0]),2500)
show("td raw auc",lambda:json.dumps([{k:v for k,v in x.items() if v} for x in g("https://www.treasurydirect.gov/TA_WS/securities/auctioned?format=json&days=9").json() if x["securityType"]!="Bill"][-1]),5000)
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
    return t[t.index("<script"):]
show("jsp131 js",js,9000)
for d in [dict(strtDd="20261217",endDd="20261217",isuCd="KR4A65730009"),dict(strtDd="20261217",endDd="20261217",isuCd="KRDRVFUBM3",isuCd2=""),dict(strtDd="20261217",endDd="20261217",isuCd="BM3"),dict(strtDd="20261217",endDd="20261217",isuCd="ALL")]:
    for pt in ("QTY","AMT"):
        show(f"13101 {d} {pt}",lambda:[(r["INVST_TP_NM"],r["NETBID_TRDVOL"]) for r in x.fetch("MDCSTAT13101",locale="ko_KR",prodId="KRDRVFUBM3",inqTpCd="1",prtType=pt,prtCheck="SUN",isuOpt="ALL",aggBasTpCd="",share="1",money="1",csvxls_isNo="false",**d)["output"]],600)
