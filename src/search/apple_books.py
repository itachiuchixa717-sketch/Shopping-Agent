"""Official public Apple lookup API: digital e-books only, not physical retail."""
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import URLError
import json
from .. import offers,db
STOREFRONTS={"us","gb","de","fr","ca","au","jp","it","es","nl","se","at","ch","ie","be","pt","fi","dk","no","nz"}
BASE="https://itunes.apple.com/lookup"
def parse_book(data,track_id,country):
    for item in data.get("results",[]):
        if str(item.get("trackId"))!=str(track_id) or item.get("kind")!="ebook":continue
        if not isinstance(item.get("price"),(int,float)) or not item.get("currency") or not item.get("trackViewUrl"):continue
        url=item["trackViewUrl"]
        if not url.startswith("https://books.apple.com/"):continue
        return dict(title=item.get("trackName") or "Apple Books",url=url,price=item["price"],
                    currency=item["currency"],shipping=0,country=country,condition_text="Digital e-book",
                    source="apple_books",notes=f"Apple Books storefront {country.upper()}, ID {track_id}; not a physical item")
    return None

def lookup(track_id,countries,job_id):
    track_id=str(track_id).strip()
    if not track_id.isascii() or not track_id.isdigit() or len(track_id)>15:raise ValueError("Apple Books numeric ID required")
    if not db.get_job(job_id):raise ValueError("Job not found")
    countries=list(dict.fromkeys(x.strip().lower() for x in countries if x.strip()))
    if not countries or len(countries)>3 or any(x not in STOREFRONTS for x in countries):
        raise ValueError("Use up to three Apple storefront country codes: us,gb,de, etc.")
    ids=[]
    for country in countries:
        url=BASE+"?"+urlencode({"id":track_id,"country":country})
        try:
            with urlopen(Request(url,headers={"User-Agent":"ShoppingAgent/2.1"}),timeout=10) as res:
                row=parse_book(json.loads(res.read(1_000_000)),track_id,country)
        except (URLError,ValueError,OSError):raise RuntimeError("Apple Books lookup unavailable") from None
        if row:ids.append(offers.add_offer(job_id,**row))
    return ids
