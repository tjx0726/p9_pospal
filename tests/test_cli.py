"""Public interface checks. Fake HTTP only, including all --web tests."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from p9_pospal.cli import main
from p9_pospal.demo import Demo
from tests import test_web

ROOT = Path(__file__).resolve().parents[1]
BASE = ["--demo", "--store", "RR", "--store", "CW"]
PLAN = [*BASE, "--issuer", "HQ", "--job", str(ROOT / "examples/price.json")]
ENV = {
    "POSPAL_URL": "https://synthetic.pospal.cn",
    "P9_POSPAL_RR_USER_ID": "100",
    "pospal_rr_username": "FAKE-OWNER",
    "pospal_rr_password": "FAKE-PASSWORD",
}


def run(*args, env=None):
    out = io.StringIO()
    err = io.StringIO()
    with patch.dict(os.environ, env or {}, clear=True), redirect_stdout(out), redirect_stderr(err):
        rc = main(list(args))
    assert (rc == 1) == (not out.getvalue())
    assert (rc == 1) == bool(err.getvalue())
    text = out.getvalue() or err.getvalue()
    assert all(s not in text for s in ("FAKE-OWNER", "FAKE-PASSWORD", "PRIVATE-MARKER", "Traceback"))
    value = json.loads(text)
    assert value["schemaVersion"] == 1 and value["liveWrites"] is False
    return rc, value


class CliTests(unittest.TestCase):
    def setUp(self):
        # Even a regression must not contact an actual host.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        private = patch("p9_pospal.stores.project_env", return_value=Path(folder.name) / ".env")
        private.start()
        self.addCleanup(private.stop)
        guard = patch("urllib.request.build_opener", side_effect=AssertionError("Offline test"))
        self.transport = guard.start()
        self.addCleanup(guard.stop)

    def test_entry_points_and_stdin(self):
        job = (ROOT / "examples/price.json").read_bytes()
        cmd = [sys.executable, "-B", "-m", "p9_pospal", "prices", "plan", *PLAN[:-1], "-"]
        result = subprocess.run(cmd, input=job, capture_output=True, cwd=ROOT, env={}, check=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), run("prices", "plan", *PLAN)[1])
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "p9-pospal"), "products", "--help"],
            capture_output=True,
            cwd=ROOT.parent,
            env={},
            check=True,
        )
        self.assertIn(b"--barcode", result.stdout)

    def test_capabilities_and_check_do_not_claim_role(self):
        rc, info = run("capabilities")
        self.assertEqual(rc, 0)
        self.assertFalse(info["roleVerified"])
        self.assertEqual(info["commands"]["prices simulate"], ["demo"])
        rc, info = run("check", *BASE, env=ENV)
        self.assertEqual(rc, 0)
        self.assertEqual(info["mode"], "demo")
        for store in info["stores"].values():
            self.assertTrue(store["identityVerified"])
            self.assertEqual(store["writePermission"], "unverified")
        self.transport.assert_not_called()

    def test_arguments_are_private_and_fail_closed(self):
        for args in (
            ["check", "--store", "CW"],
            ["check", "--demo", "--web", "--store", "RR"],
            ["products", "--demo", "--barcode", "0"],
            ["products", *BASE, "--product-id", "322"],
            ["products", *BASE, "--barcode", "0", "--keyword", "Box"],
            ["products", *BASE, "--barcode", "0", "--password=PRIVATE-MARKER"],
            ["check", "--demo", "--store", "HQ"],
            ["check", *BASE, "--store", "Bow"],
            ["prices", "simulate", "--web", *PLAN[1:], "--plan-id", "PRIVATE-MARKER"],
            ["prices", "apply", *PLAN],
            ["prices", "plan", *PLAN, "--apply"],
            ["check", "--demo", "--store", "PRIVATE-MARKER"],
        ):
            with self.subTest(args=args):
                self.assertEqual(run(*args, env=ENV)[0], 1)
        self.transport.assert_not_called()

    def test_redacted_product_lookups_and_aliases(self):
        rc, result = run(
            "products", "--store", "Bow", "--store", "Canary Wharf", "--demo", "--barcode", "000-ALIAS"
        )
        self.assertEqual(rc, 0)
        rows = [result["stores"][name]["products"][0] for name in ("RR", "CW")]
        self.assertEqual([r["id"] for r in rows], ["322", "323"])
        self.assertEqual({r["uid"] for r in rows}, {"9223372036854775801"})
        self.assertEqual(rows[1]["sellPrice"], 16)
        for key in ("userId", "customerPrices", "buyPrice", "stock", "RetailPrice"):
            self.assertNotIn(key, json.dumps(result))
        self.assertEqual(
            run("products", "--demo", "--store", "Roman Road", "--product-id", "322")[0], 0
        )
        for selector in (["--barcode", "000"], ["--disabled", "--keyword", "Box"]):
            value = run("products", *BASE, *selector)[1]
            self.assertTrue(value["complete"])
            self.assertFalse(value["stores"]["CW"]["products"])

    def test_bounded_paging_is_partial_not_absence(self):
        data = Demo()
        data.products += [dict(data.products[1], id=str(i), uid=str(i)) for i in range(1000, 1052)]
        with patch("p9_pospal.cli.Demo", return_value=data):
            rc, result = run("products", *BASE, "--keyword", "Box", "--max-pages", "1")
        self.assertEqual(rc, 2)
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["stores"]["RR"]["products"]), 50)
        self.assertTrue(result["stores"]["CW"]["complete"])

    def test_bad_web_setup_never_opens_transport(self):
        for env in (
            {},
            {**ENV, "P9_POSPAL_RR_USER_ID": ""},
            {**ENV, "POSPAL_URL": "https://x.pospal.cn.evil"},
            {**ENV, "POSPAL_URL": "http://x.pospal.cn"},
            {**ENV, "P9_POSPAL_CW_USER_ID": "100"},
        ):
            self.assertEqual(run("check", "--web", "--store", "RR", env=env)[0], 1)
        self.transport.assert_not_called()

    def test_web_identity_and_query_with_authorized_fixture(self):
        service = test_web.Service()
        with (
            patch.object(test_web, "ORIGIN", ENV["POSPAL_URL"]),
            patch("urllib.request.build_opener", return_value=service),
        ):
            rc, result = run("products", "--web", "--profile", "RR", "--barcode", "000-ALIAS", env=ENV)
        self.assertEqual(rc, 0)
        self.assertEqual(result["stores"]["RR"]["products"][0]["id"], "328")
        self.assertEqual(sum(path == "/account/SignIn" for path, *_ in service.calls), 1)
        self.assertFalse(any("Save" in path or "Batch" in path for path, *_ in service.calls))

    def test_wrong_web_store_and_partial_access(self):
        config = {
            **ENV,
            "P9_POSPAL_CW_USER_ID": "102",
            "pospal_cw_username": "FAKE-OWNER",
            "pospal_cw_password": "FAKE-PASSWORD",
        }
        first, second = test_web.Service(), test_web.Service()
        with (
            patch.object(test_web, "ORIGIN", ENV["POSPAL_URL"]),
            patch("urllib.request.build_opener", side_effect=[first, second]),
        ):
            rc, result = run(
                "products", "--web", "--profile", "direct", *BASE[1:], "--keyword", "Box", env=config
            )
        self.assertEqual(rc, 2)
        self.assertTrue(result["stores"]["RR"]["complete"])
        self.assertEqual(result["stores"]["CW"]["error"], "STORE_MISMATCH")
        self.assertFalse(any("/Product/" in path for path, *_ in second.calls))

    def test_unconfigured_or_employee_mode_and_invalid_price_fail_safely(self):
        for env in (
            {**ENV, "pospal_rr_password": ""},
            {**ENV, "POSPAL_LOGIN_MODE": "staff"},
            {**ENV, "staff_id": "FAKE", "staff_password": "PRIVATE-MARKER"},
            {**ENV, "POSPAL_CREDENTIALS_FILE": str(ROOT / "examples" / "price.json")},
        ):
            self.assertEqual(run("products", "--store", "RR", "--web", "--barcode", "x", env=env)[0], 1)
        for amount in ("-1", "1.234", "1E+6", "NaN", "1000000"):
            self.assertEqual(
                run(
                    "prices",
                    "impact",
                    "--web",
                    "--store",
                    "RR",
                    "--barcode",
                    "A",
                    "--to",
                    amount,
                    env=ENV,
                )[0],
                1,
            )
        self.transport.assert_not_called()

    def test_web_rejects_schema_drift_without_exposing_nested_fields(self):
        for payload in (
            {"name": {"hidden": "PRIVATE-MARKER"}},
            {"sellPrice": ["PRIVATE-MARKER"]},
            {"enable": 0},
        ):
            service = test_web.Service({"productFields": payload})
            with (
                patch.object(test_web, "ORIGIN", ENV["POSPAL_URL"]),
                patch("urllib.request.build_opener", return_value=service),
            ):
                rc, result = run("products", "--web", "--profile", "RR", "--keyword", "Box", env=ENV)
            self.assertEqual(rc, 1)
            self.assertIn(
                result["stores"]["RR"]["error"], ["PRODUCT_CONTRACT", "PRODUCT_SEARCH_CHANGED"]
            )

    def test_price_plan_hash_and_simulation(self):
        rc, result = run("prices", "plan", *PLAN)
        self.assertEqual(rc, 0)
        self.assertEqual((result["checkedRecords"], result["changedFields"]), (2, 8))
        self.assertFalse(result["applied"])
        for key in ("userId", "remark", "oldBuyPrice", "oldStock", "operationKey", "customerUid"):
            self.assertNotIn(key, json.dumps(result))
        self.assertEqual(
            run("prices", "simulate", *PLAN, "--plan-id", "bad")[1]["error"], "PLAN_CHANGED"
        )
        rc, outcome = run("prices", "simulate", *PLAN, "--plan-id", result["planId"])
        self.assertEqual(rc, 0)
        self.assertTrue(outcome["readOnlyRecoveryVerified"])
        self.assertEqual(outcome["simulatedResult"]["checkedRecords"], 3)
        self.assertEqual(outcome["audit"].count("save"), 1)
        self.assertEqual(outcome["audit"].count("execute"), 1)
        self.assertFalse(outcome["applied"])
        self.transport.assert_not_called()
