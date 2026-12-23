import json, os, re, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen, Request
from urllib.parse import urlencode
from urllib.error import HTTPError
from src import db, offers
from src.demo import seed
from src.dashboard import serve
from src.search.apple_books import parse_book, lookup

class OfferTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{"SHOPPING_AGENT_DB":str(Path(self.temp.name)/"test.db")})
        self.env.start()
        self.job=seed()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.temp.cleanup)
    def test_seed_comparison(self):
        rows=offers.list_offers(self.job)
        self.assertEqual(len(rows),5)
        self.assertEqual(rows[0]["comparison"],"within_budget")
        self.assertEqual(rows[0]["total"],"265")
        self.assertEqual({x["comparison"] for x in rows},{"within_budget","over_budget","shipping_unknown","other_currency","price_unknown"})
    def test_dedup_and_reapproval(self):
        mid=offers.add_offer(self.job,"Item","https://seller.example/a?sku=10&utm_source=x#one","25","USD","2")
        offers.set_review(mid,"shortlisted")
        self.assertEqual(mid,offers.add_offer(self.job,"Item","https://seller.example/a?sku=10","25","USD","2"))
        self.assertEqual(next(r for r in offers.list_offers(self.job) if r["id"]==mid)["review_status"],"shortlisted")
        offers.add_offer(self.job,"Item","https://seller.example/a?sku=10","26","USD","2")
        self.assertEqual(next(r for r in offers.list_offers(self.job) if r["id"]==mid)["review_status"],"pending")
        other=offers.add_offer(self.job,"Item 2","https://seller.example/a?sku=20","25","USD","2")
        self.assertNotEqual(mid,other)
    def test_validation(self):
        for bad in ["nan","inf","-1","1E+100","1.00001"]:
            with self.assertRaises(ValueError):offers.amount(bad)
        for url in ["file:///tmp/x","http://127.0.0.1/a","https://localhost/a","https://u:p@seller.example"]:
            with self.assertRaises(ValueError):offers.canonical_url(url)
        with self.assertRaises(ValueError):offers.add_offer(self.job,"Invalid","https://seller.example/one","100","XXX")
    def test_search_does_not_replace_manual(self):
        mid=offers.add_offer(self.job,"Manual","https://seller.example/10","99","USD","0")
        with patch("src.search.serper.search",return_value=[{"title":"Search","url":"https://seller.example/10","snippet":"100 USD"},{"title":"New","url":"https://seller.example/11","snippet":"225 USD"}]):
            self.assertEqual(offers.search_job_offers(self.job),2)
        row=next(x for x in offers.list_offers(self.job) if x["id"]==mid)
        self.assertEqual(row["price"],"99")
        self.assertEqual(row["source"],"manual")
        row=next(x for x in offers.list_offers(self.job) if x["url"].endswith("/11"))
        self.assertEqual(row["comparison"],"unverified_snippet")
    def test_snippets(self):
        self.assertEqual(offers.snippet_price("Price 120 USD"),("120","USD"))
        self.assertEqual(offers.snippet_price("from 90 USD"),(None,None))
        self.assertEqual(offers.snippet_price("90 USD / 100 USD"),(None,None))
        self.assertEqual(offers.snippet_price("$120"),(None,None))
        self.assertEqual(offers.snippet_price("90 USD per month"),(None,None))
    def test_source_rows_separate(self):
        self.assertTrue(all(x["source"]=="demo" for x in offers.list_offers(self.job)))
        with patch.dict(os.environ,{"SHOPPING_AGENT_DEMO":"1"}):
            with self.assertRaises(RuntimeError):offers.search_job_offers(self.job)
    def test_legacy_db_survives(self):
        lid=db.add_lead(job_id=self.job,title="Old lead",url="https://old.example")
        offers.init_db()
        self.assertEqual(db.get_lead(lid)["title"],"Old lead")
    def test_send_single_claim_no_duplicate(self):
        lid=db.add_lead(job_id=self.job,title="Old lead",url="https://old.example")
        mid=db.queue_outbound(lid,"gmail","test","Fictional example")
        self.assertIsNone(db.claim_approved(mid))
        db.approve_outbound(mid)
        self.assertIsNotNone(db.claim_approved(mid))
        self.assertIsNone(db.claim_approved(mid))
    def test_apple_parse(self):
        data={"results":[{"trackId":123,"kind":"ebook","trackName":"Example","price":3.50,"currency":"USD","trackViewUrl":"https://books.apple.com/us/book/id123"}]}
        row=parse_book(data,123,"us")
        self.assertEqual(row["source"],"apple_books")
        self.assertIsNone(parse_book(data,124,"us"))
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,*args):return json.dumps(data).encode()
        with patch("src.search.apple_books.urlopen",return_value=Response()):
            ids=lookup("123",["us"],self.job)
        self.assertEqual(len(ids),1)
        self.assertEqual(next(x for x in offers.list_offers(self.job) if x["id"]==ids[0])["total"],"3.5")
    def test_dashboard_end_to_end(self):
        with patch.dict(os.environ,{"SHOPPING_AGENT_DEMO":"1"}):
            self.check_dashboard()
    def check_dashboard(self):
        ready=threading.Event()
        box=[]
        def start(server):box.append(server);ready.set()
        thread=threading.Thread(target=serve,args=(0,),kwargs={"ready":start},daemon=True)
        thread.start();self.assertTrue(ready.wait(8))
        self.addCleanup(lambda:(box[0].shutdown(),thread.join(timeout=3)))
        url=f"http://127.0.0.1:{box[0].server_port}/"
        with urlopen(url,timeout=5) as res:
            html=res.read().decode()
        self.assertIn("Store A",html)
        self.assertIn("Store B",html)
        token=re.search(r'name="token" value="([^"]+)',html).group(1)
        job_payload={"token":token,"action":"job","name":"New demo","query":"monitor 27 IPS","countries":"UZ,RU","max_price":"300","currency":"USD"}
        with urlopen(Request(url,data=urlencode(job_payload).encode()),timeout=5) as res:self.assertEqual(res.status,200)
        fresh=db.list_jobs()[-1]["id"]
        self.assertEqual(offers.list_offers(fresh),[])
        data={"token":token,"action":"demo-search","job":fresh}
        with urlopen(Request(url,data=urlencode(data).encode()),timeout=5) as res:self.assertEqual(res.status,200)
        self.assertEqual(len(offers.list_offers(fresh)),5)
        top=offers.list_offers(self.job)[0]
        payload={"token":token,"action":"review","job":self.job,"offer":top["id"],"status":"shortlisted"}
        with urlopen(Request(url,data=urlencode(payload).encode()),timeout=5) as res:
            self.assertEqual(res.status,200)
        self.assertEqual(offers.list_offers(self.job)[0]["review_status"],"shortlisted")
        # Missing confirmation token doesn't modify state.
        payload.pop("token");payload["status"]="rejected"
        with self.assertRaises(HTTPError) as cm:urlopen(Request(url,data=urlencode(payload).encode()),timeout=5)
        self.assertEqual(cm.exception.code,403)
        cm.exception.close()
        self.assertEqual(offers.list_offers(self.job)[0]["review_status"],"shortlisted")
        payload={"token":token,"action":"offer","job":self.job,"title":"<script>alert(1)</script>","url":"https://new.example/monitor","price":"199","currency":"USD","shipping":"0"}
        with urlopen(Request(url,data=urlencode(payload).encode()),timeout=5) as res:
            body=res.read().decode()
        self.assertNotIn("<script>alert(1)</script>",body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;",body)
        self.assertEqual(offers.list_offers(self.job)[0]["total"],"199")
if __name__=="__main__":unittest.main()
