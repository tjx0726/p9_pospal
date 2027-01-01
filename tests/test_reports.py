"""Offline synthetic data only, including the fake login and selector."""

import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from p9_pospal import cli, profiles, routes
from p9_pospal.demo import Demo, DemoReads, Response
from p9_pospal.demo_reports import reply, table
from p9_pospal.skill import web
from p9_pospal.tables import Table
from tests.test_cli import BASE, run


@contextmanager
def change_reply(fn):
    def altered(path, form, actor, demo):
        return fn(path, form, reply(path, form, actor, demo))

    with patch("p9_pospal.demo_reports.reply", side_effect=altered):
        yield


class ReadTests(unittest.TestCase):
    def setUp(self):
        no_network = patch("urllib.request.build_opener", side_effect=AssertionError("offline only"))
        self.guard = no_network.start()
        self.addCleanup(no_network.stop)

    def test_every_advertised_query_runs_without_files_or_network(self):
        with patch("p9_pospal.stores.read_env", side_effect=AssertionError("opened env")):
            for cmd in cli.QUERIES:
                with self.subTest(cmd=cmd):
                    args = cmd.split() + BASE
                    if cmd in ("status", "account"):
                        args += ["--profile", "direct"]
                    if cmd in ("products", "stock", "stock-history"):
                        args += ["--barcode", "000-ALIAS"]
                    code, result = run(*args)
                    self.assertEqual(code, 0, result)
                    self.assertEqual(result["mode"], "demo")
                    self.assertEqual(list(result["stores"]), ["RR", "CW"])
                    self.assertTrue(result["complete"])
        self.guard.assert_not_called()

    def test_sales_remarks_keep_ticket_and_item_separate(self):
        for kind in ("tickets", "lines"):
            with self.subTest(kind=kind):
                code, result = run("sales", kind, *BASE)
                self.assertEqual(code, 0, result)
                rr, cw = (result["stores"][store]["rows"][0] for store in ("RR", "CW"))
                field, expected = ("ticketRemark", "eBay") if kind == "tickets" else ("itemRemark", "A & B")
                self.assertEqual(rr[field], expected)
                self.assertEqual(cw[field], "")

    def test_ticket_remarks_require_matching_receipt(self):
        def mismatch(path, form, data):
            if path == routes.PAGES["tickets"][1]:
                data["contentView"] = data["contentView"].replace("sn_000-RR", "sn_000-CW")
            return data

        with change_reply(mismatch):
            code, result = run("sales", "tickets", *BASE)
        self.assertEqual(code, 2)
        self.assertEqual(result["stores"]["RR"]["error"], "TICKET_REMARK_MISMATCH")
        self.assertTrue(result["stores"]["CW"]["complete"])

    def test_missing_item_remark_column_is_unknown(self):
        def missing(path, form, data):
            if path == routes.PAGES["lines"][1]:
                data["contentView"] = data["contentView"].replace("TicketItemRemark", "Other")
            return data

        with change_reply(missing):
            code, result = run("sales", "lines", *BASE)
        self.assertEqual(code, 0)
        self.assertIsNone(result["stores"]["RR"]["rows"][0]["itemRemark"])

    def test_store_binding_and_profile_precedence(self):
        code, result = run("sales", "tickets", *BASE)
        self.assertEqual((code, result["profile"]), (0, "London"))
        self.assertEqual(
            [s["rows"][0]["number"] for s in result["stores"].values()], ["000-RR", "000-CW"]
        )
        for args in (
            ["--profile", "CW", "sales", "tickets"],
            ["sales", "--profile", "CW", "tickets"],
            ["sales", "tickets", "--profile", "CW"],
        ):
            code, result = run(*args, "--demo", env={"P9_POSPAL_PROFILE": "RR"})
            self.assertEqual(code, 0)
            self.assertEqual(list(result["stores"]), ["CW"])
        for args in (
            ["--profile", "CW", "check", "--store", "RR"],
            ["--profile", "CW", "check", "--profile", "RR"],
            ["check", "--profile", "missing", "--store", "CW"],
            ["check", "--profile", "London"],
            ["status", "--store", "RR"],
            ["logs", "--source", "client", "--store", "CW"],
            ["members", "--store", "CW", "--identify"],
        ):
            self.assertEqual(run(*args, "--demo")[0], 1)

    def test_named_profile_pins_mode_and_branch(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td, "test.ini")
            path.write_text("[report]\nlogin=London\nstore=RR\nlogin_mode=staff\n")
            with patch.dict(
                os.environ,
                {"P9_POSPAL_CONFIG_FILE": str(path), "P9_POSPAL_PROFILE": "report"},
                clear=True,
            ):
                p = cli.parser()
                self.assertEqual(
                    profiles.resolve(p.parse_args(["check", "--web"])),
                    profiles.Profile("report", "London", ("RR",), "staff"),
                )
                self.assertEqual(
                    profiles.resolve(p.parse_args(["check", "--web", "--profile", "CW"])).login, "CW"
                )
                for bad in (["--store", "CW"], ["--login-mode", "owner"]):
                    with self.assertRaises(web.QueryError):
                        profiles.resolve(p.parse_args(["check", "--web", *bad]))
                path.write_text("[report]\nlogin=London\npassword=PRIVATE-MARKER\n")
                with self.assertRaisesRegex(web.QueryError, "PROFILE_CONFIG"):
                    profiles.resolve(p.parse_args(["check", "--web"]))

    def test_real_web_form_uses_one_parent_login_and_rechecks_both_targets(self):
        env = {
            "POSPAL_URL": "https://synthetic.pospal.cn",
            "POSPAL_LONDON_ACCOUNT": "FAKE-OWNER",
            "POSPAL_LONDON_PASSWORD": "FAKE-PASSWORD",
            "POSPAL_LONDON_USER_ID": "100",
            "POSPAL_CW_USER_ID": "102",
            "POSPAL_RR_USER_ID": "101",
        }
        calls = []

        class Service(DemoReads):
            def open(self, request, timeout):
                from urllib.parse import parse_qs, urlsplit

                path = urlsplit(request.full_url).path
                calls.append(path)
                if path == "/account/SignIn":
                    return Response(request.full_url, {"successed": True, "msg": "/Home"})
                if path in ("/account/signin", "/Home"):
                    return Response(request.full_url, "<html></html>")
                if path == routes.SELECTOR:
                    return Response(
                        request.full_url,
                        {
                            "successed": True,
                            "stores": [
                                {"id": "100", "account": "FAKE-OWNER", "isParent": 1},
                                {"id": "101", "account": "RR", "isParent": 0},
                                {"id": "102", "account": "CW", "isParent": 0},
                            ],
                        },
                    )
                if path in routes.PAGES["tickets"]:
                    fields = parse_qs(request.data.decode())
                    assert len(fields["userIds[]"]) == 1 and "userIds" not in fields
                return super().open(request, timeout)

        demo = Demo()
        demo.origin = env["POSPAL_URL"]
        with (
            patch("p9_pospal.stores.read_env", return_value=""),
            patch("urllib.request.build_opener", side_effect=lambda *a: Service("100", demo)) as opened,
        ):
            code, result = run("sales", "tickets", "--web", "--store", "CW", "--store", "RR", env=env)
        self.assertEqual((code, result["profile"]), (0, "London"))
        self.assertEqual(calls.count("/account/SignIn"), 1)
        self.assertEqual(calls.count(routes.SELECTOR), 4)
        self.assertEqual(opened.call_count, 3)
        calls.clear()
        with (
            patch("p9_pospal.stores.read_env", return_value="POSPAL_CW_ACCOUNT=RR\n"),
            patch("urllib.request.build_opener", side_effect=lambda *a: Service("100", demo)),
        ):
            rc, result = run("sales", "tickets", "--web", "--store", "CW", env=env)
        self.assertEqual(rc, 1)
        self.assertEqual(result["stores"]["CW"]["error"], "STORE_MAPPING_MISMATCH")
        self.assertNotIn(routes.PAGES["tickets"][0], calls)

    def test_no_branch_credentials_or_second_login_when_parent_refuses(self):
        env = {
            "POSPAL_LONDON_URL": "https://synthetic.pospal.cn",
            "POSPAL_LONDON_ACCOUNT": "FAKE-OWNER",
            "POSPAL_LONDON_PASSWORD": "FAKE-PASSWORD",
            "POSPAL_LONDON_USER_ID": "100",
            "POSPAL_CW_USER_ID": "102",
            "POSPAL_RR_USER_ID": "101",
        }
        with (
            patch("p9_pospal.stores.read_env", return_value=""),
            patch("urllib.request.build_opener", return_value=object()),
            patch.object(
                web.Session, "login", side_effect=web.QueryError("BUSINESS_REJECTED")
            ) as login,
        ):
            rc, result = run("check", "--web", "--store", "CW", "--store", "RR", env=env)
        self.assertEqual(rc, 1)
        self.assertEqual([v["error"] for v in result["stores"].values()], ["BUSINESS_REJECTED"] * 2)
        self.assertEqual(login.call_count, 1)

    def test_scoped_connections_do_not_share_cookie_changes(self):
        from http.cookiejar import Cookie

        with patch("urllib.request.build_opener", return_value=object()):
            parent = web.Session("https://synthetic.pospal.cn", "100")
            cookie = Cookie(
                0,
                "demo",
                "synthetic",
                None,
                False,
                "synthetic.pospal.cn",
                False,
                False,
                "/",
                True,
                True,
                None,
                True,
                None,
                None,
                {},
            )
            parent.jar.set_cookie(cookie)
            cw, rr = (parent.scoped_reader(target) for target in ("102", "101"))
            self.assertNotEqual(cw.user_id, rr.user_id)
            self.assertEqual(cw.login_id, rr.login_id)
            self.assertIsNot(cw.transport, rr.transport)
            next(iter(cw.jar)).value = "changed"
            self.assertEqual(next(iter(rr.jar)).value, "synthetic")
            cw.close()
            self.assertEqual(len(parent.jar), 1)
            self.assertEqual(len(rr.jar), 1)
            parent.close()
            rr.close()

    def test_parent_selector_change_discards_result_without_retry(self):
        original = DemoReads.open
        seen = []

        def altered(self, request, timeout):
            if request.full_url.endswith(routes.SELECTOR):
                seen.append(1)
                if len(seen) == 2:
                    return Response(
                        request.full_url,
                        {
                            "successed": True,
                            "stores": [{"id": "100", "account": "London", "isParent": 1}],
                        },
                    )
            return original(self, request, timeout)

        with patch.object(DemoReads, "open", altered):
            code, result = run("sales", "summary", *BASE)
        self.assertEqual(code, 2)
        self.assertEqual(result["stores"]["RR"], {"complete": False, "error": "STORE_SCOPE_CHANGED"})
        self.assertTrue(result["stores"]["CW"]["complete"])

    def test_mixed_branch_rows_are_never_relabelled(self):
        for kind in (
            "tickets",
            "lines",
            "purchases",
            "members",
            "recharges",
            "flows",
            "movements",
            "logs",
        ):

            def swap(path, form, data, kind=kind):
                if path == routes.PAGES[kind][1]:
                    data["contentView"] = data["contentView"].replace(">RR<", ">CW<")
                return data

            with self.subTest(kind=kind), change_reply(swap):
                prefix = ["sales"] if kind in ("tickets", "lines") else []
                rc, result = run(*prefix, kind, *BASE)
                self.assertEqual(rc, 2, result)
                self.assertEqual(result["stores"]["RR"]["error"], "ROW_STORE_MISMATCH")
                self.assertTrue(result["stores"]["CW"]["complete"])

    def test_missing_row_or_wrong_summary_is_not_zero(self):
        def empty(path, form, data):
            if path == routes.PAGES["tickets"][0]:
                data["totalRecord"] = 0
            if path == routes.PAGES["tickets"][1]:
                data["contentView"] = "<tr><th>流水号</th></tr>"
            return data

        with change_reply(empty):
            rc, result = run("sales", "tickets", *BASE)
            self.assertEqual(rc, 1)
            self.assertEqual(result["stores"]["RR"]["error"], "TICKET_COUNT_CONFLICT")

        def missing(path, form, data):
            if path == routes.SALES:
                data["view"] = "<tr><td>0</td></tr>"
            return data

        with change_reply(missing):
            self.assertEqual(run("sales", "summary", *BASE)[0], 1)

    def test_inventory_reads_category_from_each_store_report(self):
        def categories(path, form, data):
            if path == routes.PAGES["inventory"][1] and form["mulUserIds"] == f"[{Demo.ids['CW']}]":
                data["contentView"] = data["contentView"].replace(
                    "<td>Demo</td>", "<td>卡牌 &amp; 桌游</td>"
                )
            return data

        with change_reply(categories):
            rc, result = run("inventory", *BASE)
        self.assertEqual(rc, 0)
        rr, cw = (result["stores"][store]["rows"][0] for store in ("RR", "CW"))
        self.assertEqual((rr["categoryName"], rr["stock"]), ("Demo", "2"))
        self.assertEqual((cw["categoryName"], cw["stock"]), ("卡牌 & 桌游", "4"))

    def test_inventory_category_is_optional_but_must_be_unambiguous(self):
        def query(old, new):
            def adjust(path, form, data):
                if path == routes.PAGES["inventory"][1]:
                    data["contentView"] = data["contentView"].replace(old, new)
                return data

            with change_reply(adjust):
                return run("inventory", "--demo", "--store", "RR")

        for old, new in (
            ('data="categoryName"', 'data="unknown"'),
            ("<td>Demo</td>", "<td>  </td>"),
        ):
            with self.subTest(old=old):
                rc, result = query(old, new)
                self.assertEqual(rc, 0)
                row = result["stores"]["RR"]["rows"][0]
                self.assertIsNone(row["categoryName"])
                self.assertEqual(row["stock"], "2")

        rc, result = query('data="supplierName"', 'data="categoryName"')
        self.assertEqual(rc, 1)
        self.assertEqual(result["stores"]["RR"]["error"], "REPORT_FIELD")

    def test_exact_barcode_includes_disabled_and_preserves_scope(self):
        data = Demo()
        data.products[1].update(enable=0, stock=0)
        with patch("p9_pospal.cli.Demo", return_value=data):
            for kind in ("stock", "products", "stock-history"):
                rc, result = run(kind, *BASE, "--barcode", "000-ALIAS")
                self.assertEqual(rc, 0, result)
                rr = result["stores"]["RR"]
                if kind == "stock-history":
                    self.assertEqual(rr["product"]["barcode"], "000-BOX")
                else:
                    self.assertEqual(rr["products"][0]["enable"], 0)
                    self.assertEqual(result["stores"]["CW"]["products"][0]["enable"], 1)
            _, result = run("stock", *BASE, "--barcode", "000-BOX", "--disabled")
            self.assertFalse(result["stores"]["CW"]["products"])
            self.assertEqual(result["stores"]["RR"]["products"][0]["stock"], 0)
            _, result = run("stock", *BASE, "--keyword", "Box")
            self.assertFalse(result["stores"]["RR"]["products"])

    def test_blank_stock_unit_needs_positive_evidence(self):
        data = Demo()
        p = data.products[1]
        with patch("p9_pospal.cli.Demo", return_value=data):

            def details():
                rc, result = run("stock", "--demo", "--store", "RR", "--barcode", "000-BOX")
                self.assertEqual(rc, 0)
                product = result["stores"]["RR"]["products"][0]
                self.assertNotIn("buyPrice", product)
                return product["unitDetails"]

            self.assertTrue(details()["blankMeansOneItem"])
            p.update(isEnableVirtualStock=True)
            self.assertFalse(details()["blankMeansOneItem"])
            p.update(isEnableVirtualStock=False, StockProductUid="22")
            self.assertFalse(details()["ordinarySingleUnit"])
            del p["StockProductUid"]
            self.assertIsNone(details()["ordinarySingleUnit"])
            self.assertFalse(details()["blankMeansOneItem"])

    def test_zero_missing_and_concealed_stock_are_distinct(self):
        data = Demo()
        data.products[1].update(enable=0, stock=6)
        data.products[2].update(enable=1, stock=0)
        with patch("p9_pospal.cli.Demo", return_value=data):
            rc, result = run("stock", *BASE, "--barcode", "000-ALIAS")
            self.assertEqual(rc, 0)
            rr, cw = (result["stores"][k]["products"][0] for k in ("RR", "CW"))
            self.assertEqual((cw["stock"], cw["enable"], cw["stockSource"]), (0, 1, "detail"))
            self.assertEqual((rr["stock"], rr["enable"], rr["stockSource"]), (6, 0, "productSettings"))
            self.assertTrue(rr["stockConcealed"])
            self.assertEqual(rr["reportedStock"], 0)
            rc, result = run("stock", *BASE, "--barcode", "000-MISSING")
            self.assertEqual(rc, 0)
            for branch in result["stores"].values():
                self.assertEqual(branch["lookup"], "no_match")
                self.assertEqual(branch["products"], [])
            data.products[1]["stock"] = None
            rc, result = run("stock", *BASE, "--barcode", "000-BOX")
            self.assertEqual(rc, 2)
            branch = result["stores"]["RR"]
            self.assertEqual(branch["lookup"], "incomplete")
            self.assertFalse(branch["complete"])
            self.assertIsNone(branch["products"][0]["stock"])
            self.assertEqual(result["stores"]["CW"]["products"][0]["stock"], 0)

    def test_case_links_and_units_are_scoped_and_projected(self):
        from p9_pospal.units import unit_details

        p = Demo().products[1]
        p.update(
            baseUnitName="Pack",
            productUnitExchangeList=[
                {
                    "productUnitUid": 7,
                    "productUnitName": "Pack",
                    "isBase": 1,
                    "unitQuantity": 1,
                    "baseUnitQuantity": 1,
                },
                {
                    "productUnitUid": 8,
                    "productUnitName": "Case",
                    "isBase": 0,
                    "unitQuantity": 1,
                    "baseUnitQuantity": 8,
                },
            ],
        )
        link = {
            "userId": p["userId"],
            "caseProductUid": "35",
            "caseItemProductUid": p["uid"],
            "caseItemProductQuantity": 8,
            "private": "hidden",
        }
        detail = {"product": p, "caseproductItems": [link]}
        evidence = unit_details(detail)
        self.assertTrue(evidence["isCaseItem"])
        self.assertEqual(
            evidence["caseLinks"], [{"caseUid": "35", "itemUid": p["uid"], "itemsPerCase": "8"}]
        )
        self.assertEqual(evidence["exchanges"][1]["baseUnitQuantity"], "8")
        self.assertFalse(evidence["ordinarySingleUnit"])
        link["userId"] = "999"
        with self.assertRaisesRegex(web.QueryError, "STOCK_CASE_SCOPE"):
            unit_details(detail)

    def test_branch_timeout_preserves_other_stock_in_either_order(self):
        original = web.Session.search

        def search(session, *args):
            if session.user_id == Demo.ids["RR"]:
                raise web.QueryError("TRANSPORT_TIMEOUT", "product_summary")
            return original(session, *args)

        with patch.object(web.Session, "search", search):
            for first, second in (("CW", "RR"), ("RR", "CW")):
                rc, result = run(
                    "stock", "--demo", "--store", first, "--store", second, "--barcode", "000-BOX"
                )
                self.assertEqual(rc, 2)
                self.assertFalse(result["complete"])
                self.assertEqual(result["stores"]["CW"]["products"][0]["stock"], 4)
                self.assertEqual(
                    result["stores"]["RR"],
                    {
                        "complete": False,
                        "error": "TRANSPORT_TIMEOUT",
                        "stage": "product_summary",
                    },
                )

    def test_shared_identity_timeout_redacted_and_never_retried(self):
        with patch.object(DemoReads, "open", side_effect=TimeoutError("PRIVATE-MARKER")) as opened:
            rc, result = run("stock", *BASE, "--barcode", "000-BOX")
        self.assertEqual(rc, 1)
        opened.assert_called_once()
        for store in result["stores"].values():
            self.assertEqual(
                store,
                {
                    "complete": False,
                    "error": "TRANSPORT_TIMEOUT",
                    "stage": "shared_identity",
                },
            )

    def test_stock_exact_match_history_and_ids(self):
        rc, result = run("stock", *BASE, "--barcode", "000-ALIAS")
        self.assertEqual(rc, 0)
        self.assertEqual({s["products"][0]["stock"] for s in result["stores"].values()}, {2, 4})
        rc, result = run("stock-history", *BASE, "--barcode", "000-ALIAS", "--date", "2026-01-02")
        self.assertEqual(rc, 0)
        for entry in result["stores"].values():
            self.assertEqual(entry["product"]["barcode"], "000-BOX")
            self.assertEqual(entry["rows"][0]["datetime"], "2026.01.02 00:00")
        self.assertEqual(run("stock-history", *BASE, "--barcode", "000")[0], 1)
        data = Demo()
        for p in data.products:
            p["noStock"] = 1
        with patch("p9_pospal.cli.Demo", return_value=data):
            rc, result = run("stock-history", *BASE, "--barcode", "000-BOX")
        self.assertEqual(result["stores"]["CW"]["error"], "STOCK_NOT_TRACKED")

    def test_window_rejections_before_network(self):
        for dates in (
            ["--date", "not-a-date"],
            ["--from", "2026-01-20"],
            ["--to", "2026-01-20"],
            ["--from", "2026-02-01", "--to", "2026-01-01"],
            ["--max-pages", "0"],
            ["--page-size", "-1"],
            ["--period", "month", "--to", "2026-01-20"],
        ):
            self.assertEqual(run("sales", "lines", *BASE, *dates)[0], 1)

    def test_pagination_does_not_rank_partial_or_duplicate_data(self):
        rc, result = run("sales", "ranking", *BASE, "--max-pages", "1", "--page-size", "1")
        self.assertEqual(rc, 2)
        for entry in result["stores"].values():
            self.assertNotIn("rank", entry["rows"][0])
            self.assertIsNone(entry["totalRecord"])

        def repeat(path, form, data):
            if path == routes.RANKING:
                data["contentView"] = table(
                    {
                        "barcode": "001",
                        "商品名称": "Demo",
                        "totoalProductNum": "2",
                        "totalAmount": "4",
                        "stock": "0",
                    },
                    'data="9007199254740993"',
                )
            return data

        with change_reply(repeat):
            rc, result = run("sales", "ranking", *BASE, "--page-size", "1")
        self.assertEqual(rc, 1)
        self.assertEqual(result["stores"]["CW"]["error"], "DUPLICATE_RECORD")

    def test_assigned_branch_filter_and_membership_minimisation(self):
        def assignment(path, form, data):
            if path == routes.ASSIGNMENT:
                data["list"] = ["CW"]
            return data

        with change_reply(assignment):
            rc, result = run("prices", "list", *BASE)
        self.assertEqual(rc, 0)
        self.assertFalse(result["stores"]["RR"]["rows"])
        self.assertTrue(result["stores"]["CW"]["rows"])
        row = run("members", *BASE)[1]["stores"]["CW"]["rows"][0]
        self.assertNotIn("number", row)
        self.assertEqual(row["id"], "9007199254740999")
        self.assertEqual(
            run("members", *BASE, "--identify", "--keyword", "0001")[1]["stores"]["CW"]["rows"][0][
                "number"
            ],
            "0001",
        )

    def test_recharge_filter_uses_displayed_method(self):
        self.assertEqual(run("recharges", *BASE, "--payment", "Cash")[1]["stores"]["CW"]["rows"], [])
        self.assertEqual(
            len(run("recharges", *BASE, "--payment", "Card")[1]["stores"]["RR"]["rows"]), 1
        )

    def test_route_allowlist_and_malformed_tables(self):
        self.assertTrue(
            all("/Load" in route or "/Find" in route or "/Get" in route for route in routes.READS)
        )
        self.assertFalse(
            {"Save", "Batch", "Delete", "Update", "Modify"}
            & {word for route in routes.READS for word in route.split("/")}
        )
        with self.assertRaises(web.QueryError):
            Table("<tr><td>PRIVATE-MARKER</td>").records()
        with self.assertRaises(web.QueryError):
            Table("<tr><th>field</th></tr><tr><td>0</td><td>1</td></tr>").records()
