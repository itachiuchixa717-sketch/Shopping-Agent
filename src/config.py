import json, os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

ACCOUNTS_PATH = BASE_DIR / "accounts.json"

def load_accounts():
    if not ACCOUNTS_PATH.exists():
        example = BASE_DIR / "accounts.example.json"
        ACCOUNTS_PATH.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    return json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))

def save_accounts(data):
    ACCOUNTS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

def env(name, default=None):
    return os.getenv(name, default)

def db_path():
    return BASE_DIR / "data" / "shopping_agent.db"
