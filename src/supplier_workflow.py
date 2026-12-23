"""Isolated supplier sourcing, drafts and fictional negotiation. Never sends messages."""
from decimal import Decimal
import re
from . import db,offers

SCHEMA="""
CREATE TABLE IF NOT EXISTS sourcing_jobs(
 job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
 quantity INTEGER NOT NULL, destination TEXT NOT NULL, mode TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sourcing_candidates(
 id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES sourcing_jobs(job_id) ON DELETE CASCADE,
 source TEXT NOT NULL, seller_key TEXT NOT NULL, seller TEXT NOT NULL, country TEXT NOT NULL,
 title TEXT NOT NULL, url TEXT NOT NULL, source_url TEXT NOT NULL, observed_at TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '', fixture_key TEXT,
 stage TEXT NOT NULL DEFAULT 'discovered', review TEXT NOT NULL DEFAULT 'pending',
 available INTEGER, moq INTEGER, unit_price TEXT, currency TEXT, shipping TEXT, delivery TEXT,
 warranty TEXT, payment TEXT,
 UNIQUE(job_id,source,seller_key)
);
CREATE TABLE IF NOT EXISTS sourcing_messages(
 id INTEGER PRIMARY KEY, candidate_id INTEGER NOT NULL REFERENCES sourcing_candidates(id) ON DELETE CASCADE,
 kind TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(candidate_id,kind)
);
CREATE TABLE IF NOT EXISTS sourcing_events(
 id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES sourcing_jobs(job_id) ON DELETE CASCADE,
 action TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL
)
"""
COUNTRIES={"cn":"CN","china":"CN","китай":"CN","uz":"UZ","uzbekistan":"UZ","узбекистан":"UZ",
           "kz":"KZ","kazakhstan":"KZ","казахстан":"KZ","ru":"RU","russia":"RU","россия":"RU",
           "nl":"NL","netherlands":"NL","нидерланды":"NL","голландия":"NL","us":"US","usa":"US","сша":"US",
           "de":"DE","germany":"DE","германия":"DE","tr":"TR","turkey":"TR","турция":"TR"}
PAYMENT={"unspecified":"уточнить варианты оплаты","invoice":"оплата по счёту после проверки",
         "card":"уточнить возможность оплаты картой"}

# Fully fictional suppliers and prices, not derived from real companies.
FIXTURES={
 "pencil-a":dict(category="pencil",seller="DEMO Pencil Factory A",country="CN",title="Карандаши HB деревянные",
  english="wooden HB graphite pencils",currency="USD",unit="0.12",ship="35",moq=100,available=True,delivery="7–12 дней",warranty="замена брака",payment="оплата по счёту"),
 "pencil-b":dict(category="pencil",seller="DEMO Stationery B",country="UZ",title="Простые карандаши HB",
  english="HB graphite pencils",currency="USD",unit="0.09",ship="85",first_shipping_unknown=True,moq=100,available=True,delivery="4–6 дней",warranty="возврат брака",payment="оплата по счёту"),
 "pencil-c":dict(category="pencil",seller="DEMO Office C",country="KZ",title="Карандаши графитовые HB",
  english="HB graphite pencils",currency="KZT",unit="45",ship="3500",moq=100,available=True,delivery="5–8 дней",warranty="замена брака",payment="оплата по счёту"),
 "pencil-d":dict(category="pencil",seller="DEMO Wholesale D",country="CN",title="Карандаши HB",
  english="HB graphite pencils",currency="USD",unit="0.07",ship="25",moq=2000,available=False,delivery="не подтверждена",warranty="не подтверждена",payment="не подтверждена"),
 "pen-a":dict(category="pen",seller="DEMO Pen Works A",country="CN",title="Шариковые ручки синие",
  english="blue ballpoint pens",currency="USD",unit="0.22",ship="30",moq=100,available=True,delivery="10 дней",warranty="замена брака",payment="оплата по счёту"),
 "pen-b":dict(category="pen",seller="DEMO Office Pens B",country="UZ",title="Шариковые ручки",
  english="ballpoint pens",currency="USD",unit="0.18",ship="45",first_shipping_unknown=True,moq=50,available=True,delivery="5 дней",warranty="замена брака",payment="оплата по счёту"),
 "notebook-a":dict(category="notebook",seller="DEMO Paper Factory A",country="CN",title="Блокноты A5",
  english="A5 notebooks",currency="USD",unit="0.8",ship="50",moq=100,available=True,delivery="12 дней",warranty="замена брака",payment="оплата по счёту")
}
def init_db():
    offers.init_db()
    with db.connect() as c:c.executescript(SCHEMA)

def country_codes(text):
    if not text.strip():return ()
    parts=[x.strip().casefold() for x in str(text).split(",") if x.strip()]
    if any(x not in COUNTRIES for x in parts):
        raise ValueError("Страны: CN, UZ, KZ, RU, NL, US, DE, TR или их названия")
    return tuple(dict.fromkeys(COUNTRIES[x] for x in parts))

def category(query):
    text=query.casefold()
    if any(x in text for x in ("точилк","ластик","refill","sharpener","цветн","colored","coloured","механич","mechanical","2b","2б","4b","4б")):
        return None
    if "карандаш" in text or re.search(r"\bpencils?\b",text):return "pencil"
    if re.search(r"ручк|ballpoint|\bpens?\b",text):return "pen"
    if re.search(r"блокнот|notebook",text):return "notebook"
    return None

def event(c,jid,action,detail):
    c.execute("INSERT INTO sourcing_events(job_id,action,detail,created_at) VALUES(?,?,?,?)",(jid,action,detail[:500],db.now()))

def create_direction(name,query,quantity,countries="",destination="",budget=None,currency="USD",
                     condition="new",payment="unspecified",mode="fixture"):
    name,query=str(name).strip(),str(query).strip()
    if not name or not query or len(name)>200 or len(query)>200:
        raise ValueError("Введите название и товар (до 200 символов)")
    try:qty=int(quantity)
    except (ValueError,TypeError):raise ValueError("Введите целое количество") from None
    if qty<=0 or qty>100000:raise ValueError("Количество от 1 до 100000")
    countries=country_codes(countries)
    destination=str(destination).strip()
    if len(destination)>100:raise ValueError("Укажите лишь город/страну доставки")
    price=offers.amount(budget,required=True)
    currency=offers.currency_code(currency)
    if condition not in ("new","any"):raise ValueError("Состояние: новое или любое")
    if payment not in PAYMENT:raise ValueError("Выберите безопасное предпочтение по оплате")
    if mode not in ("fixture","live_catalog"):raise ValueError("Неизвестный источник")
    with db.connect() as c:
        cur=c.execute("""INSERT INTO jobs(name,query,countries,max_price,currency,condition_text,payment,auto_outreach,created_at)
                         VALUES(?,?,?,?,?,?,?,?,?)""",(name,query,",".join(countries),float(price),currency,condition,payment,0,db.now()))
        jid=cur.lastrowid
        c.execute("INSERT INTO sourcing_jobs(job_id,quantity,destination,mode) VALUES(?,?,?,?)",(jid,qty,destination,mode))
        event(c,jid,"created",f"Направление создано: {qty} шт., источник {mode}")
    return jid

def directions():
    with db.connect() as c:return [dict(x) for x in c.execute("SELECT j.*,s.quantity,s.destination,s.mode FROM jobs j JOIN sourcing_jobs s ON s.job_id=j.id ORDER BY j.id")]
def get_direction(jid):
    with db.connect() as c:
        row=c.execute("SELECT j.*,s.quantity,s.destination,s.mode FROM jobs j JOIN sourcing_jobs s ON s.job_id=j.id WHERE j.id=?",(int(jid),)).fetchone()
        if not row:raise ValueError("Направление не найдено")
        return dict(row)

def fixture_search(query,codes=()):
    product=category(query)
    rows=[]
    for key,item in FIXTURES.items():
        if item["category"]!=product or codes and item["country"] not in codes:continue
        rows.append(dict(seller_key=key,seller=item["seller"],country=item["country"],title=item["title"],
                         source="fixture",url="https://"+key+".example/catalog",source_url="synthetic://"+key,
                         note="Вымышленный поставщик; условия выдаются только при учебном диалоге",fixture_key=key))
    return rows,(f"Учебный каталог: {len(rows)} отдельных поставщиков" if rows else "Учебный каталог не содержит совпадений; ничего не придумано")

def discover(jid):
    job=get_direction(jid);codes=tuple(x for x in job["countries"].split(",") if x)
    if job["mode"]=="fixture":rows,message=fixture_search(job["query"],codes)
    else:
        from .search.supplier_catalog import search,CatalogUnavailable
        try:rows,message=search(job["query"],codes)
        except CatalogUnavailable as exc:
            rows=[];message=f"Живой поиск недоступен: {exc}. Учебные данные не подставлялись."
    with db.connect() as c:
        for x in rows:
            c.execute("""INSERT INTO sourcing_candidates(job_id,source,seller_key,seller,country,title,url,source_url,observed_at,note,fixture_key)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?)
                         ON CONFLICT(job_id,source,seller_key) DO NOTHING""",
                      (jid,x["source"],x["seller_key"],x["seller"],x["country"],x["title"],x["url"],x["source_url"],db.now(),x.get("note",""),x.get("fixture_key")))
        event(c,jid,"searched",message)
    return message

def candidate(cid):
    with db.connect() as c:
        x=c.execute("SELECT * FROM sourcing_candidates WHERE id=?",(int(cid),)).fetchone()
        if not x:raise ValueError("Поставщик не найден")
        return dict(x)
def messages(cid):
    with db.connect() as c:return [dict(x) for x in c.execute("SELECT * FROM sourcing_messages WHERE candidate_id=? ORDER BY id",(int(cid),))]
def events(jid):
    with db.connect() as c:return [dict(x) for x in c.execute("SELECT * FROM sourcing_events WHERE job_id=? ORDER BY id DESC LIMIT 20",(jid,))]

def _draft_body(job,row):
    destination=job["destination"] or "уточнить направление доставки"
    payment=PAYMENT[job["payment"]]
    if row["country"] in ("UZ","KZ","RU"):
        return (f"Здравствуйте, {row['seller']}! Рассматриваем {job['quantity']} шт. товара «{row['title']}»; "
                f"исходный запрос: {job['query']}. Подскажите состояние, наличие, минимальную партию, цену за единицу и валюту, "
                f"стоимость и сроки доставки в {destination}, условия гарантии/возврата брака и допустимую оплату. "
                f"Предпочтение: {payment}. Просим предварительную информацию, это не заказ.")
    payment_en={"invoice":"payment against invoice after review","card":"card payment if available","unspecified":"please specify accepted terms"}[job["payment"]]
    item=FIXTURES.get(row["fixture_key"],{}).get("english",row["title"])
    return (f"Hello {row['seller']}, we are evaluating {job['quantity']} units of {item}. "
            f"Could you confirm condition, stock, minimum order quantity, unit price/currency, shipping cost and lead time to {destination}, "
            f"warranty or defective-item policy, and accepted payment terms? Preference: {payment_en}. "
            "This is an information request only, not an order.")

def _msg(c,cid,kind,body):
    c.execute("INSERT OR IGNORE INTO sourcing_messages(candidate_id,kind,body,created_at) VALUES(?,?,?,?)",
              (cid,kind,body,db.now()))

def prepare_draft(cid):
    row=candidate(cid);job=get_direction(row["job_id"])
    with db.connect() as c:
        cur=c.execute("UPDATE sourcing_candidates SET stage='draft_ready' WHERE id=? AND stage='discovered'",(cid,))
        if cur.rowcount:
            _msg(c,cid,"draft",_draft_body(job,row))
            event(c,row["job_id"],"draft",f"{row['seller']}: индивидуальный черновик, не отправлен")
    return candidate(cid)["stage"]

def _quote(row,job):
    currency=row["currency"]
    total=None
    if row["unit_price"] is not None and row["shipping"] is not None:
        total=Decimal(row["unit_price"])*job["quantity"]+Decimal(row["shipping"])
    if row["available"]==0:comparison="unavailable"
    elif row["moq"] is not None and row["moq"]>job["quantity"]:comparison="moq_too_high"
    elif row["unit_price"] is None:comparison="quote_unknown"
    elif currency!=job["currency"]:comparison="other_currency"
    elif row["shipping"] is None:comparison="shipping_unknown"
    elif total>Decimal(str(job["max_price"])):comparison="over_budget"
    else:comparison="within_budget"
    return (str(total) if total is not None else None,comparison)

def simulate_reply(cid):
    row=candidate(cid);job=get_direction(row["job_id"])
    if row["source"]!="fixture" or job["mode"]!="fixture" or row["fixture_key"] not in FIXTURES:
        raise ValueError("Нельзя подменять ответ реального поставщика симуляцией")
    if row["stage"] not in ("draft_ready","needs_clarification"):raise ValueError("Сначала подготовьте черновик; повторные ответы не дублируются")
    f=FIXTURES[row["fixture_key"]]
    follow=row["stage"]=="needs_clarification"
    shipping=None if f.get("first_shipping_unknown") and not follow else f["ship"]
    if not f["available"]:stage="unavailable"
    elif shipping is None:stage="needs_clarification"
    else:stage="review_ready"
    body=(f"УЧЕБНЫЙ ОТВЕТ. Наличие: {'да' if f['available'] else 'нет'}. MOQ: {f['moq']} шт. "
          f"Цена: {f['unit']} {f['currency']}/шт. Доставка: {shipping+' '+f['currency'] if shipping is not None else 'уточним отдельно'}. "
          f"Срок: {f['delivery']}. Гарантия: {f['warranty']}. Оплата: {f['payment']}.")
    with db.connect() as c:
        updated=c.execute("""UPDATE sourcing_candidates SET available=?,moq=?,unit_price=?,currency=?,shipping=?,
                  delivery=?,warranty=?,payment=?,stage=?,review='pending' WHERE id=? AND stage=?""",
                (int(f["available"]),f["moq"],f["unit"],f["currency"],shipping,f["delivery"],f["warranty"],f["payment"],stage,cid,row["stage"]))
        if updated.rowcount!=1:return candidate(cid)["stage"]
        _msg(c,cid,"simulated_reply_2" if follow else "simulated_reply_1",body)
        if stage=="needs_clarification":
            text="Спасибо. Уточните полную стоимость доставки и валюту до указанного города; без этого не можем сравнить итоговую цену."
            if row["country"] not in ("UZ","KZ","RU"):text="Thank you. Please confirm the total shipping cost and currency to the requested destination."
            _msg(c,cid,"draft_followup",text)
        event(c,row["job_id"],"simulation",f"{row['seller']}: {stage}; не реальное сообщение")
    return stage

def review(cid,status):
    if status not in ("pending","shortlisted","rejected"):raise ValueError("Неизвестное решение")
    row=candidate(cid);job=get_direction(row["job_id"]);total,comparison=_quote(row,job)
    if status=="shortlisted" and (row["stage"]!="review_ready" or comparison!="within_budget"):
        raise ValueError("В итоговый список можно включить только полную учебную котировку в заданном бюджете")
    with db.connect() as c:
        c.execute("UPDATE sourcing_candidates SET review=? WHERE id=?",(status,cid))
        event(c,row["job_id"],"review",f"{row['seller']}: ручное решение {status}; заказа нет")

def results(jid):
    job=get_direction(jid)
    with db.connect() as c:
        rows=[dict(x) for x in c.execute("SELECT * FROM sourcing_candidates WHERE job_id=?",(jid,))]
    ranks={"within_budget":0,"over_budget":1,"shipping_unknown":2,"other_currency":3,
           "quote_unknown":4,"moq_too_high":5,"unavailable":6}
    for x in rows:
        x["total"],x["comparison"]=_quote(x,job)
    return sorted(rows,key=lambda x:(ranks[x["comparison"]],Decimal(x["total"]) if x["total"] is not None and x["currency"]==job["currency"] else Decimal("Infinity"),x["id"]))
