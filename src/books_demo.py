"""Separate, live read-only public storefront demo; no startup network request."""
import os
from pathlib import Path
import tempfile
import webbrowser
from . import offers,db

TRACK_ID="1616276198"
DEFAULT_STOREFRONTS="us,gb,de"
BOOK_TITLE="Python Crash Course, 3rd Edition"

def seed():
    offers.init_db()
    return db.add_job("Apple Books — "+BOOK_TITLE, "Apple Books ID "+TRACK_ID,
                      DEFAULT_STOREFRONTS,35,"USD",payment="manual")

def run(port=8766,open_browser=True,server=True):
    folder=Path(tempfile.mkdtemp(prefix="ShoppingAgent-live-books-"))
    os.environ["SHOPPING_AGENT_DB"]=str(folder/"live-books.db")
    # Keep Serper and all generic fixture paths disabled.
    os.environ["SHOPPING_AGENT_DEMO"]="1"
    os.environ.pop("SHOPPING_AGENT_SUPPLIER_DEMO",None)
    os.environ["SHOPPING_AGENT_BOOKS_DEMO"]="1"
    seed()
    print("LIVE BOOKS DEMO ONLY. No startup request. Database:",folder/"live-books.db",flush=True)
    if server:
        from .dashboard import serve
        def ready(s):
            if open_browser:webbrowser.open(f"http://127.0.0.1:{s.server_port}/")
        serve(port,ready=ready)
