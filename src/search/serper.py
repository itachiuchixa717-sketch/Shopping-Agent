import os, requests
from urllib.parse import urlparse
from ..config import env

ENDPOINT="https://google.serper.dev/search"

def search(query, country_code=None, num=10):
    key=env("SERPER_API_KEY")
    if not key:
        raise RuntimeError("SERPER_API_KEY is not set in .env")
    payload={"q":query,"num":min(max(int(num),1),20)}
    if country_code:
        payload["gl"]=country_code.lower()
    r=requests.post(
        ENDPOINT,
        headers={"X-API-KEY":key,"Content-Type":"application/json"},
        json=payload,
        timeout=25
    )
    r.raise_for_status()
    data=r.json()
    out=[]
    for item in data.get("organic",[]):
        link=item.get("link")
        if not link: continue
        out.append({
            "title":item.get("title",""),
            "url":link,
            "snippet":item.get("snippet",""),
            "domain":urlparse(link).netloc
        })
    return out
