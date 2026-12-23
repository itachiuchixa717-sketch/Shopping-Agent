import re
from . import db

WALLET_PATTERNS=[
    ("TRC20", re.compile(r"\bT[1-9A-HJ-NP-Za-km-z]{33}\b")),
    ("EVM", re.compile(r"\b0x[a-fA-F0-9]{40}\b")),
]

NEGATIVE=("нет в наличии","не принима","только налич","sold out","not available","no stock")
POSITIVE=("есть","в наличии","available","yes","да","можно","готов")
USDT=("usdt","trc20","erc20","bep20","крипт","crypto")

def find_wallet(text):
    for network,pat in WALLET_PATTERNS:
        m=pat.search(text or "")
        if m:
            return network,m.group(0)
    return None,None

def handle_inbound(lead,text):
    low=(text or "").lower()
    net,wallet=find_wallet(text)
    if wallet:
        db.set_lead_stage(lead["id"],"wallet_received",status="ready_for_review",
                          wallet_address=wallet,wallet_network=net)
        return None

    if any(x in low for x in NEGATIVE):
        db.set_lead_stage(lead["id"],"closed",status="rejected")
        return None

    stage=lead["dialogue_stage"]
    if stage in ("new","asked_availability"):
        if any(x in low for x in USDT):
            db.set_lead_stage(lead["id"],"asked_wallet")
            return ("Отлично. Тогда пришлите, пожалуйста, адрес кошелька USDT "
                    "и обязательно укажите сеть (например TRC20/ERC20/BEP20). "
                    "Оплату подтвержу после проверки товара и условий.")
        if any(x in low for x in POSITIVE):
            db.set_lead_stage(lead["id"],"asked_crypto")
            return ("Спасибо. Подскажите, пожалуйста, можно ли оплатить USDT? "
                    "И напишите условия доставки и гарантию.")
    if stage=="asked_crypto" and any(x in low for x in USDT+POSITIVE):
        db.set_lead_stage(lead["id"],"asked_wallet")
        return ("Хорошо. Пришлите, пожалуйста, адрес кошелька USDT и сеть. "
                "После этого я проверю товар и окончательно подтвержу покупку.")
    return None
