"""Synthetic read contracts adapted from p9_skills@5ca3807 test_product_query.py."""

import json
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import call, patch

from p9_pospal.skill import web as q

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures/product-query.json").read_text(encoding="utf-8")
)
ORIGIN = "https://pospal.example.test"
FAKE_ACCESS = {"mode": "owner", "account": "FAKE-OWNER", "password": "FAKE-PASSWORD"}


class Response:
    def __init__(self, url, value, status=200, headers=None):
        self.url, self.status, self.headers = url, status, headers or {}
        self.body = value.encode() if isinstance(value, str) else json.dumps(value).encode()

    def geturl(self):
        return self.url

    def read(self, size):
        return self.body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class Service:
    """No sockets, files or business writes; all routes/data are synthetic."""

    def __init__(self, options=None):
        self.options = options or {}
        self.products = self.options.get("products", FIXTURES["products"])
        self.calls, self.summary_reads = [], 0
        self.signed_in = False

    def open(self, request, timeout):
        parsed = urllib.parse.urlsplit(request.full_url)
        if "https://" + parsed.netloc != ORIGIN:
            raise AssertionError("foreign synthetic request")
        path = parsed.path
        form = {
            key: values[-1]
            for key, values in urllib.parse.parse_qs(
                (request.data or b"").decode(), keep_blank_values=True
            ).items()
        }
        self.calls.append((path, request.method, form))

        def answer(value, status=200, headers=None):
            return Response(request.full_url, value, status, headers)

        if path == "/account/signin":
            return answer("<html>Login</html>")
        if path == "/account/SignIn":
            if form.get("userName") != "FAKE-OWNER" or form.get("password") != "FAKE-PASSWORD":
                raise AssertionError("synthetic owner mismatch")
            if self.options.get("loginRejected"):
                return answer({"successed": False})
            self.signed_in = True
            return answer(
                {
                    "successed": True,
                    "msg": "https://wrong.example.test/Home"
                    if self.options.get("foreignRoute")
                    else "/Home",
                }
            )
        if not self.signed_in:
            return answer("", 302, {"Location": "/account/signin"})
        if path == "/Home":
            return answer("", 302, {"Location": self.options.get("landingRedirect", "/Dashboard")})
        if path == "/Dashboard":
            return answer("", 302, {"Location": "/Dashboard/Retail"})
        if path == "/Dashboard/Retail":
            return answer("<html>Dashboard</html>")
        if path == "/Setting/Info":
            return answer(
                "<script>var userId = '%s';</script>"
                % ("200" if self.options.get("wrongStore") else "100")
            )
        if path == "/Product/LoadProductSummary":
            if (
                form.get("userId"),
                form.get("groupBySpu"),
                form.get("categorysJson"),
                form.get("productTagUidsJson"),
            ) != ("100", "false", "[]", "[]"):
                raise AssertionError("synthetic scope mismatch")
            self.summary_reads += 1
            count = len(self.products) + (
                1 if self.options.get("summaryChange") and self.summary_reads > 1 else 0
            )
            return answer({"successed": True, "totalRecord": count})
        if path == "/Product/LoadProductsByPage":
            size = int(form["pageSize"])
            page = 1 if self.options.get("repeatPage") else int(form["pageIndex"])
            rows = []
            for product in self.products[(page - 1) * size : page * size]:
                uid = (
                    "" if self.options.get("missingRowUid") else 'data-uid="{}"'.format(product["uid"])
                )
                rows.append('<tr data="{}" {}><td>synthetic</td></tr>'.format(product["id"], uid))
            return answer(
                {"successed": True, "contentView": "<tr><th>Header</th></tr>" + "".join(rows)}
            )
        if path == "/Product/FindProduct":
            product = next(product for product in self.products if product["id"] == form["productId"])
            return answer(
                {"successed": True, "product": {**product, **self.options.get("productFields", {})}}
            )
        raise AssertionError("unexpected synthetic route")


def run_case(case):
    service = Service(case.get("options"))
    inputs = {
        "product_ids"
        if key == "productIds"
        else "page_size"
        if key == "pageSize"
        else "max_pages"
        if key == "maxPages"
        else key: value
        for key, value in case["input"].items()
    }
    try:
        result = q.query_products(ORIGIN, "100", credentials=FAKE_ACCESS, opener=service, **inputs)
        result.pop("queriedAt")
        return result, service
    except q.QueryError as error:
        return {"error": error.code}, service


class ProductQueryTests(unittest.TestCase):
    def test_shared_fixtures(self):
        for case in FIXTURES["cases"]:
            with self.subTest(case=case["name"]):
                result, service = run_case(case)
                if "error" in case:
                    self.assertEqual(result, {"error": case["error"]})
                else:
                    self.assertEqual([p["id"] for p in result["products"]], case["expectedIds"])
                    self.assertEqual(result["complete"], case["complete"])
                    for product in result["products"]:
                        self.assertNotIn("buyPrice", product)
                        self.assertNotIn("RetailPrice", product)
                        if product["id"] == "321":
                            self.assertEqual(product["sellPrice"], 0)
                        if product["id"] == "322":
                            self.assertIsNone(product["sellPrice"])
                self.assertTrue(service.calls)
                self.assertEqual(sum(path == "/account/SignIn" for path, _, _ in service.calls), 1)
                self.assertFalse(
                    any(
                        "Save" in path or "Delete" in path or "Update" in path
                        for path, _, _ in service.calls
                    )
                )

    def test_access_formats_precedence_and_conflicts(self):
        text = '\ufeffpospal_shop_username=000123\npospal_shop_password="FAKE=a:b：c#d"'
        options = {"block": "shop", "runtime": {}, "local_texts": [text]}
        self.assertEqual(q.resolve_credentials(**options)["password"], "FAKE=a:b：c#d")
        self.assertEqual(
            q.resolve_credentials(**{**options, "runtime": {"pospal_shop_password": "FAKE-RUNTIME"}})[
                "password"
            ],
            "FAKE-RUNTIME",
        )
        self.assertEqual(
            q.resolve_credentials(**{**options, "bindings": {"pospal_shop_password": "FAKE-BOUND"}})[
                "password"
            ],
            "FAKE-BOUND",
        )
        with self.assertRaises(q.QueryError):
            q.resolve_credentials(
                **{**options, "local_texts": [text + "\n[shop]\n密码=FAKE-DUPLICATE"]}
            )
        with self.assertRaises(q.QueryError):
            q.resolve_credentials(
                **{**options, "runtime": {"shop.password": "FAKE-A", "pospal_shop_password": "FAKE-B"}}
            )
        with self.assertRaises(q.QueryError):
            q.resolve_credentials(**options, denied=True)
        legacy = "[门店测试]\n账号：0007\n门店密码：'FAKE=x:y'"
        self.assertEqual(
            q.resolve_credentials("门店测试", runtime={}, local_texts=[legacy])["account"], "0007"
        )

    def test_invalid_input_precedes_requests_and_borrowed_identity_is_retained(self):
        service = Service()
        with self.assertRaises(q.QueryError):
            q.query_products(ORIGIN, "100", product_ids=["invalid"], opener=service)
        self.assertEqual(service.calls, [])
        service.signed_in = True
        result = q.query_products(ORIGIN, "100", product_ids=["321"], opener=service)
        self.assertEqual(result["products"][0]["sellPrice"], 0)
        self.assertFalse(any("signin" in path.lower() for path, _, _ in service.calls))

    def test_foreign_and_write_routes_never_reach_transport(self):
        service = Service()
        session = q.Session(ORIGIN, "100", service)
        for url in (
            "https://wrong.example.test/Setting/Info",
            "/Product/SaveProduct",
            "/Setting/Info#fragment",
        ):
            with self.assertRaises(q.QueryError):
                session.request(url)
        self.assertEqual(service.calls, [])
        with self.assertRaises(q.QueryError):
            q.Session(ORIGIN, "100", urllib.request.build_opener())
        q.Session(ORIGIN, "100", urllib.request.build_opener(q.NoRedirect())).close()

    def test_reused_socket_switches_timeout_for_identity_only(self):
        handler = q.ProfileHTTPS("pospal.example.test")
        with patch.object(q.http.client, "HTTPSConnection") as connection:
            for timeout in (25, 60, 25):
                req = urllib.request.Request(ORIGIN + "/Setting/Info")
                req.timeout = timeout
                handler.https_open(req)
            connection.assert_called_once_with("pospal.example.test", timeout=25)
            self.assertEqual(
                connection.return_value.sock.settimeout.call_args_list, [call(60), call(25)]
            )

    def test_transport_categories_and_wrapped_causes(self):
        for error, code in (
            (urllib.error.URLError(TimeoutError()), "TRANSPORT_TIMEOUT"),
            (q.socket.gaierror(), "TRANSPORT_DNS"),
            (q.ssl.SSLError(), "TRANSPORT_TLS"),
            (ConnectionResetError(), "TRANSPORT_CONNECTION"),
            (q.gzip.BadGzipFile(), "RESPONSE_COMPRESSION"),
            (UnicodeDecodeError("utf8", b"x", 0, 1, "bad"), "RESPONSE_ENCODING"),
            (q.http.client.IncompleteRead(b""), "RESPONSE_INCOMPLETE"),
            (ValueError(), "TRANSPORT_OR_RESPONSE"),
        ):
            self.assertEqual(q.transport_code(error), code)

    def test_duplicate_across_status_filters_uses_verified_detail_once(self):
        product = dict(FIXTURES["products"][0], enable=0)
        service = Service({"products": [product]})
        result = q.query_products(
            ORIGIN,
            "100",
            credentials=FAKE_ACCESS,
            opener=service,
            barcode=product["barcode"],
            enable="all",
        )
        self.assertEqual([row["enable"] for row in result["products"]], [0])
        self.assertEqual(result["search"]["totalRecord"], 1)
        self.assertEqual(sum(p == "/Product/FindProduct" for p, _, _ in service.calls), 1)

    def test_overlapping_keyword_indexes_filter_only_verified_status(self):
        products = [dict(p, enable=n) for n, p in enumerate(FIXTURES["products"][:2])]
        for status in ("0", "1"):
            service = Service({"products": products})
            result = q.query_products(
                ORIGIN,
                "100",
                credentials=FAKE_ACCESS,
                opener=service,
                keyword="Box",
                enable=status,
                include_stock=True,
            )
            self.assertTrue(result["complete"])
            self.assertEqual(result["search"]["excludedByStatus"], 1)
            self.assertEqual(result["search"]["totalRecord"], 2)
            self.assertEqual([p["id"] for p in result["products"]], [products[int(status)]["id"]])
            self.assertEqual(sum(p == "/Product/FindProduct" for p, _, _ in service.calls), 2)

    def test_unconfirmed_mismatch_and_price_lookup_stay_strict(self):
        product = dict(FIXTURES["products"][0], enable=0)
        for selector in ({"keyword": "Box"}, {"barcode": product["barcode"]}):
            session = q.Session(ORIGIN, "100", Service({"products": [product]}))
            session.opener.signed_in = True
            original = session.search

            def search(keyword, status, *args, original=original):
                return original(keyword, status, *args) if status == "1" else {"records": []}

            with (
                patch.object(session, "search", search),
                self.assertRaisesRegex(q.QueryError, "PRODUCT_ENABLE_MISMATCH"),
            ):
                q.query_products(ORIGIN, "100", session=session, **selector)

    def test_transport_failure_is_once_sanitized_and_oversize_is_rejected(self):
        class Broken:
            calls = 0

            def open(self, request, timeout):
                self.calls += 1
                raise OSError("FAKE-PRIVATE-DETAIL")

        broken = Broken()
        with self.assertRaises(q.QueryError) as caught:
            q.Session(ORIGIN, "100", broken).request("/Setting/Info")
        self.assertEqual(caught.exception.code, "TRANSPORT_IO")
        self.assertNotIn("FAKE-PRIVATE-DETAIL", str(caught.exception))
        self.assertEqual(broken.calls, 1)

        class Large:
            def open(self, request, timeout):
                return Response(request.full_url, "x" * (8 * 1024 * 1024 + 1))

        with self.assertRaises(q.QueryError) as caught:
            q.Session(ORIGIN, "100", Large()).request("/Setting/Info")
        self.assertEqual(caught.exception.code, "RESPONSE_TOO_LARGE")
