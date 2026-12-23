"""Price observations and manual review; no checkout or communication."""
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from datetime import datetime, timezone
import ipaddress
import json
import re
from . import db

CURRENCIES = {"USD", "EUR", "RUB", "UZS", "KZT", "CNY", "TRY", "AED", "GBP", "JPY", "CAD", "INR", "CHF", "SEK", "NOK", "DKK", "AUD", "NZD", "PLN"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS offers(
 id INTEGER PRIMARY KEY,
 job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 title TEXT NOT NULL, url TEXT NOT NULL, country TEXT NOT NULL DEFAULT '',
 price TEXT, currency TEXT, shipping TEXT, condition_text TEXT NOT NULL DEFAULT '',
 source TEXT NOT NULL, observed_at TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
 review_status TEXT NOT NULL DEFAULT 'pending',
 UNIQUE(job_id,url)
)
"""

def init_db():
    db.init_db()
    with db.connect() as c:
        c.execute(SCHEMA)

def amount(value, *, required=False):
    if value is None or value == "":
        if required: raise ValueError("Amount is required")
        return None
    try:
        d=Decimal(str(value).strip().replace(",","."))
    except InvalidOperation:
        raise ValueError("Amount must be a decimal")
    if not d.is_finite() or d < 0 or d > 10**12 or d.as_tuple().exponent < -4:
        raise ValueError("Invalid amount")
    return str(d)

def currency_code(code):
    result=str(code or "").strip().upper()
    if result not in CURRENCIES:
        raise ValueError("Choose an explicit supported currency code")
    return result

def canonical_url(value):
    p=urlsplit(str(value).strip())
    if p.scheme.lower() not in ("http","https") or not p.hostname or p.username or p.password:
        raise ValueError("Enter a public HTTP(S) product URL")
    hostname=p.hostname.lower()
    if hostname=="localhost" or "." not in hostname or hostname.endswith((".local",".internal",".localhost")):
        raise ValueError("Enter a public product URL")
    try:
        addr=ipaddress.ip_address(hostname)
        if not addr.is_global: raise ValueError("Private address not allowed")
    except ValueError as exc:
        if str(exc)=="Private address not allowed": raise
    # Preserve the product path and identifying query parameters.
    query=urlencode([(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
                     if not (k.lower().startswith("utm_") or k.lower() in {"gclid","fbclid","yclid"})])
    return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path or "/",query,""))

def add_offer(job_id, title, url, price=None, currency=None, shipping=None,
              country="", condition_text="", source="manual", notes=""):
    jid=int(job_id)
    title=str(title).strip()
    if not title or len(title)>500: raise ValueError("Title is required (max 500 characters)")
    url=canonical_url(url)
    price=amount(price)
    shipping=amount(shipping)
    if price is None and shipping is not None: raise ValueError("Enter item price first")
    currency=currency_code(currency) if price is not None else None
    if source not in ("manual","serper_snippet","demo","apple_books"):
        raise ValueError("Unsupported data source")
    if len(str(notes))>2000: raise ValueError("Notes too long")
    with db.connect() as c:
        if not c.execute("SELECT id FROM jobs WHERE id=?", (jid,)).fetchone():
            raise ValueError("Job not found")
        # A new observation invalidates earlier review only when quote details change.
        c.execute("""
        INSERT INTO offers(job_id,title,url,country,price,currency,shipping,condition_text,source,observed_at,notes)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(job_id,url) DO UPDATE SET title=excluded.title,country=excluded.country,
          price=excluded.price,currency=excluded.currency,shipping=excluded.shipping,
          condition_text=excluded.condition_text,source=excluded.source,observed_at=excluded.observed_at,notes=excluded.notes,
          review_status=CASE WHEN offers.price IS excluded.price AND offers.currency IS excluded.currency
             AND offers.shipping IS excluded.shipping AND offers.condition_text IS excluded.condition_text
             AND offers.source IS excluded.source THEN offers.review_status ELSE 'pending' END
        WHERE NOT (offers.source='manual' AND excluded.source='serper_snippet')
        """,(jid,title,url,str(country)[:100],price,currency,shipping,str(condition_text)[:80],source,
             datetime.now(timezone.utc).isoformat(),str(notes)))
        return c.execute("SELECT id FROM offers WHERE job_id=? AND url=?", (jid,url)).fetchone()[0]

def set_review(offer_id, status):
    if status not in {"pending","shortlisted","rejected"}: raise ValueError("Invalid review status")
    with db.connect() as c:
        if not c.execute("UPDATE offers SET review_status=? WHERE id=?",(status,int(offer_id))).rowcount:
            raise ValueError("Offer not found")

def list_offers(job_id):
    job=db.get_job(job_id)
    if not job: raise ValueError("Job not found")
    budget=Decimal(str(job["max_price"])) if job["max_price"] is not None else None
    currency=job["currency"].upper()
    with db.connect() as c:
        rows=[dict(x) for x in c.execute("SELECT * FROM offers WHERE job_id=?",(job_id,))]
    for row in rows:
        price=Decimal(row["price"]) if row["price"] is not None else None
        shipping=Decimal(row["shipping"]) if row["shipping"] is not None else None
        total=(price+shipping) if price is not None and shipping is not None else None
        row["total"]=str(total) if total is not None else None
        if row["review_status"]=="rejected": state="rejected"
        elif price is None: state="price_unknown"
        elif row["currency"] != currency: state="other_currency"
        elif row["source"]=="serper_snippet": state="unverified_snippet"
        elif shipping is None: state="shipping_unknown"
        elif budget is None: state="comparable"
        elif total <= budget: state="within_budget"
        else: state="over_budget"
        row["comparison"]=state
    priority={x:i for i,x in enumerate(["within_budget","comparable","over_budget","shipping_unknown",
                                        "unverified_snippet","other_currency","price_unknown","rejected"])}
    return sorted(rows,key=lambda x:(priority[x["comparison"]],
           Decimal(x["total"]) if x["total"] is not None and x["currency"]==currency else Decimal("Infinity"),x["id"]))

def import_offers(job_id, file_path):
    with open(file_path,encoding="utf-8-sig") as f: rows=json.load(f)
    if not isinstance(rows,list): raise ValueError("JSON must contain a list of offers")
    ids=[]
    for row in rows:
        if not isinstance(row,dict): raise ValueError("Each offer must be an object")
        ids.append(add_offer(job_id,**row))
    return ids

# Extract only a single explicitly labelled amount; never guess ambiguous dollar or local currency.
PRICE_RE=re.compile(r"(?<!\w)(\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d{1,2})?)\s*(USD|EUR|RUB|UZS|KZT|CNY|TRY|AED|GBP|JPY|CAD|INR|₽|€|₸)(?!\w)", re.I)
def snippet_price(text):
    found=PRICE_RE.findall(str(text))
    if len(found)!=1: return None,None
    value, code=found[0]
    # Explicitly avoid mixed price expressions/ranges/installments.
    if re.search(r"(?i)(?:\bfrom\b|\bот\s|\bper month\b|в месяц|рассроч|installment|[\d]\s*[–—-]\s*\d)",str(text)):
        return None,None
    value=re.sub(r"[ \u00a0\u202f]","",value)
    code={"₽":"RUB","€":"EUR","₸":"KZT"}.get(code,code.upper())
    try: return amount(value), currency_code(code)
    except ValueError: return None,None

def search_job_offers(job_id, per_country=8):
    """Uses the explicitly configured Serper provider, not page/contact crawling."""
    from .config import env
    if env("SHOPPING_AGENT_DEMO"): raise RuntimeError("Search disabled in demo mode")
    from .search.serper import search
    from .search_countries import COUNTRY_CODES
    job=db.get_job(job_id)
    if not job: raise ValueError("Job not found")
    countries=[x.strip() for x in (job["countries"] or "").split(",") if x.strip()] or [""]
    ids=[]
    for country in countries:
        query=job["query"] + (" "+country if country else "") + " price buy"
        for r in search(query, COUNTRY_CODES.get(country.lower()),per_country):
            price,code=snippet_price(r["snippet"])
            try:
                ids.append(add_offer(job_id,r["title"] or r["url"],r["url"],price,code,
                                     country=country,source="serper_snippet",notes=r["snippet"][:2000]))
            except ValueError:
                continue
    return len(set(ids))
