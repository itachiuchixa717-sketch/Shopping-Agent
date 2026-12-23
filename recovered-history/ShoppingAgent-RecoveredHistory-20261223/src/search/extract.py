import re, requests, urllib.robotparser
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urljoin

EMAIL_RE=re.compile(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}')
TG_RE=re.compile(r'(?:https?://(?:t\.me|telegram\.me)/|(?<![\w.+-])@)([A-Za-z][A-Za-z0-9_]{4,31})(?![A-Za-z0-9_])')
WA_RE=re.compile(r'(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\+?\d{7,16})')

HEADERS={"User-Agent":"Mozilla/5.0 ShoppingAgent/0.2 (+contact-discovery)"}

def robots_allowed(url):
    try:
        p=urlparse(url)
        robots=f"{p.scheme}://{p.netloc}/robots.txt"
        rp=urllib.robotparser.RobotFileParser()
        response=requests.get(robots,headers=HEADERS,timeout=10,allow_redirects=False)
        if response.status_code==404: return True
        if response.status_code!=200: return False
        rp.parse(response.text.splitlines())
        return rp.can_fetch(HEADERS["User-Agent"],url)
    except Exception:
        return False

def extract_public_contacts(url, snippet=""):
    text=snippet or ""
    html=""
    if robots_allowed(url):
        try:
            r=requests.get(url,headers=HEADERS,timeout=12)
            if r.ok and "text/html" in r.headers.get("content-type",""):
                html=r.text[:1_000_000]
                soup=BeautifulSoup(html,"html.parser")
                text += "\n" + soup.get_text(" ",strip=True)[:300_000]
                for a in soup.find_all("a",href=True):
                    text += "\n" + a["href"]
        except Exception:
            pass
    emails=list(dict.fromkeys(EMAIL_RE.findall(text)))
    tgs=list(dict.fromkeys(x for x in TG_RE.findall(text) if x.lower() not in ('share','proxy','socks','joinchat','addstickers')))
    was=list(dict.fromkeys(WA_RE.findall(text)))
    return {
        "email": emails[0] if emails else None,
        "telegram_username": tgs[0] if tgs else None,
        "whatsapp": was[0] if was else None
    }
