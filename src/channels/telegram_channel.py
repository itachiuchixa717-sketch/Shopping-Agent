from telethon import TelegramClient, events
from telethon.errors import RPCError
from ..config import BASE_DIR, load_accounts
from .. import db

def account_cfg(key):
    for x in load_accounts().get("telegram",[]):
        if x.get("key")==key:
            if not x.get("enabled",True):
                raise RuntimeError("Telegram account disabled")
            return x
    raise KeyError(f"Telegram account '{key}' not found")

def make_client(key):
    x=account_cfg(key)
    proxy=None
    p=x.get("proxy")
    if p:
        proxy=(
            p.get("type","socks5"),
            p["host"],
            int(p["port"]),
            True,
            p.get("username"),
            p.get("password"),
        )
    session=BASE_DIR/x.get("session_path",f"sessions/{key}")
    session.parent.mkdir(parents=True,exist_ok=True)
    return TelegramClient(str(session), int(x["api_id"]), x["api_hash"], proxy=proxy), x

async def connect_account(key):
    client,cfg=make_client(key)
    await client.start(phone=cfg.get("phone"))
    me=await client.get_me()
    print(f"Telegram connected: {getattr(me,'username',None) or me.id}")
    await client.disconnect()

async def send(key, username, text):
    client,cfg=make_client(key)
    await client.start(phone=cfg.get("phone"))
    try:
        m=await client.send_message(username.lstrip("@"), text)
        return str(m.id)
    finally:
        await client.disconnect()

async def listen(key, auto_process=False):
    client,cfg=make_client(key)
    await client.start(phone=cfg.get("phone"))

    @client.on(events.NewMessage(incoming=True))
    async def handler(event):
        sender=await event.get_sender()
        username=getattr(sender,"username",None)
        ref=username or str(getattr(sender,"id","unknown"))
        lead=db.find_lead_by_telegram(username) if username else None
        iid=db.save_inbound(
            lead["id"] if lead else None,
            "telegram",key,ref,event.raw_text or "",str(event.id)
        )
        print(f"[in] {ref}: {(event.raw_text or '')[:120]}")
        if auto_process and lead:
            from ..dialogue import handle_inbound
            reply=handle_inbound(lead, event.raw_text or "")
            if reply:
                await client.send_message(username, reply)
                db.queue_outbound(lead["id"],"telegram",key,reply,approved=True,is_followup=True)
                # mark latest queued record sent would require id; omitted from live listener log.
        db.mark_inbound_processed(iid)

    print(f"Listening Telegram account {key}. Ctrl+C to stop.")
    await client.run_until_disconnected()
