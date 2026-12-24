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
show("kofia 1223",lambda:kofia("20261223"),4000); show("kofia today",lambda:kofia("20261224"),1500)
show("td upcoming",lambda:[{k:x.get(k) for k in("securityType","securityTerm","auctionDate","offeringAmount","reopening")} for x in g("https://www.treasurydirect.gov/TA_WS/securities/upcoming?format=json").json()])
show("td auctioned",lambda:[{k:x.get(k) for k in("securityType","securityTerm","auctionDate","offeringAmount","highYield","highDiscountMargin","bidToCoverRatio","indirectBidderAccepted","totalAccepted","competitiveAccepted","primaryDealerAccepted","averageMedianYield")} for x in g("https://www.treasurydirect.gov/TA_WS/securities/auctioned?format=json&days=9").json() if x["securityType"]!="Bill"])
def moef():
    t=g("https://ktb.moef.go.kr/main.do").text
    return sorted(set(re.findall(r'(?:href|action)="([^"#]+\.do[^"]*)"[^>]*>\s*([^<]{0,30})',t)))
show("moef links",moef,6000)
for p in ["schdulBndAucSchdulCalendar.do","tisyBndAucSchdul.do","bidSchdul.do"]:
    show("moef "+p,lambda:g("https://ktb.moef.go.kr/"+p).text[:200])
from pykrx.website.comm import webio
from pykrx.website.krx.krxio import KrxWebIo
class X(KrxWebIo):
    b=""
    @property
    def bld(self): return self.b
    def fetch(self,b,**k): self.b="dbms/MDC/STAT/standard/"+b; return self.read(**k)
x=X()
s=webio.get_session()
def jsp(n):
    t=s.session.get(f"https://data.krx.co.kr/contents/MDC/STAT/standard/{n}.jsp",headers=s.get_headers(),timeout=25).text
    h=re.findall(r'\[\d{5}\][^<]*',t)[:1]
    return h, re.findall(r"MDCSTAT\d{5}",t), [re.sub(r"\s+"," ",m) for m in re.findall(r"<(?:input|select|option)[^>]*>",t)][:60]
for n in ["MDCSTAT131","MDCSTAT132"]: show("jsp "+n,lambda:jsp(n),5000)
for n in ["MDCSTAT126","MDCSTAT129","MDCSTAT133","MDCSTAT134","MDCSTAT135","MDCSTAT108","MDCSTAT109","MDCSTAT112","MDCSTAT113"]: show("jsp "+n,lambda:jsp(n)[:2],300)
base=dict(strtDd="20261217",endDd="20261217",prodId="KRDRVFUBM3")
i=0
for extra in [dict(inqTpCd="1"),dict(inqTpCd="2"),dict(inqTpCd="1",prtType="QTY",prtCheck="SU"),dict(inqTpCd="2",prtType="QTY",prtCheck="SU"),dict(inqTpCd="1",mktTpCd="T",rghtTpCd="T"),dict(inqTpCd="1",isuCd="KRDRVFUBM3",isuCd2="KRDRVFUBM3",aggBasTpCd="0"),dict(inqTpCd="1",secugrpId="KRDRVFUBM3"),dict(inqTpCd="1",juya="ALL",isuOpt="KRDRVFUBM3")]:
    for b in ["MDCSTAT13101","MDCSTAT13102","MDCSTAT13103"]:
        show(f"{b} {extra}",lambda:json.dumps(x.fetch(b,**{**base,**extra}),ensure_ascii=False).replace("ACC_","")[:900],700)
