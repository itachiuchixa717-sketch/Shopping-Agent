"""Dinilu's explicitly public read-only developer catalogue. One vendor, no orders."""
from urllib.parse import urlsplit,urljoin
from urllib.request import build_opener,Request,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from urllib.robotparser import RobotFileParser
import re, json, time, threading

ORIGIN="https://dinilu.nl"
ENDPOINT=ORIGIN+"/api/products"
POLICY=ORIGIN+"/robots.txt"
USER_AGENT="ShoppingAgent/2.1 (public supplier catalogue demo)"
PROVIDER="Dinilu Netherlands B.V."
MAX_BYTES=2_000_000
DOCS="https://dinilu.nl/en/about-us/developers"
_cache=None
_last_attempt=0.0
_lock=threading.Lock()

class CatalogUnavailable(RuntimeError):pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def _get(url,accept,limit):
    if url not in (ENDPOINT,POLICY):raise CatalogUnavailable("Only public developer catalogue/robots are allowed")
    opener=build_opener(NoRedirect())
    req=Request(url,headers={"User-Agent":USER_AGENT,"Accept":accept})
    with opener.open(req,timeout=10) as r:
        raw=r.read(limit+1)
        if r.status!=200 or len(raw)>limit:raise CatalogUnavailable("Catalogue response limit or status")
        return raw,r.headers.get("Content-Type","")

def _load():
    global _cache,_last_attempt
    with _lock:
        now=time.monotonic()
        if _cache is not None and now-_cache[0]<86400:return _cache[1]
        if _last_attempt and now-_last_attempt<60:
            raise CatalogUnavailable("Повторный запрос отложен; подождите минуту")
        _last_attempt=now
        try:
            raw,_=_get(POLICY,"text/plain",128000)
            rules=raw.decode("utf-8","replace")
            parser=RobotFileParser();parser.parse(rules.splitlines())
            if "<html" in rules.lower() or not parser.can_fetch(USER_AGENT,ENDPOINT):
                raise CatalogUnavailable("Правила robots.txt не разрешают чтение каталога")
        except HTTPError as exc:
            if exc.code!=404:raise CatalogUnavailable(f"robots.txt HTTP {exc.code}: запрос каталога не выполнен") from None
        except (URLError,OSError):
            raise CatalogUnavailable("robots.txt недоступен: запрос каталога не выполнен") from None
        try:
            raw,ctype=_get(ENDPOINT,"application/json",MAX_BYTES)
            if "json" not in ctype.lower():raise CatalogUnavailable("Официальный API не вернул JSON")
            data=json.loads(raw)
            if not isinstance(data,list) or any(not isinstance(x,dict) for x in data):
                raise CatalogUnavailable("Неожиданный формат официального каталога")
        except HTTPError as exc:
            if exc.code==429:
                # The public catalogue is usually stable; no immediate retries.
                try:_last_attempt=time.monotonic()+max(0,int(exc.headers.get("Retry-After","60"))-60)
                except (ValueError,TypeError):_last_attempt=time.monotonic()+3600
            raise CatalogUnavailable(f"Каталог недоступен: HTTP {exc.code}") from None
        except (URLError,OSError,ValueError):
            raise CatalogUnavailable("Публичный каталог недоступен") from None
        _cache=(now,data)
        return data

def product_terms(query):
    q=" ".join(query.casefold().split())
    # Small transparent multilingual dictionary; no external translation.
    if "карандаш" in q or re.search(r"\bpencils?\b",q):return ("pencil","potlood","potloden")
    if "кружк" in q or "чашк" in q or re.search(r"\b(?:cups?|mugs?)\b",q):return ("cup","mug","beker","mok","kopje")
    if "ручк" in q or re.search(r"\bpens?\b",q):return ("pen","ballpoint","balpen")
    if "блокнот" in q or "тетрад" in q or "notebook" in q:return ("notebook","notepad","notitieboek")
    if "сумк" in q or "bag" in q:return ("bag","tas","zak")
    tokens=re.findall(r"[a-z0-9]+",q)
    if not tokens or any(ord(c)>127 for c in q):return ()
    # Unmapped English terms must ALL appear in the title.
    return tuple(tokens)

def search(query,countries=()):
    if countries and "NL" not in countries:
        return [],"Каталог представляет одного поставщика из Нидерландов; страна не входит в фильтр"
    terms=product_terms(query)
    if not terms:return [],"Для этого языка/товара нет локального словаря; уточните название по-английски"
    data=_load()
    mapped=any(x in terms for x in ("pencil","potlood","cup","mug","pen","notebook","bag"))
    rows=[]
    for item in data:
        title=str(item.get("title","")).strip()
        if not title:continue
        words=set(re.findall(r"[\w]+",title.casefold()))
        hits=sum(any(w==t or w.startswith(t) for w in words) for t in terms)
        if (mapped and hits==0) or (not mapped and hits<len(terms)):continue
        url=urljoin(ORIGIN,str(item.get("url","")))
        p=urlsplit(url)
        if p.scheme!="https" or p.netloc!="dinilu.nl" or not p.path or any(x in p.path.lower() for x in ("/cart","/checkout","/api/","/user/")):
            continue
        rows.append((hits,{"seller_key":"dinilu","seller":PROVIDER,"country":"NL","title":title[:300],
                           "url":url,"source_url":ENDPOINT,"source":"dinilu_public_catalog"}))
    rows.sort(key=lambda x:(-x[0],x[1]["title"]))
    # Multiple products from a single seller are NOT multiple sellers.
    if not rows:return [],"В открытом каталоге Dinilu совпадений по товару нет"
    row=rows[0][1]
    row["note"]=f"В каталоге совпадений: {len(rows)}; показан один поставщик. Нет подтверждённых цены, наличия, доставки или оптовых условий. Каталог может быть кеширован до 24 ч в текущем сеансе."
    return [row],f"Найден 1 поставщик (совпадающих карточек: {len(rows)}); условия требуют проверки"
