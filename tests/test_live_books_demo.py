import json, os, re, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen, Request
from urllib.parse import urlencode,urlsplit,parse_qs
from urllib.error import HTTPError,URLError
from src import db,offers
from src.books_demo import seed,TRACK_ID
from src.dashboard import serve
from src.search.apple_books import parse_book,lookup_report

def payload(country, price, currency, *, slug="example"):
    return {"results":[{"trackId":int(TRACK_ID),"kind":"ebook","trackName":"Python Crash Course, 3rd Edition",
                        "trackViewUrl":f"https://books.apple.com/{country}/book/{slug}/id{TRACK_ID}?uo=4",
                        "price":price,"currency":currency}]}

class Response:
    def __init__(self,data):self.data=data
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,*args):return json.dumps(self.data).encode("utf-8")

class LiveBooksTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{"SHOPPING_AGENT_DB":str(Path(tmp.name)/"live.db"),
                                  "SHOPPING_AGENT_DEMO":"1","SHOPPING_AGENT_BOOKS_DEMO":"1"})
        env.start()
        self.addCleanup(env.stop)
        self.job=seed()

    def test_explicit_live_dashboard_lookup(self):
        ready=threading.Event()
        box=[]
        def start(server):box.append(server);ready.set()
        thread=threading.Thread(target=serve,args=(0,),kwargs={"ready":start},daemon=True)
        thread.start();self.assertTrue(ready.wait(8))
        self.addCleanup(lambda:(box[0].shutdown(),thread.join(timeout=3)))
        url=f"http://127.0.0.1:{box[0].server_port}/"
        def fake_api(req,timeout):
            parts=urlsplit(req.full_url)
            self.assertEqual(parts.netloc,"itunes.apple.com")
            self.assertEqual(parts.path,"/lookup")
            args=parse_qs(parts.query)
            self.assertEqual(args["id"],[TRACK_ID])
            country=args["country"][0]
            if country=="de":raise URLError("unavailable test fixture")
            prices={"us":(29.99,"USD"),"gb":(21.99,"GBP")}
            return Response(payload(country,*prices[country]))
        with patch("src.search.apple_books.urlopen",side_effect=fake_api) as api:
            with urlopen(url,timeout=5) as res:html=res.read().decode("utf-8")
            self.assertIn("Apple Books",html)
            self.assertIn('value="apple-books"',html)
            self.assertNotIn('value="demo-search"',html)
            self.assertNotIn('name="action" value="job"',html)
            self.assertEqual(api.call_count,0)
            token=re.search(r'name="token" value="([^"]+)',html).group(1)
            fields={"token":token,"action":"apple-books","job":self.job,"countries":"us,gb,de"}
            with urlopen(Request(url,data=urlencode(fields).encode()),timeout=5) as res:
                html=res.read().decode("utf-8")
            self.assertIn("29.99",html);self.assertIn("21.99",html)
            self.assertIn("DE:",html);self.assertIn("UTC",html)
            self.assertEqual(api.call_count,3)
            rows=offers.list_offers(self.job)
            self.assertEqual([x["comparison"] for x in rows],["within_budget","other_currency"])
            self.assertTrue(all(x["source"]=="apple_books" for x in rows))
            self.assertEqual({x["currency"] for x in rows},{"USD","GBP"})
            # Generic fixture mode and token-less live queries cannot alter this DB.
            fields["action"]="demo-search"
            with self.assertRaises(HTTPError) as cm:urlopen(Request(url,data=urlencode(fields).encode()),timeout=5)
            self.assertEqual(cm.exception.code,400);cm.exception.close()
            fields["action"]="apple-books";fields.pop("token")
            with self.assertRaises(HTTPError) as cm:urlopen(Request(url,data=urlencode(fields).encode()),timeout=5)
            self.assertEqual(cm.exception.code,403);cm.exception.close()
            self.assertEqual(api.call_count,3)
            self.assertEqual(len(offers.list_offers(self.job)),2)

    def test_unique_storefront_and_price_change(self):
        with patch("src.search.apple_books.urlopen",return_value=Response(payload("us",29.99,"USD"))):
            first=lookup_report(TRACK_ID,["us"],self.job)["offers"][0]
        offers.set_review(first,"shortlisted")
        with patch("src.search.apple_books.urlopen",return_value=Response(payload("us",30.99,"USD",slug="new-slug"))):
            second=lookup_report(TRACK_ID,["us"],self.job)["offers"][0]
        self.assertEqual(first,second)
        rows=offers.list_offers(self.job)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["price"],"30.99")
        self.assertEqual(rows[0]["review_status"],"pending")

    def test_invalid_storefront_scope_no_network(self):
        with patch("src.search.apple_books.urlopen") as api:
            for countries in [["ru"],["us","gb","de","fr"],[]]:
                with self.assertRaises(ValueError):lookup_report(TRACK_ID,countries,self.job)
            self.assertEqual(api.call_count,0)
        self.assertEqual(offers.list_offers(self.job),[])

    def test_exact_book_source_validation(self):
        good=payload("us",29.99,"USD")
        self.assertIsNotNone(parse_book(good,TRACK_ID,"us"))
        self.assertIsNone(parse_book(good,TRACK_ID,"gb"))
        self.assertIsNone(parse_book(good,"123","us"))
        good["results"][0]["trackViewUrl"]="https://books.apple.com.evil.example/us/book/id"+TRACK_ID
        self.assertIsNone(parse_book(good,TRACK_ID,"us"))

if __name__=="__main__":unittest.main()
