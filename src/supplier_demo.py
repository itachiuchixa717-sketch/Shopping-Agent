"""Isolated supplier sourcing demo, auto-seeds only synthetic pencil candidates."""
import os,tempfile,webbrowser
from pathlib import Path
from . import supplier_workflow as wf

def seed():
    wf.init_db()
    jid=wf.create_direction("ДЕМО: оптовые карандаши","карандаши",1000,"CN,UZ,KZ","Ташкент","200","USD","new","invoice","fixture")
    wf.discover(jid)
    return jid

def run(port=8767,open_browser=True,server=True):
    folder=Path(tempfile.mkdtemp(prefix="ShoppingAgent-supplier-demo-"))
    os.environ["SHOPPING_AGENT_DB"]=str(folder/"supplier-demo.db")
    os.environ["SHOPPING_AGENT_DEMO"]="1"
    os.environ["SHOPPING_AGENT_SUPPLIER_DEMO"]="1"
    os.environ.pop("SHOPPING_AGENT_BOOKS_DEMO",None)
    jid=seed()
    print("SUPPLIER DEMO ONLY. No startup external requests. Database:",folder/"supplier-demo.db",flush=True)
    print("Fictional candidates:",len(wf.results(jid)),flush=True)
    if server:
        from .dashboard import serve
        def ready(s):
            if open_browser:webbrowser.open(f"http://127.0.0.1:{s.server_port}/")
        serve(port,ready=ready)
