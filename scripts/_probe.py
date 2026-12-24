import requests,re,json,datetime as dt,os,traceback
UA={"User-Agent":"Mozilla/5.0"}
def show(n,f):
    print("\n=====",n)
    try: print(str(f())[:1800])
    except Exception as e: print("ERR",type(e).__name__,str(e)[:300])
def g(u,**k):
    r=requests.get(u,headers={**UA,**k.pop("h",{})},timeout=25,**k); return r
for c,n in [("010200000","3Y"),("010210000","10Y")]:
    show("ecos sample "+n,lambda:g(f"https://ecos.bok.or.kr/api/StatisticSearch/sample/json/kr/1/10/817Y002/D/20261214/20261223/{c}").text)
show("ecos items",lambda:g("https://ecos.bok.or.kr/api/StatisticItemList/sample/json/kr/1/10/817Y002").text)
show("ecos base",lambda:g("https://ecos.bok.or.kr/api/StatisticSearch/sample/json/kr/1/10/722Y001/D/20261214/20261223/0101000").text)
show("naver bond",lambda:g("https://finance.naver.com/marketindex/interestDailyQuote.naver?marketindexCd=IRR_GOVT03Y").text[600:2600])
show("naver api",lambda:g("https://m.stock.naver.com/front-api/marketIndex/prices?category=bond&reutersCode=KR10YT%3DRR&page=1&pageSize=5").text)
show("naver api2",lambda:g("https://api.stock.naver.com/marketindex/majors/bond").text)
show("ust",lambda:g("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve&field_tdr_date_value=2026&page&_format=csv").text)
for s in ["DGS2","BAMLC0A0CM","BAMLH0A0HYM2","T10YIE","DFII10","SOFR","DFEDTARU"]:
    show("fred "+s,lambda:g(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}&cosd=2026-12-10").text)
show("fiscaldata auctions",lambda:g("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/upcoming_auctions?sort=-record_date&page[size]=12").text)
show("fiscaldata results",lambda:g("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query?sort=-auction_date&page[size]=3&fields=auction_date,security_type,security_term,high_yield,bid_to_cover_ratio,indirect_bidder_accepted,total_accepted,offering_amt").text)
show("jgb",lambda:g("https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv").text[-900:])
show("mof ktb",lambda:g("https://ktb.moef.go.kr/main.do").text[:1000])
show("kofia",lambda:requests.post("https://www.kofiabond.or.kr/proframeWeb/XMLSERVICES/",headers={**UA,"Content-Type":"text/xml"},data="""<?xml version="1.0" encoding="utf-8"?><message><proframeHeader><pfmAppName>BIS-KOFIABOND</pfmAppName><pfmSvcName>BISLastAskPrcROPSrchSO</pfmSvcName><pfmFnName>listDay</pfmFnName></proframeHeader><systemHeader></systemHeader><BISComDspDatDTO><val1>20261223</val1></BISComDspDatDTO></message>""",timeout=25).text)
show("smbs",lambda:g("http://www.smbs.biz/Main.jsp").text[:500])
for u in ["https://news.einfomax.co.kr/rss/S1N2.xml","https://news.einfomax.co.kr/rss/S1N16.xml","https://news.einfomax.co.kr/rss/S1N17.xml","https://news.einfomax.co.kr/rss/allArticle.xml","https://www.yna.co.kr/rss/economy.xml"]:
    def f():
        t=g(u).text; return re.findall(r"<title>(.*?)</title>",t,re.S)[:14]
    show(u,f)
import yfinance as yf
for s in ["^IRX","^FVX","^TNX","^TYX","2YY=F","ZT=F","ZN=F","KRW=X","JPY=X","CNH=X","DX-Y.NYB","CL=F","BZ=F","GC=F","HG=F","LQD","HYG","EMB","TLT","148070.KS","114260.KS","439870.KS","^MOVE"]:
    def f():
        h=yf.Ticker(s).history(period="7d",auto_adjust=False)["Close"].round(3); fi=yf.Ticker(s).fast_info
        return {str(k)[:16]:v for k,v in h.items()},fi.get("lastPrice"),fi.get("previousClose"),fi.get("regularMarketPreviousClose")
    show("yf "+s,f)
from pykrx.website.krx.krxio import KrxWebIo
class X(KrxWebIo):
    b=""
    @property
    def bld(self): return self.b
    def fetch(self,b,**k):
        self.b="dbms/MDC/STAT/standard/"+b; return self.read(**k)
x=X()
def j(b,**k): return json.dumps(x.fetch(b,**k),ensure_ascii=False)
show("krx otc yields",lambda:j("MDCSTAT11401",inqTpCd="T",trdDd="20261223"))
show("krx 3y hist",lambda:j("MDCSTAT11402",inqTpCd="E",strtDd="20261215",endDd="20261223",bndKindTpCd="3000"))
for p in ["KRDRVFUBM3","KRDRVFUBMA","KRDRVFUBML","KRDRVFUUSD"]:
    show("krx fut "+p,lambda:j("MDCSTAT12501",trdDd="20261223",prodId=p,mktTpCd="T",rghtTpCd="T"))
for b in ["MDCSTAT13001","MDCSTAT13002","MDCSTAT13101","MDCSTAT13102","MDCSTAT13103","MDCSTAT13201","MDCSTAT13202","MDCSTAT12901","MDCSTAT12902","MDCSTAT13301","MDCSTAT12701","MDCSTAT12601","MDCSTAT12602"]:
    show("krx inv "+b,lambda:j(b,strtDd="20261216",endDd="20261223",prodId="KRDRVFUBM3",inqTpCd="1",prtType="QTY",prtCheck="SU",isuCd="KRDRVFUBM3",aggBasTpCd="",share="1",money="1")[:700])
for b in ["MDCSTAT10901","MDCSTAT11001","MDCSTAT11101","MDCSTAT11201","MDCSTAT11301"]:
    show("krx bond "+b,lambda:j(b,strtDd="20261216",endDd="20261223",trdDd="20261223",inqTpCd="1",bndMktTpCd="TB",mktId="KTS")[:700])
def menu():
    from pykrx.website.comm import webio
    s=webio.get_session() if hasattr(webio,"get_session") else requests
    t=s.get("https://data.krx.co.kr/contents/MDC/STAT/standard/MDCSTAT130.jsp",headers=UA,timeout=25).text
    return t[:300]
show("menu",menu)
