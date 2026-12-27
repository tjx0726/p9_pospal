"""Synthetic in-memory PosPal responses. No network, credentials or persistent state."""

import json
from copy import deepcopy
from html import escape
from io import BytesIO
from pathlib import Path
from types import MappingProxyType
from urllib.parse import parse_qs, urlsplit

from . import routes
from .skill.pricing import require


class Response(BytesIO):
    status = 200

    def __init__(self, url, value):
        self.url = url
        text = value if isinstance(value, str) else json.dumps(value)
        super().__init__(text.encode())

    def geturl(self):
        return self.url


class Demo:
    ids = MappingProxyType({"HQ": "100", "London": "100", "RR": "101", "CW": "102"})
    origin = "https://pospal.example.test"

    def __init__(self):
        self.products = json.loads(
            Path(__file__).with_name("demo_products.json").read_text(encoding="utf-8")
        )
        self.rule = None
        self.events = []

    def opener(self, user_id):
        return DemoReads(user_id, self)

    # The price workflow injects this service directly. There is no HTTP adapter
    # for its write methods in the CLI.
    def confirm_store(self):
        self.events.append("check-issuer")

    def read_products(self, seeds):
        self.events.append("read-products")
        rows = {str(p["id"]): p for p in self.products}
        result = []
        for seed in seeds:
            row = rows[seed["id"]]
            require(
                all(str(row[k]) == str(seed[k]) for k in ("id", "uid", "userId")), "PRODUCT_IDENTITY"
            )
            result.append(deepcopy(row))
        return result

    def read_rule(self, rule_id):
        self.events.append("read-rule")
        require(self.rule and self.rule["id"] == rule_id, "RULE_IDENTITY")
        return deepcopy(self.rule)

    def post(self, route, form):
        if route == "/Product/LoadProductPriceScheduleList":
            self.events.append("check-duplicate")
            return {"successed": True, "view": self.rule["remark"] if self.rule else "<table></table>"}
        if route == "/Product/SaveProductPriceSchedule":
            require(self.rule is None, "EXISTING_OPERATION")
            fields = dict(form)
            self.events.append("save")
            self.rule = {
                "id": "900",
                "state": 0,
                "userId": fields["rule[userId]"],
                "assignUserIds": [v for k, v in form if k == "rule[assignUserIds][]"],
                "executionType": fields["rule[executionType]"],
                "remark": fields["rule[remark]"],
                "products": json.loads(fields["productDiscounts"]),
            }
            return {"successed": True, "ruleId": self.rule["id"]}
        require(route == "/Product/BatchProductPriceSchedule", "DEMO_ROUTE")
        require(self.rule and self.rule["state"] == 0 and self.rule["id"] == form["id"], "RULE_STATE")
        self.events.append("execute")
        items = {i["productUid"]: i for i in self.rule["products"]}
        for product in self.products:
            if str(product["userId"]) not in self.rule["assignUserIds"] or product["uid"] not in items:
                continue
            row = items[product["uid"]]
            product["sellPrice"] = float(row["presetPrice"])
            product["ProductTimingRuleList"][0]["excessAmount"] = product["sellPrice"]
            prices = {t["customerCategoryUid"]: float(t["price"]) for t in row["productCustomerPrices"]}
            for tier in product["customerPrices"]:
                if str(tier["customerUid"]) == "0":
                    tier["price"] = prices[tier["categoryUid"]]
        self.rule["state"] = 1
        return {"successed": True}


class DemoReads:
    """Feed the same form encoder, page parser and detail checks as real queries."""

    def __init__(self, user_id, demo):
        self.user_id = user_id
        self.demo = demo

    def open(self, request, timeout):
        url = request.full_url
        route = urlsplit(url).path
        require(url.startswith(self.demo.origin + "/"), "DEMO_ROUTE")
        if route == "/Setting/Info":
            return Response(
                url,
                f"<script>var userId = '{self.user_id}';</script>"
                '<input name="timeZoneId" value="Europe/London">',
            )
        form = {
            key: values[0]
            for key, values in parse_qs(request.data.decode(), keep_blank_values=True).items()
        }
        if route == routes.SELECTOR:
            return Response(
                url,
                {
                    "successed": True,
                    "stores": [
                        {"id": self.demo.ids[name], "account": name, "isParent": int(name == "London")}
                        for name in ("London", "CW", "RR")
                    ],
                },
            )
        if route in routes.READS:
            from .demo_reports import reply

            return Response(url, reply(route, form, self.user_id, self.demo))
        if route == "/Product/FindProduct":
            product = next((p for p in self.demo.products if p["id"] == form["productId"]), None)
            if product and not product["enable"]:
                product = dict(product, stock=0)
            return Response(url, {"successed": True, "product": product})
        require(
            self.user_id == self.demo.ids["London"] or form["userId"] == self.user_id, "STORE_MISMATCH"
        )
        products = [p for p in self.demo.products if str(p["userId"]) == form["userId"]]
        keyword = form["keyword"].casefold()
        matches = []
        for product in products:
            terms = [product["name"], product["barcode"]]
            terms.extend(x["extBarcode"] for x in product["productExtBarcodes"])
            if str(product["enable"]) == form["enable"] and any(keyword in x.casefold() for x in terms):
                matches.append(product)
        if route == "/Product/LoadProductSummary":
            return Response(url, {"successed": True, "totalRecord": len(matches)})
        require(route == "/Product/LoadProductsByPage", "DEMO_ROUTE")
        page, size = int(form["pageIndex"]), int(form["pageSize"])
        rows = "".join(
            f'<tr data="{p["id"]}" data-uid="{p["uid"]}"><td data="barcode">{escape(p["barcode"])}</td>'
            f'<td data="stock">{escape(str(p.get("stock", "")))}</td></tr>'
            for p in matches[(page - 1) * size : page * size]
        )
        return Response(url, {"successed": True, "contentView": rows})
