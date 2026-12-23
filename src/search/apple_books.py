"""Official public Apple lookup API: digital e-books only, not physical retail."""
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,urlopen
from urllib.error import URLError
from decimal import Decimal
import json
from .. import offers,db

STOREFRONTS={"us","gb","de","fr","ca","au","jp","it","es","nl","se","at","ch","ie","be","pt","fi","dk","no","nz"}
BASE="https://itunes.apple.com/lookup"

def parse_book(data,track_id,country):
    if not isinstance(data,dict) or not isinstance(data.get("results"),list):
        raise ValueError("Malformed Apple Books response")
    for item in data["results"]:
        if not isinstance(item,dict) or str(item.get("trackId"))!=str(track_id) or item.get("kind")!="ebook":continue
        if isinstance(item.get("price"),bool) or not isinstance(item.get("price"),(int,float,Decimal)):
            continue
        if not item.get("currency") or not item.get("trackViewUrl"):continue
        p=urlsplit(str(item["trackViewUrl"]))
        parts=p.path.strip("/").split("/")
        if p.scheme!="https" or p.netloc!="books.apple.com" or len(parts)<3:
            continue
        if parts[0]!=country or parts[1]!="book" or parts[-1]!=f"id{track_id}":
            continue
        try:
            price=offers.amount(item["price"],required=True)
            currency=offers.currency_code(item["currency"])
        except ValueError:
            continue
        # Canonical stable ID per storefront, using the validated official product page path.
        url=f"https://books.apple.com/{country}/book/id{track_id}"
        return dict(title=item.get("trackName") or "Apple Books",url=url,price=price,
                    currency=currency,shipping=0,country=country,condition_text="Digital e-book",
                    source="apple_books",notes=f"Apple Books storefront {country.upper()}, ID {track_id}; not a physical item")
    return None

def lookup_report(track_id,countries,job_id):
    """Bounded public reads; return confirmed prices, empty and failed storefronts separately."""
    track_id=str(track_id).strip()
    if not track_id.isascii() or not track_id.isdigit() or len(track_id)>15:raise ValueError("Apple Books numeric ID required")
    if not db.get_job(job_id):raise ValueError("Job not found")
    countries=list(dict.fromkeys(x.strip().lower() for x in countries if x.strip()))
    if not countries or len(countries)>3 or any(x not in STOREFRONTS for x in countries):
        raise ValueError("Use up to three Apple storefront country codes: us,gb,de, etc.")
    report={"offers":[],"storefronts":{}}
    for country in countries:
        url=BASE+"?"+urlencode({"id":track_id,"country":country})
        try:
            with urlopen(Request(url,headers={"User-Agent":"ShoppingAgent/2.1"}),timeout=10) as res:
                row=parse_book(json.loads(res.read(1_000_000),parse_float=Decimal),track_id,country)
        except (URLError,ValueError,OSError):
            report["storefronts"][country]="unavailable"
            continue
        if row:
            report["offers"].append(offers.add_offer(job_id,**row))
            report["storefronts"][country]="observed"
        else:
            report["storefronts"][country]="no_price"
    return report

def lookup(track_id,countries,job_id):
    report=lookup_report(track_id,countries,job_id)
    if all(state=="unavailable" for state in report["storefronts"].values()):
        raise RuntimeError("Apple Books lookup unavailable")
    return report["offers"]
