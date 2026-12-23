"""Explicit-key search provider. No request until called by the user."""
from urllib.parse import urlparse
from urllib.request import Request,urlopen
from urllib.error import URLError
import json
from ..config import env

ENDPOINT="https://google.serper.dev/search"
def search(query,country_code=None,num=10):
    key=env("SERPER_API_KEY")
    if not key:raise RuntimeError("SERPER_API_KEY is not set in .env")
    payload={"q":str(query),"num":min(max(int(num),1),20)}
    if country_code:payload["gl"]=country_code.lower()
    req=Request(ENDPOINT,data=json.dumps(payload).encode("utf-8"),headers={"X-API-KEY":key,"Content-Type":"application/json"},method="POST")
    try:
        with urlopen(req,timeout=15) as response:data=json.loads(response.read(2_000_000))
    except (URLError,ValueError,OSError) as exc:raise RuntimeError("Serper search failed; check key, quota, or connection") from None
    out=[]
    for item in data.get("organic",[]):
        link=item.get("link")
        if not link:continue
        out.append({"title":item.get("title",""),"url":link,"snippet":item.get("snippet",""),"domain":urlparse(link).netloc})
    return out
