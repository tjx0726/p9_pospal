"""All data and outcomes in this file are synthetic."""

import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from p9_pospal.operations import WRITES, Adapter, Context, process, scope
from p9_pospal.operations.core import now
from p9_pospal.operations.synthetic import CATEGORY, CODE, STORES, SUPPLIER, UID, Server
from p9_pospal.profiles import Profile
from p9_pospal.skill.web import QueryError, Session

LINE = {"barcode": CODE, "quantity": 2, "cost": "10.00"}
BASE = {"store": "CW", "supplierUid": SUPPLIER}
PO = dict(BASE, purchaseId="301", number="CG01")
ORDER = dict(
    BASE,
    action="purchase.create",
    key="create-order",
    reference="ORDER-123",
    basis="GBP-net",
    lines=[dict(LINE, quantity=6, gift=1)],
)
APPROVE = dict(PO, action="purchase.confirm", key="approve-order")
RECEIPT = dict(
    PO,
    action="purchase.receive",
    key="receive-first",
    reference="DELIVERY-1",
    lines=[dict(LINE, gift=1, receivedPaid=0, receivedGift=0)],
)
MOVE = {"source": "CW", "destination": "RR", "lines": [LINE]}
OUT = dict(MOVE, action="transfer.create", key="move-create", reference="MOVE-123", valuation="last")
DISPATCH = dict(
    MOVE, action="transfer.dispatch", key="move-send", outId="101", outUid="902", number="FLOW-101"
)
ARRIVE = dict(DISPATCH, action="transfer.receive", key="move-arrive", inId="102")
PRICE = {
    "action": "price.create",
    "key": "test-price",
    "stores": ["CW", "RR"],
    "executeAt": (now() + timedelta(days=7)).strftime("%Y-%m-%d 17:00"),
    "lines": [{"barcode": CODE, "old": "20.00", "price": "22", "tiers": {CATEGORY: "21"}}],
}
REF = {"barcode": CODE, "id": "201", "uid": UID}
SET = {
    "action": "stock.set",
    "key": "stock-set",
    "store": "CW",
    "reason": "synthetic",
    "lines": [dict(REF, expected=10, quantity=0)],
}
COUNT = dict(
    SET, action="stocktake.apply", method="delta", lines=[dict(REF, expected=10, book=8, counted=7)]
)
BAR = dict(SET, action="product.barcode", lines=[dict(REF, newBarcode="0000109")])


NATIVE = {
    "action": "stocktake.finish",
    "key": "demo-finish-01",
    "store": "CW",
    "createdDate": "2026-12-26",
    "schemeNumber": "DEMO-01",
    "schemeUid": "9007199254749101",
    "workflow": "audit",
}
INSPECT_COUNT = {k: NATIVE[k] for k in ("store", "createdDate", "schemeNumber")}
INSPECT_COUNT["action"] = "stocktake.inspect"


class Operations(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def run_job(self, job, apply=True, plan=None):
        login = job.get("store", "London")
        targets = (login,) if login == "CW" else ("CW", "RR")
        profile = Profile(login, login, targets, None)
        handler = scope(job, profile)
        api = self.server.connect(STORES[login])

        def run(token):
            ctx = Context(job, {t: STORES[t] for t in targets}, api, self.directory)
            return process(ctx, handler, "synthetic", token)

        preview = run(None)
        return run(plan or preview["planId"]) if apply else preview

    def test_purchase(self):
        for job in (ORDER, APPROVE, RECEIPT):
            self.assertTrue(self.run_job(job)["verified"])
        self.assertEqual(self.server.products["20"]["stock"], 13)
        self.assertEqual(
            self.run_job(dict(PO, action="purchase.inspect"), False)["lines"][CODE]["openPaid"], "4"
        )
        with self.assertRaises(QueryError):
            self.run_job(dict(RECEIPT, key="second-order"))

    def test_transfer(self):
        for job in (OUT, DISPATCH, ARRIVE):
            self.assertTrue(self.run_job(job)["verified"])
        self.assertEqual([self.server.products[i]["stock"] for i in ("20", "30")], [8, 12])

    def test_price(self):
        self.server.timeout = True
        result = self.run_job(PRICE)
        self.assertTrue(result["responseUncertain"])
        self.assertEqual(result["state"], "scheduled")
        self.assertEqual(len(self.server.writes), 1)
        self.assertEqual(
            self.server.rules["401"]["products"][0]["productCustomerPrices"][0]["price"], "21.00"
        )

    def test_adjust(self):
        self.run_job(SET)
        self.assertEqual(self.server.products["20"]["stock"], 0)

    def test_barcode(self):
        self.run_job(BAR)
        self.assertEqual(self.server.products["20"]["barcode"], "0000109")
        self.assertEqual(self.server.products["30"]["barcode"], CODE)

    def test_count(self):
        self.run_job(COUNT)
        self.assertEqual(self.server.products["20"]["stock"], 9)

    def test_replace(self):
        self.run_job(dict(COUNT, method="replace"))
        self.assertEqual(self.server.products["20"]["stock"], 7)

    def test_guards(self):
        for job in (
            dict(SET, lines=[dict(SET["lines"][0], expected=8)]),
            dict(BAR, lines=[dict(REF, newBarcode=CODE)]),
            dict(PRICE, lines=[dict(PRICE["lines"][0], tiers={"123": "0"})]),
        ):
            with self.assertRaises(QueryError):
                self.run_job(job)
        with self.assertRaises(QueryError):
            self.run_job(SET, plan="bad")
        with self.assertRaises(QueryError):
            scope(SET, Profile("London", "London", ("CW",), None))
        self.assertFalse(self.server.writes)

    def test_replay(self):
        self.run_job(SET)
        self.server.products["20"]["stock"] = 10
        with self.assertRaises(QueryError):
            self.run_job(SET)
        self.assertEqual(len(self.server.writes), 1)

    def test_read_only(self):
        for job in (ORDER, OUT, SET, COUNT, BAR, PRICE):
            self.run_job(job, False)
        self.assertFalse(self.server.writes)
        self.assertFalse(set(WRITES.values()) & Session.POST)
        with self.assertRaises(QueryError):
            Adapter(Session("https://example.invalid", "10")).post(WRITES["stock.set"], {})

    def test_price_inspect_and_tier_only(self):
        job = dict(PRICE, lines=[dict(PRICE["lines"][0], price="20")])
        result = self.run_job(job)
        inspect = dict(job, action="price.inspect", ruleId=result["ruleId"], operationKey=job["key"])
        del inspect["key"]
        self.assertFalse(self.run_job(inspect, False)["livePricesVerified"])
        self.server.rules["401"]["state"] = 1
        with self.assertRaises(QueryError):
            self.run_job(inspect, False)
        for store in ("20", "30"):
            self.server.products[store]["customerPrices"][0]["price"] = 21
        self.assertTrue(self.run_job(inspect, False)["livePricesVerified"])

    def test_wrong_ledger(self):
        self.run_job(OUT)
        move = self.server.move

        def inverted(doc, direction):
            move(doc, -direction)

        self.server.move = inverted
        with self.assertRaises(QueryError):
            self.run_job(DISPATCH)
        self.assertIn("unresolved", (self.directory / "move-send.jsonl").read_text())

    def test_unknown_without_effect(self):
        def lost(*args):
            raise TimeoutError

        self.server.save = lost
        with self.assertRaises(QueryError):
            self.run_job(SET)
        with self.assertRaises(QueryError):
            self.run_job(SET)
        self.assertEqual(len(self.server.writes), 1)

    def test_ordinary_session_remains_readonly(self):
        import io
        import json
        from urllib.parse import parse_qs

        server = self.server
        submitted = []

        class Opener:
            def open(self, request, timeout):
                path = request.selector
                if path == "/Setting/Info":
                    data = '<script>var userId = "20"</script>'
                else:
                    form = {k: v[0] for k, v in parse_qs(request.data.decode()).items()}
                    if path in ("/Product/SaveProduct", "/Product/SaveProducts"):
                        submitted.append(path)
                        result = server.save("20", "stock.set", form)
                    else:
                        result = server.read(path, form)
                    data = json.dumps(dict(successed=True, **result))
                response = io.BytesIO(data.encode())
                response.headers = {}
                response.status = 200
                response.geturl = lambda: request.full_url
                return response

        session = Session("https://example.invalid", "20", Opener())
        handler = scope(SET, Profile("CW", "CW", ("CW",), None))

        def run(plan=None, job=SET):
            ctx = Context(job, {"CW": "20"}, Adapter(session), self.directory)
            return process(ctx, handler, "synthetic", plan)

        plan = run()["planId"]
        server.products["20"]["buyPrice"] = 11
        with self.assertRaises(QueryError):
            run(plan)
        self.assertFalse(submitted)
        self.assertTrue(run(run()["planId"])["verified"])
        self.assertEqual(submitted, ["/Product/SaveProduct"])
        self.assertNotIn(submitted[0], session.POST)
        job = dict(self.pair(), key="variant-http")
        preview = run(job=job)
        self.assertTrue(run(preview["planId"], job)["verified"])
        self.assertEqual(submitted, ["/Product/SaveProduct", "/Product/SaveProducts"])
        self.assertNotIn(submitted[1], session.POST)

    def test_cli(self):
        import io
        import json
        from contextlib import redirect_stderr, redirect_stdout

        from p9_pospal.cli import main

        for job in (ORDER, APPROVE, RECEIPT, OUT, DISPATCH, ARRIVE, PRICE, BAR, COUNT, SET, NATIVE):
            path = self.directory / "synthetic.json"
            path.write_text(json.dumps(job))
            flags = (
                ["--store", "CW", "--profile", "CW"]
                if "store" in job
                else ["--store", "CW", "--store", "RR"]
            )
            args = ["--demo", "--job", str(path), *flags]

            def invoke(action, *extra, args=args):
                out = io.StringIO()
                with redirect_stdout(out), redirect_stderr(out):
                    status = main(["ops", action, *args, *extra])
                self.assertEqual(status, 0, out.getvalue())
                payload = json.loads(out.getvalue())
                self.assertTrue(payload["synthetic"])
                self.assertFalse(payload["liveWrites"])
                return payload["result"]

            preview = invoke("plan")
            self.assertTrue(invoke("apply", "--plan-id", preview["planId"])["verified"])

    def test_count_stops_after_first_uncertain_response(self):
        second = dict(COUNT["lines"][0], id="202", uid="902", barcode="000102")
        self.server.products["extra"] = dict(
            self.server.products["20"], id="202", uid="902", barcode="000102"
        )
        self.server.timeout = True
        with self.assertRaisesRegex(QueryError, "RECONCILE_BEFORE_CONTINUING"):
            self.run_job(dict(COUNT, lines=[*COUNT["lines"], second]))
        self.assertEqual(len(self.server.writes), 1)
        self.assertEqual(self.server.products["20"]["stock"], 9)
        self.assertEqual(self.server.products["extra"]["stock"], 10)

    def test_full_preflight_before_count(self):
        second = dict(COUNT["lines"][0], id="301", barcode="000102")
        with self.assertRaises(QueryError):
            self.run_job(dict(COUNT, lines=[*COUNT["lines"], second]))
        self.assertFalse(self.server.writes)

    def test_documented_examples(self):
        import json

        examples = Path(__file__).parents[1] / "docs" / "writes.md"
        jobs = [
            json.loads(line)
            for line in examples.read_text().splitlines()
            if line.startswith('{"action"')
        ]
        self.assertEqual({j["action"] for j in jobs}, set(WRITES) | {"stocktake.inspect"})
        for job in jobs:
            self.server = Server()
            self.server.prepare(job["action"])
            if job["action"] == "stocktake.inspect":
                self.assertEqual(self.run_job(job, False)["state"], "summarized")
                continue
            if job["action"] == "price.create":
                job["executeAt"] = PRICE["executeAt"]
            self.assertTrue(self.run_job(job)["verified"])

    def test_native_count_audit(self):
        self.assertEqual(self.run_job(INSPECT_COUNT, False)["state"], "summarized")
        result = self.run_job(NATIVE)
        self.assertEqual(result["stockTakingId"], "801")
        self.assertEqual(result["auditStatus"], "待审核")
        self.assertEqual(self.server.products["20"]["stock"], 10)
        self.assertEqual(
            self.server.writes,
            [
                (
                    "20",
                    "stocktake.finish",
                    {
                        "schemeUserId": "20",
                        "schemeUid": NATIVE["schemeUid"],
                        "useSoftOriginalStockCheck": True,
                        "confirmOriginalStockMismatch": False,
                    },
                )
            ],
        )
        self.assertEqual(self.run_job(INSPECT_COUNT, False)["orderNo"], "COUNT-801")
        self.assertIn("COUNT-801", (self.directory / "demo-finish-01.jsonl").read_text())
        with self.assertRaisesRegex(QueryError, "SCHEME_ALREADY_FINISHED"):
            self.run_job(dict(NATIVE, key="different-key"))
        self.assertEqual(len(self.server.writes), 1)

    def test_native_count_direct(self):
        self.server.audit = False
        with self.assertRaisesRegex(QueryError, "SCHEME_AUDIT_CHANGED"):
            self.run_job(NATIVE)
        self.assertFalse(self.server.writes)
        self.assertTrue(self.run_job(dict(NATIVE, workflow="direct"))["verified"])
        self.assertEqual(self.server.products["20"]["stock"], 9)

    def test_native_count_paged_and_timeout(self):
        self.server.scheme_rows.extend(
            {"ProductUid": str(n), "Barcode": "00" + str(n), "Stock": 1, "Quantity": 1, "Difference": 0}
            for n in range(1, 12)
        )
        self.server.timeout = True
        result = self.run_job(NATIVE)
        self.assertTrue(result["responseUncertain"])
        self.assertEqual(len(result["lines"]), 12)
        self.assertEqual(len(self.server.writes), 1)

    def test_native_count_unready_or_wrong_scope(self):
        for job in (dict(NATIVE, schemeUid="1"), dict(NATIVE, schemeNumber="other")):
            with self.assertRaises(QueryError):
                self.run_job(job)
        self.server.scheme_rows[0]["Quantity"] = None
        with self.assertRaisesRegex(QueryError, "SCHEME_PENDING"):
            self.run_job(NATIVE)
        self.assertFalse(self.server.writes)

    def test_native_count_mismatch_not_overridden(self):
        self.server.save = lambda *_: {"requiresOriginalStockConfirmation": True}
        with self.assertRaisesRegex(QueryError, "ORIGINAL_STOCK_MISMATCH"):
            self.run_job(NATIVE)
        self.assertEqual(len(self.server.writes), 1)

    def test_native_count_missing_document(self):
        read = self.server.read

        def missing(path, form):
            result = read(path, form)
            result.pop("history", None)
            return result

        self.server.read = missing
        with self.assertRaisesRegex(QueryError, "MISSING_STOCKTAKE_DOCUMENT"):
            self.run_job(NATIVE)
        self.assertEqual(len(self.server.writes), 1)

    def pair(self):
        return dict(
            SET,
            lines=[
                {"barcode": "000701", "id": "701", "uid": "801", "expected": 4, "quantity": 3},
                {"barcode": "000702", "id": "702", "uid": "802", "expected": 6, "quantity": 14},
            ],
        )

    def test_variant_group(self):
        import json

        self.server.products["000701"]["enable"] = 0
        self.server.products["000702"].pop("supplierName")
        result = self.run_job(self.pair())
        self.assertEqual(result["submissions"], 1)
        self.assertEqual(len(self.server.writes), 1)
        form = self.server.writes[0][2]
        self.assertEqual([x["id"] for x in json.loads(form["productsJson"])], ["702", "701"])
        self.assertEqual(
            json.loads(form["specProductOrders"]), self.server.specs["000701"]["specProductOrders"]
        )
        self.assertEqual(form["caseproductsJson"], "[]")
        self.assertEqual(self.server.products["000701"]["enable"], 0)
        self.assertEqual(len(result["results"][0]["changes"]), 2)

    def test_variant_single_and_ordinary(self):
        job = self.pair()
        job["lines"][0] = SET["lines"][0]
        self.assertEqual(self.run_job(job)["submissions"], 2)
        self.assertEqual(self.server.products["000701"]["stock"], 4)
        self.assertEqual(self.server.products["000702"]["stock"], 14)

    def test_variant_mismatch_blocks_entire_job(self):
        self.server.specs["000702"]["specProductOrders"].reverse()
        with self.assertRaisesRegex(QueryError, "SPEC_GROUP_CHANGED"):
            self.run_job(self.pair())
        self.assertFalse(self.server.writes)

    def test_variant_stocktake(self):
        job = dict(
            COUNT,
            lines=[
                dict(
                    {k: v for k, v in r.items() if k != "quantity"},
                    book=r["expected"],
                    counted=r["quantity"],
                )
                for r in self.pair()["lines"]
            ],
        )
        self.assertTrue(self.run_job(job)["verified"])
        self.assertEqual(len(self.server.writes), 1)

    def test_variant_link_drift(self):
        save = self.server.save

        def drift(*args):
            result = save(*args)
            self.server.specs["000702"]["caseproductItems"].clear()
            return result

        self.server.save = drift
        with self.assertRaisesRegex(QueryError, "PRODUCT_READBACK"):
            self.run_job(self.pair())
        self.assertEqual(len(self.server.writes), 1)

    def test_existing_history_is_not_proof(self):
        save = self.server.save
        self.server.history["20"].append(
            {
                "productUid": "801",
                "barcode": "000701",
                "changeType": "editStock",
                "dateTime": "2030-01-01 12:00:00",
                "exactStock": 3,
            }
        )

        def stale(*args):
            result = save(*args)
            self.server.history["20"].pop()
            return result

        self.server.save = stale
        with self.assertRaisesRegex(QueryError, "STOCK_EDIT_HISTORY"):
            self.run_job(self.pair())
        self.assertEqual(len(self.server.writes), 1)

    def test_shared_stock_rejected(self):
        self.server.products["000702"]["StockProductUid"] = "801"
        with self.assertRaisesRegex(QueryError, "SPECIAL_STOCK_UNIT"):
            self.run_job(self.pair())
        self.assertFalse(self.server.writes)
