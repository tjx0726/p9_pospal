"""Phase 1 verification uses synthetic data only."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from p9_pospal.cli import main
from p9_pospal.operations import Context, process, scope
from p9_pospal.operations.directory import suppliers
from p9_pospal.operations.synthetic import STORES, Server
from p9_pospal.profiles import Profile
from p9_pospal.skill.web import QueryError


def examples():
    text = (Path(__file__).parents[1] / "docs/writes.md").read_text()
    return [
        json.loads(line)
        for line in text.split("### 商品、规格、分类和供应商")[1].splitlines()
        if line.startswith('{"action"')
    ]


class Management(unittest.TestCase):
    def setUp(self):
        self.jobs = {j["action"]: j for j in examples()}
        self.server = Server()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def operate(self, job, apply=True, token=None):
        copy = job["action"].endswith(".copy")
        store = job["store"]
        actor = "London" if copy else store
        targets = ("London", store) if copy else (store,)
        handler = scope(job, Profile(actor, actor, targets, None))

        def run(plan):
            ctx = Context(
                job, {k: STORES[k] for k in targets}, self.server.connect(STORES[actor]), self.folder
            )
            return process(ctx, handler, "synthetic", plan)

        preview = run(None)
        return run(token or preview["planId"]) if apply else preview

    def invoke(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            rc = main(list(args))
        self.assertEqual(rc, 0, out.getvalue())
        return json.loads(out.getvalue())

    def test_cli_examples(self):
        for job in examples():
            with self.subTest(action=job["action"]):
                path = self.folder / "demo.json"
                path.write_text(json.dumps(job))
                flags = ["--demo", "--store", "CW", "--job", str(path)]
                if job["action"].endswith(".copy"):
                    flags += ["--profile", "London", "--store", "London"]
                else:
                    flags += ["--profile", "CW"]
                preview = self.invoke("ops", "plan", *flags)
                self.assertTrue(preview["synthetic"])
                if not job["action"].endswith(".inspect"):
                    applied = self.invoke(
                        "ops", "apply", *flags, "--plan-id", preview["result"]["planId"]
                    )
                    self.assertFalse(applied["liveWrites"])
                    self.assertTrue(applied["result"]["verified"])

    def test_query(self):
        result = self.invoke("suppliers", "--demo", "--store", "CW", "--keyword", "0001")
        self.assertEqual(result["stores"]["CW"]["rows"][0]["number"], "0001")
        self.assertEqual(
            self.invoke("suppliers", "--demo", "--store", "CW", "--keyword", "xyz")["stores"]["CW"][
                "rows"
            ],
            [],
        )
        with self.assertRaises(QueryError):
            suppliers({"suppliersJson": [{"userId": "30"}]}, "20")
        with self.assertRaises(QueryError):
            suppliers({}, "20")

    def test_product_conflict_disabled(self):
        job = self.jobs["product.create"]
        self.server.products["20"]["productExtBarcodes"] = [{"extBarcode": "000206"}]
        self.server.products["20"]["enable"] = 0
        with self.assertRaises(QueryError):
            self.operate(job)
        self.assertFalse(self.server.writes)

    def test_ordinary_spu_guard(self):
        product = self.server.products["20"]
        product["spu"] = product["barcode"]
        product.pop("attribute5", None)
        job = self.jobs["product.update"]
        self.operate(job, apply=False)
        for marker in ({"UseSpec": True}, {"specNum": 2}, {"attribute5": "group"}, {"spu": "other"}):
            self.server.products["20"] = dict(product, **marker)
            with self.assertRaisesRegex(QueryError, "USE_PRODUCT_VARIANTS"):
                self.operate(job)
        self.assertFalse(self.server.writes)

    def test_supplier_settlement_readback(self):
        from p9_pospal.operations.directory import supplier_form

        result = self.operate(self.jobs["supplier.create"])
        row = self.server.suppliers[result["id"]]
        ext = row["supplierExt"]
        self.assertNotIn("settlementValue", ext)
        self.assertEqual(supplier_form(row, ext)["supplierExt"]["settlementValue"], "")
        with self.assertRaisesRegex(QueryError, "SUPPLIER_SETTLEMENT"):
            supplier_form(row, dict(ext, settlementType=1))

    def test_alias_roundtrip(self):
        job = self.jobs["product.update"]
        self.operate(job)
        product = self.server.products["20"]
        self.assertEqual(product["productExtBarcodes"], [{"extBarcode": "000109"}])
        self.assertEqual(product["stock"], 10)
        self.assertEqual(product["buyPrice"], "9.50")
        self.operate(dict(job, key="remove-01", set={"removeAliases": ["000109"]}))
        self.assertEqual(product["productExtBarcodes"], [])
        with self.assertRaises(QueryError):
            self.operate(dict(job, key="remove-02", set={"removeAliases": ["000109"]}))

    def test_disabled_alias_collision(self):
        self.server.products["negative"] = dict(
            self.server.products["20"], id="3009", uid="9109", enable=0, barcode="000205"
        )
        with self.assertRaisesRegex(QueryError, "BARCODE_IN_USE"):
            self.operate(self.jobs["product.create"])
        self.assertFalse(self.server.writes)

    def test_product_defaults_and_lost_response(self):
        self.server.timeout = True
        result = self.operate(self.jobs["product.create"])
        self.assertTrue(result["responseUncertain"])
        created = self.server.products[result["id"]]
        self.assertEqual(created["stock"], 0)
        self.assertNotIn("attribute4", created)
        self.assertEqual(created["customerPrices"], [])
        self.assertEqual(len(self.server.writes), 1)

    def test_copy_guard(self):
        job = self.jobs["product.copy"]
        self.server.prepare(job["action"])
        with self.assertRaises(QueryError):
            scope(job, Profile("London", "London", ("CW",), None))
        self.server.products["10"]["customerPrices"] = [{"customerUid": "701", "price": "5"}]
        with self.assertRaisesRegex(QueryError, "PERSONAL_PRICE"):
            self.operate(job)
        self.assertFalse(self.server.writes)

    def test_copy_starts_at_zero(self):
        job = self.jobs["product.copy"]
        self.server.prepare(job["action"])
        result = self.operate(job)
        self.assertEqual(self.server.products[result["id"]]["stock"], 0)
        self.assertEqual(self.server.products["10"]["stock"], 10)
        with self.assertRaisesRegex(QueryError, "BARCODE_IN_USE"):
            self.operate(dict(job, key="other-copy"))
        self.assertEqual(len(self.server.writes), 1)

    def test_no_arbitrary_fields(self):
        for key in ("stock", "enable", "sellPrice", "userId", "supplierRangeList"):
            with self.assertRaises(QueryError):
                self.operate(dict(self.jobs["product.update"], set={key: "1"}))
        self.assertFalse(self.server.writes)

    def test_copy_one_variant(self):
        job = self.jobs["variant.copy"]
        self.server.prepare(job["action"])
        result = self.operate(job)
        self.assertEqual(len(result["created"]), 1)
        self.assertEqual(self.server.sku("20", "812")["buyPrice"], 8)
        self.assertEqual(self.server.sku("10", "812")["buyPrice"], 10)
        self.assertEqual(len(json.loads(self.server.writes[0][2]["productsJson"])), 1)

    def test_full_group_copy(self):
        job = dict(self.jobs["variant.copy"], store="RR", uids=["812", "811", "810"])
        del job["target"]
        self.server.prepare(job["action"])
        self.assertEqual(len(self.operate(job)["created"]), 3)
        self.assertEqual(
            str(json.loads(self.server.writes[0][2]["productsJson"])[0]["attribute7"]), "1"
        )

    def test_invalid_variant_selection(self):
        job = self.jobs["variant.copy"]
        self.server.prepare(job["action"])
        for uids in (["810"], ["812", "812"], [], ["899"]):
            with self.assertRaises(QueryError):
                self.operate(dict(job, uids=uids))
        self.assertFalse(self.server.writes)

    def test_variant_default_and_label(self):
        job = self.jobs["variant.create"]
        self.server.prepare(job["action"])
        invalid = dict(job["specifications"][0], specification="Pack 0")
        with self.assertRaisesRegex(QueryError, "DUPLICATE_SPEC"):
            self.operate(dict(job, specifications=[invalid]))
        self.server.sku("20", "811")["attribute7"] = "1"
        with self.assertRaisesRegex(QueryError, "DEFAULT_SPEC_REQUIRED"):
            self.operate(job)
        self.assertFalse(self.server.writes)

    def test_inspect_supplier_without_number(self):
        job = self.jobs["supplier.inspect"]
        number = job.pop("number")
        self.assertEqual(self.operate(job, apply=False)["number"], number)
        with self.assertRaisesRegex(QueryError, "SUPPLIER_CHANGED"):
            self.operate(dict(job, number="9999"), apply=False)
        self.assertFalse(self.server.writes)

    def test_supplier_bank_privacy_and_drift(self):
        job = self.jobs["supplier.update"]
        record = self.server.suppliers["501"]
        ext = record["supplierExt"]
        ext["bankAccount"] = "synthetic-private"
        preview = self.operate(job, False)
        ext["bankAccount"] = "synthetic-changed"
        with self.assertRaisesRegex(QueryError, "PLAN_MISMATCH"):
            self.operate(job, token=preview["planId"])
        self.assertFalse(self.server.writes)
        result = self.operate(job)
        self.assertEqual(record["supplierExt"]["bankAccount"], "synthetic-changed")
        text = json.dumps([preview, result]) + (self.folder / (job["key"] + ".jsonl")).read_text()
        self.assertNotIn("synthetic-", text)
        self.assertNotIn("@example", text)

    def test_supplier_duplicate_disabled_and_foreign(self):
        job = self.jobs["supplier.create"]
        self.server.suppliers["501"].update(enable=0, number=job["number"])
        with self.assertRaisesRegex(QueryError, "SUPPLIER_IN_USE"):
            self.operate(job)
        with self.assertRaisesRegex(QueryError, "SUPPLIER_SCOPE"):
            self.operate(dict(self.jobs["supplier.update"], id="502"))
        self.assertFalse(self.server.writes)

    def test_masked_supplier(self):
        self.server.suppliers["501"]["supplierExt"]["bankAccount"] = "****123"
        with self.assertRaisesRegex(QueryError, "MASKED_SUPPLIER"):
            self.operate(self.jobs["supplier.update"])
        self.assertFalse(self.server.writes)

    def test_category_must_be_empty(self):
        job = self.jobs["category.delete"]
        with self.assertRaisesRegex(QueryError, "CATEGORY_NOT_EMPTY"):
            self.operate(dict(job, name="Synthetic category", uid="702"))
        self.server.categories["20"][0]["parentUid"] = "703"
        with self.assertRaisesRegex(QueryError, "CATEGORY_HAS_CHILDREN"):
            self.operate(job)
        self.assertFalse(self.server.writes)
