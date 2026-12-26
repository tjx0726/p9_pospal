"""Local credential resolution and staff identity. No production bindings or HTTP."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from p9_pospal.skill import web
from p9_pospal.stores import bindings
from tests.test_cli import run
from tests.test_web import ORIGIN, Response, Service

SETTINGS = """POSPAL_URL=https://synthetic.pospal.cn
POSPAL_LONDON_USER_ID=100
POSPAL_LONDON_ACCOUNT=FAKE-OWNER
POSPAL_LONDON_PASSWORD="owner=a:b#c"
POSPAL_CW_USER_ID=101
POSPAL_CW_ACCOUNT=FAKE-CW
POSPAL_CW_STAFF_ID=0019
POSPAL_CW_STAFF_PASSWORD="FAKE=staff:#密"
POSPAL_RR_USER_ID=102
POSPAL_RR_ACCOUNT=FAKE-RR
POSPAL_RR_LOGIN_MODE=staff
POSPAL_RR_PASSWORD=FAKE-owner
POSPAL_RR_STAFF_ID=0015
POSPAL_RR_STAFF_PASSWORD=FAKE-staff
"""


class StaffService(Service):
    def __init__(self, mismatch=False, refusal=False):
        super().__init__()
        self.mismatch = mismatch
        self.refusal = refusal

    def open(self, request, timeout):
        if "/account/SignIn" in request.full_url:
            from urllib.parse import parse_qs

            form = parse_qs(request.data.decode(), keep_blank_values=True)
            self.calls.append(("staff", request.method, form))
            self.signed_in = True
            return Response(request.full_url, {"successed": not self.refusal, "msg": "/Home"})
        if request.full_url.endswith("/Home"):
            identifier = "OTHER" if self.mismatch else "0019"
            return Response(
                request.full_url,
                '<script id="_pospal_track_sdk" userId="101"></script>'
                f'<div class="store yb-menu-storeAccount_header_title">FAKE-CW:{identifier}</div>',
            )
        if request.full_url.endswith("/Setting/Info"):
            return Response(request.full_url, "<script>var userId = '101';</script>")
        return super().open(request, timeout)


class AccountTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.local = Path(temp.name) / ".env"
        self.local.write_text("\ufeff" + SETTINGS, encoding="utf-8")
        for guard in (
            patch("p9_pospal.stores.project_env", return_value=self.local),
            patch.dict(os.environ, {}, clear=True),
            patch("urllib.request.build_opener", side_effect=AssertionError("Offline test")),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    def test_template_has_no_values_and_no_fourth_account(self):
        template = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
        fields = dict(
            line.split("=", 1) for line in template.splitlines() if line and not line.startswith("#")
        )
        self.assertFalse(any(fields.values()))
        self.assertEqual(
            set(fields),
            {"POSPAL_URL"}
            | {
                f"POSPAL_{alias}_{key}"
                for alias in ("LONDON", "CW", "RR")
                for key in (
                    "URL",
                    "USER_ID",
                    "ACCOUNT",
                    "PASSWORD",
                    "STAFF_ID",
                    "STAFF_PASSWORD",
                    "LOGIN_MODE",
                )
            },
        )

    def test_scoped_resolver_and_overrides(self):
        stores = bindings(["London", "CW", "RR"], None)
        self.assertNotIn("FAKE", repr(stores))
        self.assertEqual(
            stores["London"].credentials(),
            {"mode": "owner", "account": "FAKE-OWNER", "password": "owner=a:b#c"},
        )
        self.assertEqual(
            stores["CW"].credentials(),
            {"mode": "staff", "account": "FAKE-CW", "staff_id": "0019", "password": "FAKE=staff:#密"},
        )
        self.assertEqual(stores["RR"].credentials()["password"], "FAKE-staff")
        self.assertEqual(bindings(["RR"], None, "owner")["RR"].credentials()["password"], "FAKE-owner")
        with patch.dict(
            os.environ,
            {"POSPAL_CW_STAFF_PASSWORD": "replacement", "POSPAL_RR_URL": "https://other.pospal.cn"},
        ):
            current = bindings(["CW", "RR"], None)
            self.assertEqual(current["CW"].credentials()["password"], "replacement")
            self.assertEqual(current["RR"].origin, "https://other.pospal.cn")
            self.assertNotEqual(current["CW"].origin, current["RR"].origin)

    def test_missing_ambiguous_and_conflicting_modes_stop(self):
        for value, code in (
            (SETTINGS.replace("POSPAL_RR_LOGIN_MODE=staff", ""), "LOGIN_MODE_REQUIRED"),
            (SETTINGS.replace("POSPAL_RR_STAFF_PASSWORD=FAKE-staff", ""), "STAFF_SETUP_REQUIRED"),
            (SETTINGS + "POSPAL_RR_ACCOUNT=FAKE-OWNER\n", "CREDENTIAL_CONFLICT"),
            (
                SETTINGS.replace("POSPAL_RR_STAFF_ID=0015", "POSPAL_RR_STAFF_ID="),
                "STAFF_SETUP_REQUIRED",
            ),
            (
                SETTINGS.replace("POSPAL_RR_LOGIN_MODE=staff", "POSPAL_RR_LOGIN_MODE=wrong"),
                "LOGIN_MODE",
            ),
        ):
            self.local.write_text(value, encoding="utf-8")
            with self.assertRaisesRegex(web.QueryError, code):
                bindings(["RR"], None)["RR"].credentials()

    def test_identity_not_mixed_when_environment_changes_employee(self):
        with (
            patch.dict(os.environ, {"POSPAL_CW_STAFF_ID": "0020"}),
            self.assertRaisesRegex(web.QueryError, "CREDENTIAL_CONFLICT"),
        ):
            bindings(["CW"], None)["CW"].credentials()
        with (
            patch.dict(os.environ, {"POSPAL_RR_ACCOUNT": "FAKE-CW"}),
            self.assertRaisesRegex(web.QueryError, "CREDENTIAL_CONFLICT"),
        ):
            bindings(["RR"], None)["RR"].credentials()

    def test_only_the_requested_secret_and_principal_are_used(self):
        self.local.write_text(SETTINGS + "POSPAL_RR_PASSWORD=UNUSED\n", encoding="utf-8")
        self.assertEqual(bindings(["RR"], None)["RR"].credentials()["mode"], "staff")
        with self.assertRaisesRegex(web.QueryError, "CREDENTIAL_CONFLICT"):
            bindings(["RR"], None, "owner")["RR"].credentials()
        for alias, mode, error in (
            ("London", "staff", "STAFF_SETUP_REQUIRED"),
            ("CW", "owner", "QUERY_SETUP_REQUIRED"),
        ):
            rc, result = run(
                "check", "--web", "--profile", alias, "--store", alias, "--login-mode", mode
            )
            self.assertEqual(rc, 1)
            self.assertEqual(result["stores"][alias]["error"], error)

    def test_local_template_supports_two_independent_sessions_in_one_command(self):
        template = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
        filled = dict(line.split("=", 1) for line in SETTINGS.splitlines())
        filled["POSPAL_LONDON_PASSWORD"] = "FAKE-PASSWORD"
        for key, value in filled.items():
            template = template.replace(key + "=\n", key + "=" + value + "\n")
        self.local.write_text(template, encoding="utf-8")
        london, cw = Service(), StaffService()
        with (
            patch("tests.test_web.ORIGIN", "https://synthetic.pospal.cn"),
            patch("urllib.request.build_opener", side_effect=[london, cw]),
        ):
            rc, result = run(
                "check", "--web", "--profile", "direct", "--store", "London", "--store", "cw"
            )
        self.assertEqual(rc, 0)
        self.assertEqual(list(result["stores"]), ["London", "CW"])
        self.assertTrue(result["complete"])
        self.assertFalse(any("employeeSignin" in form for _, _, form in london.calls))
        self.assertEqual(sum(method == "staff" for method, *_ in cw.calls), 1)
        self.assertNotIn("FAKE", str(result))

    def test_broken_symlink_and_duplicate_mapping_fail_before_login(self):
        self.local.write_text(SETTINGS.replace("POSPAL_CW_USER_ID=101", "POSPAL_CW_USER_ID=100"))
        rc, result = run("check", "--web", "--store", "London")
        self.assertEqual((rc, result["error"]), (1, "DUPLICATE_STORE_MAPPING"))
        link = self.local.parent / "broken.env"
        link.symlink_to(self.local.parent / "missing")
        with patch("p9_pospal.stores.project_env", return_value=link):
            rc, result = run("check", "--web", "--store", "RR")
        self.assertEqual((rc, result["error"]), (1, "ACCESS_SOURCE"))

    def test_demo_does_not_read_local_file(self):
        with patch("p9_pospal.stores.read_env", side_effect=AssertionError):
            rc, result = run("check", "--demo", "--store", "london", "--store", "CW", "--store", "RR")
        self.assertEqual(rc, 0)
        self.assertEqual(list(result["stores"]), ["London", "CW", "RR"])

    def test_web_staff_form_and_no_owner_fallback(self):
        for mismatch, refused in ((False, False), (True, False), (False, True)):
            service = StaffService(mismatch, refused)
            with (
                patch("tests.test_web.ORIGIN", "https://synthetic.pospal.cn"),
                patch("urllib.request.build_opener", return_value=service),
            ):
                rc, result = run(
                    "check", "--web", "--profile", "CW", "--store", "cw", "--login-mode", "staff"
                )
            self.assertEqual(rc, int(mismatch or refused))
            self.assertNotIn("0019", str(result))
            staff_calls = [fields for method, _, fields in service.calls if method == "staff"]
            self.assertEqual(len(staff_calls), 1)
            self.assertEqual(staff_calls[0]["userName"], ["FAKE-CW:0019"])
            self.assertEqual(staff_calls[0]["password"], ["FAKE=staff:#密"])
            self.assertEqual(staff_calls[0]["employeeSignin"], ["true"])
            if mismatch or refused:
                self.assertIn(
                    result["stores"]["CW"]["error"], ["STAFF_IDENTITY_MISMATCH", "BUSINESS_REJECTED"]
                )

    def test_direct_employee_login_needs_complete_staff_block(self):
        service = StaffService()
        with self.assertRaisesRegex(web.QueryError, "STAFF_SETUP_REQUIRED"):
            web.Session(ORIGIN, "101", service).login(
                {"account": "FAKE-CW", "mode": "staff", "password": "FAKE"}
            )
        self.assertFalse(service.calls)

    def test_local_file_never_executes_commands(self):
        target = self.local.parent / "marker"
        self.local.write_text(SETTINGS.replace("FAKE-owner", f"$(touch {target})"), encoding="utf-8")
        self.assertEqual(
            bindings(["RR"], None, "owner")["RR"].credentials()["password"], f"$(touch {target})"
        )
        self.assertFalse(target.exists())
