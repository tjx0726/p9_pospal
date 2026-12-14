import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

from p9_pospal import prices
from p9_pospal.demo import Demo
from p9_pospal.skill import pricing
from p9_pospal.skill.web import QueryError
from p9_pospal.stores import bindings

SAMPLE = Path(__file__).resolve().parents[1] / "examples/price.json"


class PriceTests(unittest.TestCase):
    def setUp(self):
        self.data = Demo()
        self.stores = bindings(["RR", "CW"], self.data)
        self.job = prices.load_job(SAMPLE)
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.journal = Path(work.name) / "job.json"

    def preview(self):
        return prices.preview(self.job, self.stores, "HQ", self.data)

    def execute(self, prepared):
        return pricing.execute_plan(self.data, prepared.plan, prepared.seeds, self.journal)

    def test_estimate_is_independent_and_excludes_personal_prices(self):
        member = self.data.products[1]["customerPrices"][0]
        self.data.products[1]["customerPrices"].append(dict(member, customerUid="1234", price=1))
        before = deepcopy(self.data.products)
        report = prices.impact(
            self.stores, self.data, "000-ALIAS", "16", [self.job["scope"]["categoryUids"][1]]
        )
        self.assertTrue(report["estimateOnly"])
        self.assertEqual(report["changedFields"], 2)
        self.assertEqual(report["rows"][0]["changes"][0]["from"], "14.00")
        self.assertNotIn("1234", str(report))
        self.assertEqual(self.data.products, before)
        self.assertEqual(self.data.events, [])

    def test_missing_ambiguous_and_mismatched_products(self):
        def lookup():
            return prices.impact(self.stores, self.data, "000-BOX", "17", [])

        copy = self.data.products.pop()
        with self.assertRaisesRegex(QueryError, "NO_ENABLED_MATCH"):
            lookup()
        self.data.products.append(dict(copy, uid="12345"))
        with self.assertRaisesRegex(QueryError, "CROSS_STORE_SKU_MISMATCH"):
            lookup()
        self.data.products.append(dict(copy, id="555"))
        with self.assertRaisesRegex(QueryError, "AMBIGUOUS_BARCODE"):
            lookup()
        self.assertEqual(self.data.events, [])

    def test_change_rejects_incomplete_seed_and_extra_stores_before_access(self):
        original = self.job
        with patch("p9_pospal.stores.Store.session") as access:
            for mutation in (
                lambda j: j["productSeeds"].pop(),
                lambda j: j["productSeeds"][1].update(userId="101"),
                lambda j: j["scope"].update(assignUserIds=["100", "101", "102"]),
                lambda j: j["scope"].update(operationUserId="101"),
                lambda j: j["source"]["rule"].update(timeType="1"),
                lambda j: j["source"]["items"][0].update(presetBuyPrice="100.00"),
                lambda j: j["scope"]["categoryUids"].append("999"),
                lambda j: j["productSeeds"][0].update(uid=9223372036854775801),
                lambda j: j["productSeeds"][0].update(id="323"),
                lambda j: j.update(price=12.99),
            ):
                self.job = deepcopy(original)
                mutation(self.job)
                with self.assertRaises(QueryError):
                    self.preview()
            access.assert_not_called()

    def test_bad_jobs_never_echo_data(self):
        for data in [
            '{"a":"PRIVATE-MARKER","a":2}',
            '{"private":"PRIVATE-MARKER", "v": NaN}',
            '{"PRIVATE-MARKER"',
        ]:
            self.journal.write_text(data)
            with self.assertRaises(QueryError) as error:
                prices.load_job(self.journal)
            self.assertNotIn("PRIVATE-MARKER", str(error.exception))

    def test_baseline_mismatch_and_tier_collision(self):
        original = deepcopy(self.data.products)
        for mutate in (
            lambda row: row.update(uid="99"),
            lambda row: row.update(sellPrice=15),
            lambda row: row.update(barcode="X"),
            lambda row: row["customerPrices"].append(row["customerPrices"][0]),
            lambda row: row["customerPrices"][0].update(price=22),
            lambda row: row["customerPrices"][0].update(categoryTxtUid="123"),
            lambda row: row["customerPrices"][0].pop("customerUid"),
        ):
            self.data.products = deepcopy(original)
            mutate(self.data.products[1])
            with self.assertRaises(QueryError):
                self.preview()
            self.assertEqual(self.data.events, [])

    def test_digest_binds_stock_and_price_plan(self):
        previous = self.preview().summary["planId"]
        self.data.products[1]["stock"] += 1
        changed = self.preview()
        self.assertNotEqual(previous, changed.summary["planId"])
        with self.assertRaisesRegex(QueryError, "PLAN_CHANGED"):
            prices.simulate(changed, self.data, previous)
        self.assertEqual(self.data.events, [])

    def test_noop_skips_both_actions(self):
        self.job["price"] = "16"
        self.job["scope"]["categoryUids"] = self.job["scope"]["categoryUids"][:1]
        prepared = self.preview()
        result = prices.simulate(prepared, self.data, prepared.summary["planId"])
        self.assertTrue(result["noop"])
        self.assertFalse(self.data.events)

    def test_wire_and_preservation(self):
        prepared = self.preview()
        form = parse_qs(pricing.save_form(prepared.plan))
        self.assertEqual(form["rule[assignUserIds][]"], ["101", "102"])
        self.assertEqual(json.loads(form["productDiscounts"][0])[0]["discount"], "106.25")
        before = deepcopy(self.data.products)
        stored = self.execute(prepared)
        self.assertTrue(stored["verified"])
        self.assertEqual(self.data.products[0], before[0])
        for original, updated in zip(before[1:], self.data.products[1:]):
            self.assertEqual(updated["customerPrices"][-1], original["customerPrices"][-1])
            self.assertEqual(updated["stock"], original["stock"])
            self.assertEqual(updated["buyPrice"], original["buyPrice"])
        self.assertEqual(self.journal.stat().st_mode & 0o777, 0o600)

    def test_damaged_or_unrelated_journal_blocks_save(self):
        prepared = self.preview()
        for raw in ('{"unfinished":', "null", '{"fingerprint":"another","ruleId":"42"}'):
            self.journal.write_text(raw)
            with self.assertRaisesRegex(QueryError, "RECONCILE_REQUIRED"):
                self.execute(prepared)
        self.assertEqual(self.data.events, [])

    def test_lost_save_reply_never_retries(self):
        prepared = self.preview()
        post = self.data.post

        def lost(route, fields):
            result = post(route, fields)
            if route.endswith("SaveProductPriceSchedule"):
                raise TimeoutError
            return result

        with patch.object(self.data, "post", side_effect=lost):
            with self.assertRaises(TimeoutError):
                self.execute(prepared)
            with self.assertRaisesRegex(QueryError, "RECONCILE_REQUIRED"):
                self.execute(prepared)
        self.assertEqual(self.data.events.count("save"), 1)
        self.assertFalse(self.data.events.count("execute"))

    def test_batch_timeout_requires_independent_proof(self):
        for actually_applied in (False, True):
            self.data = Demo()
            self.journal = self.journal.with_name(f"case-{actually_applied}.json")
            prepared = self.preview()
            attempts = []
            post = self.data.post

            def lost(route, fields, attempts=attempts, actually_applied=actually_applied, post=post):
                if route.endswith("BatchProductPriceSchedule"):
                    attempts.append(route)
                    if actually_applied:
                        post(route, fields)
                    raise TimeoutError
                return post(route, fields)

            with patch.object(self.data, "post", side_effect=lost):
                first, second = self.execute(prepared), self.execute(prepared)
            self.assertEqual(first["executed"], actually_applied)
            self.assertEqual(second["executed"], actually_applied)
            self.assertEqual(len(attempts), 1)
            self.assertTrue(second["readOnlyRecovery"])
            self.assertFalse(second["replayAllowed"])

    def test_duplicate_or_concurrent_change_prevents_save(self):
        prepared = self.preview()
        self.data.rule = prepared.plan["rule"]
        with self.assertRaisesRegex(QueryError, "EXISTING_OPERATION"):
            self.execute(prepared)
        self.data.rule = None
        self.data.products[1]["sellPrice"] = 18
        with self.assertRaisesRegex(QueryError, "CONCURRENT_PRICE_CHANGE"):
            self.execute(prepared)
        self.assertNotIn("save", self.data.events)

    def test_unrelated_change_fails_verification_and_recovery_is_read_only(self):
        prepared = self.preview()
        post = self.data.post

        def side_effect(route, form):
            result = post(route, form)
            if route.endswith("BatchProductPriceSchedule"):
                self.data.products[1]["stock"] += 1
            return result

        with patch.object(self.data, "post", side_effect=side_effect):
            first, second = self.execute(prepared), self.execute(prepared)
        self.assertFalse(first["verified"])
        self.assertEqual(first["mismatchedProductIds"], ["322"])
        self.assertFalse(second["executed"])
        self.assertEqual(self.data.events.count("execute"), 1)
