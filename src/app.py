import argparse, asyncio
from . import db
from .setup_wizard import run as setup_run
from .agent import search_job, plan_outreach, send_approved
from .channels import telegram_channel, gmail_channel

def pjobs():
    for x in db.list_jobs():
        print(f"#{x['id']} {x['name']} | {x['query']} | {x['countries'] or '-'} | max={x['max_price'] or '-'} {x['currency']} | auto={bool(x['auto_outreach'])}")

def pleads(job=None):
    rows=db.list_leads(job_id=job)
    for x in rows:
        print(f"#{x['id']} [{x['status']}/{x['dialogue_stage']}] {x['title'][:70]}")
        print(f"  {x['url']}")
        print(f"  TG=@{x['telegram_username'] or '-'} email={x['email'] or '-'} WA={x['whatsapp'] or '-'}")
        if x["wallet_address"]:
            print(f"  WALLET {x['wallet_network']}: {x['wallet_address']}")

def pout(status=None):
    for x in db.list_outbound(status):
        print(f"#{x['id']} [{x['status']}] {x['channel']}/{x['account_key']} -> {x['title'][:55]}")
        print(" ",x["body"][:180].replace("\n"," "))

def pinbox():
    for x in db.list_inbound():
        print(f"#{x['id']} [{x['channel']}] {x['sender_ref']}: {x['body'][:160].replace(chr(10),' ')}")

def build():
    p=argparse.ArgumentParser("Shopping Agent v2")
    s=p.add_subparsers(dest="cmd",required=True)
    s.add_parser("init-db")
    s.add_parser("setup")
    x=s.add_parser("connect-telegram"); x.add_argument("--account",required=True)
    x=s.add_parser("connect-gmail"); x.add_argument("--account",required=True)
    x=s.add_parser("add-job")
    x.add_argument("--name",required=True); x.add_argument("--query",required=True)
    x.add_argument("--countries",default="")
    x.add_argument("--max-price",type=float); x.add_argument("--currency",default="USD")
    x.add_argument("--condition",default="new"); x.add_argument("--payment",default="USDT")
    x.add_argument("--auto-outreach",action="store_true")
    s.add_parser("jobs")
    x=s.add_parser("search-job"); x.add_argument("--id",type=int,required=True); x.add_argument("--per-country",type=int,default=8)
    x=s.add_parser("leads"); x.add_argument("--job",type=int)
    x=s.add_parser("plan-outreach"); x.add_argument("--job",type=int,required=True); x.add_argument("--approve",action="store_true")
    x=s.add_parser("outbox"); x.add_argument("--status")
    x=s.add_parser("approve"); g=x.add_mutually_exclusive_group(required=True); g.add_argument("--id",type=int); g.add_argument("--all",action="store_true")
    s.add_parser("send-approved")
    x=s.add_parser("listen-telegram"); x.add_argument("--account",required=True); x.add_argument("--auto-process",action="store_true")
    s.add_parser("inbox")
    return p

def main():
    a=build().parse_args(); db.init_db()
    if a.cmd=="init-db": print("DB ready")
    elif a.cmd=="setup": setup_run()
    elif a.cmd=="connect-telegram": asyncio.run(telegram_channel.connect_account(a.account))
    elif a.cmd=="connect-gmail": gmail_channel.connect_account(a.account)
    elif a.cmd=="add-job":
        jid=db.add_job(a.name,a.query,a.countries,a.max_price,a.currency,a.condition,a.payment,a.auto_outreach)
        print("Job created:",jid)
    elif a.cmd=="jobs": pjobs()
    elif a.cmd=="search-job": print("Added leads:",search_job(a.id,a.per_country))
    elif a.cmd=="leads": pleads(a.job)
    elif a.cmd=="plan-outreach": print("Queued:",plan_outreach(a.job,a.approve))
    elif a.cmd=="outbox": pout(a.status)
    elif a.cmd=="approve": print("Approved:",db.approve_outbound(a.id,a.all))
    elif a.cmd=="send-approved": asyncio.run(send_approved())
    elif a.cmd=="listen-telegram": asyncio.run(telegram_channel.listen(a.account,a.auto_process))
    elif a.cmd=="inbox": pinbox()

if __name__=="__main__":
    main()
