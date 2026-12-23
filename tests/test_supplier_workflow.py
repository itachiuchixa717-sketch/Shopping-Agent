import json,os,re,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen,Request
from urllib.parse import urlencode
from urllib.error import HTTPError
from src import db,supplier_workflow as wf
from src.supplier_demo import seed
from src.dashboard import serve
from src.search import supplier_catalog as catalog

class SupplierTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{"SHOPPING_AGENT_DB":str(Path(tmp.name)/"supplier.db"),
                                  "SHOPPING_AGENT_DEMO":"1","SHOPPING_AGENT_SUPPLIER_DEMO":"1"})
        env.start();self.addCleanup(env.stop)
        self.job=seed()
    def by_key(self,key):
        return next(x for x in wf.results(self.job) if x["seller_key"]==key)
    def test_pencil_direction_and_no_duplicates(self):
        self.assertEqual(len(wf.results(self.job)),4)
        self.assertTrue(all(x["source"]=="fixture" and x["unit_price"] is None for x in wf.results(self.job)))
        wf.discover(self.job)
        self.assertEqual(len(wf.results(self.job)),4)
        j=wf.create_direction("Новый","карандаши",1000,"CN","","200","USD","new","invoice","fixture")
        wf.discover(j);self.assertEqual(len(wf.results(j)),2)
    def test_unknown_directions_do_not_invent(self):
        for term in ("Точилки для карандашей","цветные карандаши","мотоциклы"):
            j=wf.create_direction(term,term,10,"","","200","USD","new","unspecified","fixture")
            wf.discover(j);self.assertEqual(wf.results(j),[])
    def test_full_negotiation_and_idempotence(self):
        row=self.by_key("pencil-a");cid=row["id"]
        self.assertEqual(wf.prepare_draft(cid),"draft_ready")
        wf.prepare_draft(cid)
        self.assertEqual(len(wf.messages(cid)),1)
        self.assertIn("1000",wf.messages(cid)[0]["body"])
        self.assertIn("Hello DEMO Pencil Factory A",wf.messages(cid)[0]["body"])
        self.assertEqual(wf.simulate_reply(cid),"review_ready")
        row=self.by_key("pencil-a")
        self.assertEqual(row["total"],"155.00")
        self.assertEqual(row["comparison"],"within_budget")
        wf.review(cid,"shortlisted")
        self.assertEqual(self.by_key("pencil-a")["review"],"shortlisted")
        with self.assertRaises(ValueError):wf.simulate_reply(cid)
        self.assertEqual(len(wf.messages(cid)),2)
        self.assertEqual(db.list_outbound(),[])
    def test_clarify_shipping_and_other_currency(self):
        cid=self.by_key("pencil-b")["id"]
        wf.prepare_draft(cid)
        self.assertEqual(wf.simulate_reply(cid),"needs_clarification")
        self.assertEqual(self.by_key("pencil-b")["comparison"],"shipping_unknown")
        self.assertEqual(wf.messages(cid)[-1]["kind"],"draft_followup")
        with self.assertRaises(ValueError):wf.review(cid,"shortlisted")
        self.assertEqual(wf.simulate_reply(cid),"review_ready")
        self.assertEqual(self.by_key("pencil-b")["total"],"175.00")
        self.assertEqual(len(wf.messages(cid)),4)
        c=self.by_key("pencil-c")["id"];wf.prepare_draft(c);wf.simulate_reply(c)
        self.assertEqual(self.by_key("pencil-c")["comparison"],"other_currency")
        with self.assertRaises(ValueError):wf.review(c,"shortlisted")
        d=self.by_key("pencil-d")["id"];wf.prepare_draft(d);wf.simulate_reply(d)
        self.assertEqual(self.by_key("pencil-d")["comparison"],"unavailable")
    def test_live_catalog_scope_and_no_simulated_response(self):
        data=[{"title":"Printed Paper Cup","url":"https://dinilu.nl/products/cup"},
              {"title":"Reusable Mug","url":"/products/mug"},
              {"title":"Pencil Sharpener","url":"https://other.invalid/private"}]
        with patch.object(catalog,"_load",return_value=data):
            live=wf.create_direction("Чашки","cups",1000,"NL","","200","EUR","new","invoice","live_catalog")
            wf.discover(live)
            self.assertEqual(len(wf.results(live)),1)
            row=wf.results(live)[0]
            self.assertEqual(row["source"],"dinilu_public_catalog")
            self.assertEqual(row["seller"],"Dinilu Netherlands B.V.")
            self.assertEqual(row["comparison"],"quote_unknown")
            wf.prepare_draft(row["id"])
            with self.assertRaises(ValueError):wf.simulate_reply(row["id"])
            with self.assertRaises(ValueError):wf.review(row["id"],"shortlisted")
            self.assertEqual(len(wf.messages(row["id"])),1)
            none=wf.create_direction("Карандаши","карандаши",1000,"NL","","200","EUR","new","invoice","live_catalog")
            wf.discover(none);self.assertEqual(wf.results(none),[])
        with patch.object(catalog,"_load",side_effect=catalog.CatalogUnavailable("blocked")):
            j=wf.create_direction("Карандаши","карандаши",1000,"NL","","200","USD","new","invoice","live_catalog")
            message=wf.discover(j);self.assertEqual(wf.results(j),[])
            self.assertIn("blocked",message)
    def test_http_end_to_end_and_csrf(self):
        ready=threading.Event();box=[]
        def start(server):box.append(server);ready.set()
        thread=threading.Thread(target=serve,args=(0,),kwargs={"ready":start},daemon=True)
        thread.start();self.assertTrue(ready.wait(8))
        self.addCleanup(lambda:(box[0].shutdown(),thread.join(timeout=3)))
        url=f"http://127.0.0.1:{box[0].server_port}/"
        with urlopen(url,timeout=5) as res:html=res.read().decode("utf-8")
        self.assertIn("DEMO Pencil Factory A",html)
        token=re.search(r'name="token" value="([^"]+)',html).group(1)
        def post(data):
            with urlopen(Request(url,data=urlencode({"token":token,**data}).encode()),timeout=5) as res:
                self.assertEqual(res.status,200);return res.read().decode("utf-8")
        html=post(dict(action="supplier-create",name="Custom pencils",query="карандаши",quantity=1000,countries="UZ",
                       destination="Ташкент",budget="200",currency="USD",condition="new",payment="invoice",mode="fixture"))
        jid=wf.directions()[-1]["id"]
        self.assertEqual(len(wf.results(jid)),1)
        cid=wf.results(jid)[0]["id"]
        self.assertIn("DEMO Stationery B",html)
        post(dict(action="supplier-draft",job=jid,candidate=cid))
        post(dict(action="supplier-simulate",job=jid,candidate=cid))
        html=post(dict(action="supplier-simulate",job=jid,candidate=cid))
        self.assertIn("175.00",html)
        post(dict(action="supplier-review",job=jid,candidate=cid,status="shortlisted"))
        self.assertEqual(wf.results(jid)[0]["review"],"shortlisted")
        with self.assertRaises(HTTPError) as cm:
            urlopen(Request(url,data=urlencode(dict(action="supplier-review",job=jid,candidate=cid,status="rejected")).encode()),timeout=5)
        self.assertEqual(cm.exception.code,403);cm.exception.close()
        self.assertEqual(db.list_outbound(),[])
        self.assertEqual(wf.results(jid)[0]["review"],"shortlisted")

if __name__=="__main__":unittest.main()
