from getpass import getpass
from pathlib import Path
from .config import BASE_DIR, load_accounts, save_accounts

def _yn(prompt, default=True):
    suffix = " [Y/n]: " if default else " [y/N]: "
    v=input(prompt+suffix).strip().lower()
    if not v: return default
    return v in ("y","yes","д","да")

def telegram_setup():
    cfg=load_accounts()
    print("\n=== Telegram account ===")
    key=input("Internal account name (e.g. tg_main): ").strip() or "tg_main"
    label=input("Label (e.g. Main Telegram): ").strip() or key
    api_id=input("API ID from my.telegram.org: ").strip()
    api_hash=getpass("API HASH (hidden): ").strip()
    phone=input("Phone with country code, e.g. +998...: ").strip()

    proxy=None
    if _yn("Use a fixed SOCKS5 proxy for this account?", False):
        host=input("Proxy host: ").strip()
        port=int(input("Proxy port: ").strip())
        user=input("Proxy username (blank if none): ").strip() or None
        pwd=getpass("Proxy password (blank if none): ").strip() or None
        proxy={"type":"socks5","host":host,"port":port,"username":user,"password":pwd}

    item={
        "key":key,"label":label,"api_id":api_id,"api_hash":api_hash,"phone":phone,
        "session_path":f"sessions/{key}","enabled":True,"proxy":proxy
    }
    cfg["telegram"]=[x for x in cfg.get("telegram",[]) if x.get("key")!=key]+[item]
    cfg["routing"]["default_telegram_account"]=cfg["routing"].get("default_telegram_account") or key
    save_accounts(cfg)
    print("Saved. Next run: python -m src.app connect-telegram --account", key)

def gmail_setup():
    cfg=load_accounts()
    print("\n=== Gmail account ===")
    print("Put Google OAuth Desktop credentials at: credentials.json")
    key=input("Internal account name (e.g. gmail_main): ").strip() or "gmail_main"
    label=input("Label: ").strip() or key
    token_path=f"tokens/{key}.json"
    item={"key":key,"label":label,"token_path":token_path,"enabled":True}
    cfg["gmail"]=[x for x in cfg.get("gmail",[]) if x.get("key")!=key]+[item]
    cfg["routing"]["default_gmail_account"]=cfg["routing"].get("default_gmail_account") or key
    save_accounts(cfg)
    print("Saved. Next run: python -m src.app connect-gmail --account", key)

def run():
    print("Shopping Agent setup")
    if _yn("Add Telegram now?", True):
        telegram_setup()
    if _yn("Add Gmail now?", False):
        gmail_setup()
    print("\nSetup file saved.")
