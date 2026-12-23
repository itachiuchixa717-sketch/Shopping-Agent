"""Synthetic fixtures only, isolated from the real shopping database."""
from datetime import datetime
import os
from pathlib import Path
import tempfile
import webbrowser
from . import offers, db

def search_fixture(jid):
    job=db.get_job(jid)
    if not job:raise ValueError("Job not found")
    q=job["query"].casefold()
    if "27" not in q or not any(word in q for word in ("монитор","monitor")):return 0
    ids=[]
    for title,url,price,code,ship,country,notes in [
        ("DEMO: Store A", "https://shop-a.example/monitor", "250","USD","15","Узбекистан","Вымышленная цена, доставка указана"),
        ("DEMO: Store B", "https://shop-b.example/monitor", "229","USD",None,"Россия","Доставка неизвестна, не считать выгоднее A"),
        ("DEMO: Store C", "https://shop-c.example/monitor", "280","USD","35","Узбекистан","Итог превышает бюджет"),
        ("DEMO: Store KZ","https://shop-kz.example/monitor","120000","KZT","10000","Казахстан","Валюта отличается, курс не задан"),
        ("DEMO: No Price","https://shop-d.example/monitor",None,None,None,"Россия","Цена по запросу, не сравнивать")]:
        ids.append(offers.add_offer(jid,title,url,price,code,ship,country,"новый","demo",notes))
    return len(set(ids))

def seed():
    offers.init_db()
    jid=db.add_job("ДЕМО: монитор 27 дюймов","Монитор 27 дюймов, IPS, 1440p",
                   "Узбекистан,Россия,Казахстан",300,"USD",payment="manual")
    search_fixture(jid)
    return jid
def run(port=8765, open_browser=True, server=True):
    # Every demo is isolated even if SHOPPING_AGENT_DB points at a real DB.
    folder=Path(tempfile.mkdtemp(prefix="ShoppingAgent-demo-"))
    os.environ["SHOPPING_AGENT_DB"]=str(folder/"demo.db")
    os.environ["SHOPPING_AGENT_DEMO"]="1"
    os.environ.pop("SHOPPING_AGENT_SUPPLIER_DEMO",None)
    os.environ.pop("SHOPPING_AGENT_BOOKS_DEMO",None)
    jid=seed()
    print("DEMO DATA ONLY. Database:",folder/"demo.db",flush=True)
    for row in offers.list_offers(jid):
        print(row["title"],row["comparison"],row["total"],flush=True)
    if server:
        from .dashboard import serve
        def ready(s):
            if open_browser:webbrowser.open(f"http://127.0.0.1:{s.server_port}/")
        serve(port,ready=ready)
