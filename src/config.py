import json, os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
except ImportError:
    # Offline core works on a clean Python installation. Optional dotenv is
    # needed only for advanced .env syntax, not the normal KEY=value setup.
    path=BASE_DIR / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line=line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            key,value=line.split("=",1)
            key=key.strip()
            if key and key.isidentifier():os.environ.setdefault(key,value.strip().strip("\"'"))
else:
    load_dotenv(BASE_DIR / ".env")

ACCOUNTS_PATH = BASE_DIR / "accounts.json"

def load_accounts():
    if not ACCOUNTS_PATH.exists():
        example = BASE_DIR / "accounts.example.json"
        ACCOUNTS_PATH.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    return json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))

def save_accounts(data):
    ACCOUNTS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2),encoding="utf-8")

def env(name, default=None):
    return os.getenv(name, default)

def db_path():
    value=os.getenv("SHOPPING_AGENT_DB")
    return Path(value) if value else BASE_DIR / "data" / "shopping_agent.db"
