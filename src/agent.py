import asyncio, time
from urllib.parse import urlparse
from . import db
from .config import load_accounts
from .search.serper import search
from .templates import first_message

COUNTRY_CODES={
    "узбекистан":"uz","uzbekistan":"uz",
    "россия":"ru","russia":"ru",
    "китай":"cn","china":"cn",
    "казахстан":"kz","kazakhstan":"kz",
    "турция":"tr","turkey":"tr",
    "германия":"de","germany":"de",
    "оаэ":"ae","uae":"ae",
    "сша":"us","usa":"us",
}

def search_job(job_id, per_country=8):
    from .search.extract import extract_public_contacts
    job=db.get_job(job_id)
    if not job: raise ValueError("Job not found")
    countries=[x.strip() for x in (job["countries"] or "").split(",") if x.strip()] or [""]
    added=0
    for country in countries:
        cc=COUNTRY_CODES.get(country.lower())
        q=job["query"]
        if country: q += f" {country}"
        q += " купить цена продавец"
        results=search(q,cc,per_country)
        for r in results:
            contacts=extract_public_contacts(r["url"],r["snippet"])
            lid=db.add_lead(
                job_id=job_id,title=r["title"],url=r["url"],source_domain=r["domain"],
                country=country or None,snippet=r["snippet"],**contacts
            )
            if lid:
                added+=1
                print(f"[lead #{lid}] {r['title'][:70]} | TG={contacts['telegram_username']} | email={contacts['email']}")
    return added

def choose_channel(lead):
    cfg=load_accounts()
    route=cfg.get("routing",{})
    for ch in route.get("channel_priority",["telegram","gmail"]):
        if ch=="telegram" and lead["telegram_username"] and route.get("default_telegram_account"):
            return "telegram",route["default_telegram_account"]
        if ch=="gmail" and lead["email"] and route.get("default_gmail_account"):
            return "gmail",route["default_gmail_account"]
    return None,None

def plan_outreach(job_id, auto_approve=False):
    job=db.get_job(job_id)
    leads=db.list_leads(job_id=job_id,status="new")
    n=0
    for lead in leads:
        ch,key=choose_channel(lead)
        if not ch: continue
        body=first_message(job,lead)
        mid=db.queue_outbound(lead["id"],ch,key,body,approved=auto_approve)
        db.set_lead_stage(lead["id"],"asked_availability",status="contact_planned")
        print(f"[message #{mid}] {ch} -> {lead['title'][:60]}")
        n+=1
    return n

async def send_approved(message_id):
    # Claim exactly one explicitly approved item; ambiguous failures stay
    # unsent/unknown and never restart automatic sends.
    r=db.claim_approved(message_id)
    if r is None: raise RuntimeError('No matching approved message')
    for r in [r]:
        try:
            if r["channel"]=="telegram":
                from .channels import telegram_channel
                ext=await telegram_channel.send(r["account_key"],r["telegram_username"],r["body"])
            elif r["channel"]=="gmail":
                from .channels import gmail_channel
                ext=gmail_channel.send(r["account_key"],r["email"],f"Вопрос по товару: {r['title']}",r["body"])
            else:
                raise RuntimeError("Unsupported channel")
            db.mark_outbound(r["id"],"sent",external_id=ext)
            db.set_lead_stage(r["lead_id"],"asked_availability",status="contacted")
            print("sent",r["id"])
            await asyncio.sleep(2)
        except Exception as exc:
            db.mark_outbound(r["id"],"unknown",error="Delivery not confirmed; review manually")
            print("failed",r["id"],exc)
