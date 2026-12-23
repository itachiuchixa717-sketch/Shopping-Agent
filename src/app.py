import argparse, asyncio, json, os, sys
from . import db, offers

def pjobs():
    for x in db.list_jobs():
        budget=x["max_price"] if x["max_price"] is not None else "-"
        print(f"#{x['id']} {x['name']} | {x['query']} | {x['countries'] or '-'} | max={budget} {x['currency']}")

def pleads(job=None):
    for x in db.list_leads(job_id=job):
        print(f"#{x['id']} [{x['status']}/{x['dialogue_stage']}] {x['title'][:70]}")
        print(f"  {x['url']}")

def pout(status=None):
    for x in db.list_outbound(status):
        print(f"#{x['id']} [{x['status']}] {x['channel']}/{x['account_key']} -> {x['title'][:55]}")
        print(" ",x["body"][:180].replace("\n"," "))

def pinbox():
    for x in db.list_inbound():
        print(f"#{x['id']} [{x['channel']}] {x['sender_ref']}: {x['body'][:160].replace(chr(10),' ')}")

def build():
    p=argparse.ArgumentParser("Shopping Agent v2 — recovery")
    s=p.add_subparsers(dest="cmd",required=True)
    s.add_parser("init-db")
    s.add_parser("setup")
    x=s.add_parser("connect-telegram"); x.add_argument("--account",required=True)
    x=s.add_parser("connect-gmail"); x.add_argument("--account",required=True)
    x=s.add_parser("add-job")
    x.add_argument("--name",required=True); x.add_argument("--query",required=True);x.add_argument("--countries",default="")
    x.add_argument("--max-price"); x.add_argument("--currency",default="USD");x.add_argument("--condition",default="new"); x.add_argument("--payment",default="manual")
    s.add_parser("jobs")
    x=s.add_parser("offer-add"); x.add_argument("--job",type=int,required=True)
    x.add_argument("--title",required=True);x.add_argument("--url",required=True);x.add_argument("--price");x.add_argument("--currency");x.add_argument("--shipping")
    x.add_argument("--country",default="");x.add_argument("--condition",default="");x.add_argument("--notes",default="")
    x=s.add_parser("import-offers"); x.add_argument("--job",type=int,required=True);x.add_argument("--file",required=True)
    x=s.add_parser("compare-offers");x.add_argument("--job",type=int,required=True);x.add_argument("--json",action="store_true")
    x=s.add_parser("review-offer");x.add_argument("--id",type=int,required=True);x.add_argument("--status",choices=["pending","shortlisted","rejected"],required=True)
    x=s.add_parser("apple-books");x.add_argument("--job",type=int,required=True);x.add_argument("--track-id",required=True);x.add_argument("--countries",required=True)
    x=s.add_parser("search-offers");x.add_argument("--id",type=int,required=True);x.add_argument("--per-country",type=int,default=8)
    x=s.add_parser("search-job",help="Compatibility alias; reads price observations, not contact scraping");x.add_argument("--id",type=int,required=True);x.add_argument("--per-country",type=int,default=8)
    x=s.add_parser("leads");x.add_argument("--job",type=int)
    x=s.add_parser("plan-outreach");x.add_argument("--job",type=int,required=True)
    x=s.add_parser("outbox");x.add_argument("--status")
    x=s.add_parser("approve");x.add_argument("--id",type=int,required=True)
    x=s.add_parser("send-approved",help="Send one previously approved message only");x.add_argument("--id",type=int,required=True)
    x=s.add_parser("listen-telegram");x.add_argument("--account",required=True)
    s.add_parser("inbox")
    x=s.add_parser("dashboard");x.add_argument("--port",type=int,default=8765)
    x=s.add_parser("demo");x.add_argument("--port",type=int,default=8765);x.add_argument("--no-browser",action="store_true");x.add_argument("--no-server",action="store_true")
    x=s.add_parser("books-demo");x.add_argument("--port",type=int,default=8766);x.add_argument("--no-browser",action="store_true");x.add_argument("--no-server",action="store_true")
    x=s.add_parser("supplier-demo");x.add_argument("--port",type=int,default=8767);x.add_argument("--no-browser",action="store_true");x.add_argument("--no-server",action="store_true")
    return p

def main():
    a=build().parse_args()
    if a.cmd=="demo":
        from .demo import run
        run(a.port,open_browser=not a.no_browser,server=not a.no_server);return
    if a.cmd=="books-demo":
        from .books_demo import run
        run(a.port,open_browser=not a.no_browser,server=not a.no_server);return
    if a.cmd=="supplier-demo":
        from .supplier_demo import run
        run(a.port,open_browser=not a.no_browser,server=not a.no_server);return
    offers.init_db()
    if a.cmd=="init-db": print("DB ready")
    elif a.cmd=="setup":
        from .setup_wizard import run
        run()
    elif a.cmd=="connect-telegram":
        from .channels import telegram_channel
        asyncio.run(telegram_channel.connect_account(a.account))
    elif a.cmd=="connect-gmail":
        from .channels import gmail_channel
        gmail_channel.connect_account(a.account)
    elif a.cmd=="add-job":
        name,query=a.name.strip(),a.query.strip()
        if not name or not query:raise ValueError("Name and query required")
        budget=offers.amount(a.max_price)
        print("Job created:",db.add_job(name,query,a.countries,float(budget) if budget is not None else None,offers.currency_code(a.currency),a.condition,a.payment))
    elif a.cmd=="jobs": pjobs()
    elif a.cmd=="offer-add": print("Offer:",offers.add_offer(a.job,a.title,a.url,a.price,a.currency,a.shipping,a.country,a.condition,notes=a.notes))
    elif a.cmd=="import-offers": print("Imported IDs:",offers.import_offers(a.job,a.file))
    elif a.cmd=="compare-offers":
        rows=offers.list_offers(a.job)
        if a.json: print(json.dumps(rows,ensure_ascii=False,indent=2))
        else:
            for x in rows: print(f"#{x['id']} [{x['review_status']}/{x['comparison']}] {x['title']} price={x['price']} {x['currency']} shipping={x['shipping']} total={x['total']}")
    elif a.cmd=="review-offer": offers.set_review(a.id,a.status); print("Review saved")
    elif a.cmd=="apple-books":
        from .search.apple_books import lookup
        print("Observed e-book offer IDs:",lookup(a.track_id,a.countries.split(","),a.job))
    elif a.cmd in ("search-offers","search-job"): print("Unique offer URLs:",offers.search_job_offers(a.id,a.per_country))
    elif a.cmd=="leads": pleads(a.job)
    elif a.cmd=="plan-outreach":
        from .agent import plan_outreach
        print("Queued:",plan_outreach(a.job,False))
    elif a.cmd=="outbox": pout(a.status)
    elif a.cmd=="approve": print("Approved:",db.approve_outbound(a.id,False))
    elif a.cmd=="send-approved":
        from .agent import send_approved
        asyncio.run(send_approved(a.id))
    elif a.cmd=="listen-telegram":
        from .channels import telegram_channel
        asyncio.run(telegram_channel.listen(a.account,False))
    elif a.cmd=="inbox": pinbox()
    elif a.cmd=="dashboard":
        from .dashboard import serve
        serve(a.port)

if __name__=="__main__":
    try:main()
    except (ValueError,RuntimeError,ImportError,OSError) as exc:
        print("Error:",str(exc),file=sys.stderr);sys.exit(1)
