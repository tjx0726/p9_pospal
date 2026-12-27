# Adapted from P9 p9_skills@538ad7e, p9-pospal-web.
"""Synthetic PosPal API with separate actor identities, tables and ledgers."""

import json
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from zoneinfo import ZoneInfo

from .core import encode, now

STORES = {"London": "10", "CW": "20", "RR": "30"}
SEED = {
    "id": "1001",
    "uid": "9007199254742001",
    "userId": "100",
    "enable": 1,
    "barcode": "000-SYNTH-UNIT-01",
    "name": "Synthetic item 1",
    "categoryUid": "9007199254746001",
    "category": {"name": "Synthetic category"},
    "sellPrice": 51,
    "buyPrice": 0,
    "isCustomerDiscount": 0,
    "customerPrice": 51,
    "sellPrice2": 51,
    "pinyin": "synthetic",
    "supplierUid": "9007199254746002",
    "supplierName": "Synthetic supplier",
    "supplierRangeList": [{"fromProductDefault": True}],
    "productionDate": None,
    "shelfLife": None,
    "maxStock": None,
    "minStock": None,
    "description": "Synthetic fixture only",
    "noStock": 0,
    "stock": 2.0,
    "baseUnitName": "Unit",
    "attribute1": None,
    "attribute2": "",
    "attribute3": None,
    "attribute4": "SYNTH-SKU-1",
    "attribute5": "SYNTH-GROUP",
    "attribute6": "Variant 1",
    "attribute7": "1",
    "attribute9": None,
    "attribute10": "SYNTH-CUSTOM-TAX",
    "productCommonAttribute": {
        "id": "1001",
        "userId": "100",
        "productUid": "9007199254742001",
        "brandTxtUid": "9007199254748101",
        "canAppointed": 0,
        "isNewly": 1,
    },
    "customerPrices": [
        {
            "id": "10010",
            "uid": "9007199254757010",
            "categoryUid": "9007199254743001",
            "customerUid": "0",
            "price": 40,
            "salable": 1,
            "customerUserId": "100",
        },
        {
            "id": "10011",
            "uid": "9007199254757011",
            "categoryUid": "9007199254743002",
            "customerUid": 0,
            "price": 41,
            "salable": 1,
            "customerUserId": "100",
        },
        {
            "categoryUid": "0",
            "customerUid": "9007199254744001",
            "price": 33,
            "salable": 0,
            "customerUserId": "100",
        },
    ],
    "productUnitExchangeList": [
        {
            "productUnitUid": "9007199254745100",
            "unitQuantity": 1,
            "baseUnitQuantity": 1,
            "isBase": 1,
            "isRequest": 0,
            "productUnitName": "Unit",
            "isTicket": 0,
            "isDiscard": 0,
        }
    ],
    "productTags": [{"uid": "9007199254748001", "name": "Synthetic tag"}],
    "productimages": [{"path": "/synthetic/image.png", "isCover": 1}],
    "productExtBarcodes": [{"extBarcode": "000-SYNTH-ALIAS-100-1"}],
    "IsBigProduct": False,
    "isPassPromotionProduct": False,
    "BindPassProductNames": [],
    "IsBindTakeAway": False,
    "updatedDatetime": "2000-01-01 00:00:00",
    "arbitraryProtected": "keep-me",
}
CODE = "000101"
UID = "9007199254749009"
CATEGORY = "9007199254749011"
SUPPLIER = "701"
TEMPLATE = dict(
    SEED,
    name="Example",
    barcode=CODE,
    uid=UID,
    categoryUid="702",
    supplierUid=SUPPLIER,
    productUnitExchangeList=[],
    baseUnitName="",
    customerPrices=[{"categoryUid": CATEGORY, "price": 19, "salable": 1}],
    stock=10,
    productExtBarcodes=[],
    productimages=[],
    productTags=[],
    sellPrice=20,
    sellPrice2=25,
    customerPrice=19,
    buyPrice=10,
    lastBuyPrice=10,
    StockProductUid=UID,
    ToMinUnitProductCoefficient=1,
    IsCaseItemProduct=False,
    enableBatch=0,
    enableSN=0,
    isEnableVirtualStock=False,
    ignoreStock=False,
    UseSpec=False,
    specNum=0,
    productCommonAttribute={},
)


def table(headers, rows):
    result = "<table><tr>" + "".join("<th>" + h + "</th>" for h in headers) + "</tr>"
    for attrs, cells in rows:
        result += "<tr " + " ".join(f'{k}="{escape(str(v))}"' for k, v in attrs.items()) + ">"
        result += "".join("<td>" + escape(str(v)) + "</td>" for v in cells) + "</tr>"
    return result + "</table>"


class Server:
    def __init__(self):
        self.products = {s: dict(deepcopy(TEMPLATE), id=s + "1", userId=s) for s in STORES.values()}
        self.categories = {
            s: [
                {
                    "uid": "702",
                    "userId": s,
                    "parentUid": "0",
                    "name": "Synthetic category",
                    "mnemonicCode": "",
                },
                {"uid": "703", "userId": s, "parentUid": "0", "name": "Empty", "mnemonicCode": ""},
            ]
            for s in STORES.values()
        }
        self.suppliers = {}
        for i, s in enumerate(STORES.values()):
            sid = str(500 + i)
            self.suppliers[sid] = {
                "id": sid,
                "uid": SUPPLIER,
                "userId": s,
                "number": "0001",
                "enable": 1,
                "name": "Synthetic supplier",
                "pinyin": "",
                "linkman": "",
                "tel": "",
                "email": "",
                "address": "",
                "remarks": "",
                "gender": "男",
                "businessMode": "0",
                "promotionPayment": 1,
                "deliveryFee": 0,
                "fixedRebate": 0,
                "supplierExt": {
                    "userId": s,
                    "settlementType": "2",
                    "settlementValue": "",
                    "bankName": "",
                    "bankAccountName": "",
                    "bankAccount": "",
                    "taxpayerRegisterNumber": "",
                    "invoiceTitle": "",
                },
            }
        self.specs = {}
        for i, code in enumerate(("000701", "000702")):
            other = 1 - i
            self.products[code] = dict(
                deepcopy(TEMPLATE),
                id=str(701 + i),
                uid=str(801 + i),
                userId="20",
                barcode=code,
                spu="synthetic",
                attribute5="synthetic",
                attribute7=str(i),
                stock=4 + 2 * i,
                UseSpec=False,
                specNum=0,
                StockProductUid=str(801 + i),
            )
            self.specs[code] = {
                "moreSpecProducts": [
                    {
                        "productTxtUid": str(801 + other),
                        "productId": str(701 + other),
                        "barcode": str(701 + other).zfill(6),
                    }
                ],
                "specProductOrders": [{"Barcode": "000702"}, {"Barcode": "000701"}],
                "caseproductItems": [
                    {
                        "userId": "20",
                        "caseItemProductUid": "802",
                        "caseProductUid": "801",
                        "caseItemProductQuantity": 8,
                    }
                ]
                if i
                else [],
            }
        self.documents, self.rules = {}, {}
        self.calls, self.writes = [], []
        self.history = {s: [] for s in STORES.values()}
        self.scheme_status = 3
        self.audit = True
        self.scheme_rows = [
            {"ProductUid": UID, "Barcode": CODE, "Stock": 10, "Quantity": 9, "Difference": -1}
        ]
        self.order = None
        self.received = [0, 0]
        self.approved = False
        self.auto = False
        self.timeout = False
        self.allow_disabled_destination = False
        self.workflow = {"ConfirmStockIn": 1, "ConfirmStockOut": 1}

    def prepare(self, action):
        """Recreate fixed synthetic prerequisites for standalone CLI calls."""
        if action == "product.disable":
            self.products["second"] = dict(
                deepcopy(TEMPLATE),
                id="204",
                userId="20",
                uid="904",
                StockProductUid="904",
                barcode="000104",
            )
        if action == "product.copy":
            self.products["10"].update(barcode="000303", uid="9303", StockProductUid="9303")
        if action in ("variant.inspect", "variant.create", "variant.copy", "product.disable"):
            for store, size in (("10", 3), ("20", 2)):
                for i in range(size):
                    uid = str(810 + i)
                    self.products[store + uid] = dict(
                        deepcopy(TEMPLATE),
                        id=store + str(i + 2),
                        userId=store,
                        uid=uid,
                        barcode="00081" + str(i),
                        attribute5="demo-group",
                        attribute6="Pack " + str(i),
                        attribute7="1" if not i else "0",
                        spu="demo-group",
                        StockProductUid=uid,
                        buyPrice=8 if store == "20" else 10,
                        stock=i + 1 if action == "product.disable" else 0,
                    )
        if action in ("purchase.confirm", "purchase.receive", "purchase.inspect"):
            self.order = {
                "remarks": "synthetic",
                "items": [
                    {
                        "productUid": UID,
                        "barcode": CODE,
                        "quantity": 6,
                        "giftQuantity": 1,
                        "purchasePrice": "10.00",
                        "amount": "60.00",
                        "productSellPrice": 20,
                    }
                ],
            }
            self.approved = action != "purchase.confirm"
        if action in ("transfer.dispatch", "transfer.receive", "transfer.inspect"):
            self.new_flow(
                "101",
                "20",
                13,
                {
                    "uid": "902",
                    "fromUserId": "20",
                    "toUserId": "30",
                    "remarks": "synthetic",
                    "rationPriceType": "5",
                    "items": [{"quantity": "2", "buyPrice": "10.00"}],
                },
            )
            if action == "transfer.receive":
                self.save("10", "transfer.dispatch", {"stockFlowOutId": "101"})

    def connect(self, actor):
        server = self

        class FakeSession:
            user_id = actor

            def request(self, path):
                return server.get(path)

            def post(self, path, form):
                server.calls.append((actor, path))
                return dict(successed=True, **deepcopy(server.read(path, form)))

            def submit(self, action, form):
                server.writes.append((actor, action, deepcopy(form)))
                result = server.save(actor, action, form)
                if server.timeout:
                    raise TimeoutError()
                return dict(successed=True, **result)

        return FakeSession()

    def get(self, route):
        stores = encode([{"value": v} for v in STORES.values()])
        if route == "/Product/ProductPriceScheduleOrder":
            stamp = now().astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
            return "var dbRule=" + encode({"createdDatetime": stamp})
        if route == "/ProductPurchase/AddNewProductPurchase":
            cfg = encode(
                {
                    "IsAudit": False,
                    "hasTax": False,
                    "IsChainStoreSupply": False,
                    "CanAuditProductPurchase": True,
                    "ProductPurchaseOrderAuditEnabled": True,
                    "ForceLimitSupplierProduct": False,
                    "RequireProductPurchaseDeliveryDate": False,
                }
            )
            return (
                '<script>dbPurchase={"id":"0","userId":"0","limitSupplierProduct":1};var constCfg='
                + cfg
                + ";var storeOptions="
                + stores
                + ';</script><div id="orderNumber" data="CG01"></div>'
                '<input id="pp_createdDatetime" value="2030-03-01 10:00"><input id="pp_rationBeginDate">'
                '<input id="pp_deliveryDate">'
            )
        if route == "/StockFlow/StockFlowOut":
            return (
                '<input id="hasPriceAuth" value="True"><script>var cfgAuthData={"confirmOut":true};</script>'
                '<input id="stockFlowUid" value="902"><div class="btnCreateStockFlowOut" data-flag="1" '
                'data="1"></div><script>var storeOutOptions='
                + stores
                + ";var storeInOptions="
                + stores
                + ";</script>"
            )
        raise AssertionError(route)

    def order_table(self):
        rows = []
        if self.order:
            attrs = dict(
                data="301",
                **{
                    "data-uid": "302",
                    "data-ordernumber": "CG01",
                    "data-userid": "20",
                    "data-supplieruid": SUPPLIER,
                },
            )
            line = self.order["items"][0]
            status = "待入库" if self.approved else "待审核"
            if sum(self.received):
                status = (
                    "已入库"
                    if sum(self.received) == line["quantity"] + line["giftQuantity"]
                    else "部分入库"
                )
            rows.append(
                (attrs, ["CG01", status, sum(self.received), "reviewer", "time", self.order["remarks"]])
            )
        return table(["采购订单号", "订单状态", "实收量", "审核人", "审核时间", "备注"], rows)

    def detail(self):
        line = self.order["items"][0]
        qty, gift = line["quantity"], line["giftQuantity"]
        item = dict(
            line,
            productPurchaseUserId="20",
            productPurchaseUid="302",
            enableBatch=0,
            enableSN=0,
            ProductUnitExchangeList=[],
            StockFlowQuantity=0,
        )
        current = {
            "quantity": qty,
            "giftQuantity": gift,
            "stockFlowQuantity": self.received[0],
            "stockFlowGiftQuantity": self.received[1],
            "productEnable": 1,
            "unConfirmedStockFlowQuantity": qty + gift - sum(self.received),
        }
        return {
            "exData": {
                "viewModel": {
                    "id": "301",
                    "orderNumber": "CG01",
                    "items": [item],
                    "productPurchaseFiles": [],
                }
            },
            "wf": {"OrderAudit": 1, "ConfirmStockIn": 0},
            "view": table([], [({"data-json": encode(current), "data-barcode": CODE}, [])]),
        }

    def read(self, path, form):
        route = path.split("/")[-1]
        if route == "CheckDataForDisableProductAuth":
            return {}
        if route == "SummaryStocktakingSchemeListV2":
            return {"totalRecord": 1}
        if route == "ListStocktakingSchemeListByPageV2":
            attrs = {
                "data-uid": "9007199254749101",
                "data-userId": "20",
                "data-status": self.scheme_status,
                "data-plan-order-no": "DEMO-01",
            }
            return {"contentView": table(["scheme"], [(attrs, ["example"])])}
        if route == "GetStocktakingSchemeDrawerData":
            start = (form["pageIndex"] - 1) * 10
            return {
                "status": self.scheme_status,
                "canViewStock": True,
                "rows": self.scheme_rows[start : start + 10],
                "totalRecord": len(self.scheme_rows),
                "history": {
                    "id": "801",
                    "orderNo": "COUNT-801",
                    "statusName": "待审核" if self.audit else "完成",
                }
                if self.scheme_status == 4
                else None,
            }
        if route == "GetStocktakingCompletionConfirm":
            return {
                "totalCount": len(self.scheme_rows),
                "pendingCount": 0,
                "profitCount": 0,
                "lossCount": 1,
                "requiresAudit": self.audit,
            }
        if route == "LoadCategoryDDLJson":
            return {"categorys": self.categories[form["userId"]]}
        if route == "LoadSupplierDDLJson":
            return {
                "suppliersJson": encode(
                    [
                        v
                        for v in self.suppliers.values()
                        if v["userId"] == form["userId"] and v["enable"]
                    ]
                )
            }
        if route == "LoadSuppliers":
            return {
                "view": table(
                    ["name", "number"],
                    [
                        ({"data": sid}, [v["name"], v["number"]])
                        for sid, v in self.suppliers.items()
                        if v["userId"] == form["userId"]
                        and v["enable"] == form["supplierEnable"]
                        and form["keyword"] in (v["number"], v["name"])
                    ],
                )
            }
        if route == "FindSupplier":
            v = self.suppliers[form["id"]]
            return {"supplierJson": encode(v), "supplierExt": v["supplierExt"]}
        if route == "FindProduct":
            product = next(p for p in self.products.values() if p["id"] == form["productId"])
            if not product["enable"]:
                product = dict(product, stock=0)
            if product.get("spu") and product["barcode"] not in self.specs:
                return {
                    "product": product,
                    "caseproductItems": [],
                    "moreSpecProducts": [
                        {"productId": p["id"], "productTxtUid": p["uid"], "barcode": p["barcode"]}
                        for p in self.products.values()
                        if p.get("spu") == product["spu"]
                        and p["userId"] == product["userId"]
                        and p["id"] != product["id"]
                    ],
                }
            return {"product": product, **self.specs.get(product["barcode"], {})}
        if route in ("LoadProductsByPage", "LoadProductSummary"):
            if form.get("categorysJson", "[]") != "[]":
                return {
                    "totalRecord": sum(
                        p["userId"] == form["userId"]
                        and p["enable"] == form["enable"]
                        and p["categoryUid"] in json.loads(form["categorysJson"])
                        for p in self.products.values()
                    )
                }
            matches = [
                p
                for p in self.products.values()
                if p["userId"] == form["userId"]
                and form["enable"] == p["enable"]
                and form["keyword"]
                in [p["barcode"], p.get("spu"), *(a["extBarcode"] for a in p["productExtBarcodes"])]
            ]
            return {
                "totalRecord": len(matches),
                "contentView": "".join(
                    f'<tr data="{p["id"]}" data-uid="{p["uid"]}"><td data="barcode">{escape(p["barcode"])}</td>'
                    f'<td data="stock">{escape(str(p["stock"]))}</td></tr>'
                    for p in matches
                ),
            }
        if route == "QueryProduct":
            source = self.sku(form["userId"], form["productUid"])
            destination = self.sku(form["toUserId"], form["productUid"])
            blocked = not destination["enable"] and not self.allow_disabled_destination
            field = {"2": "buyPrice", "5": "lastBuyPrice"}[form["rationPriceType"]]
            data = {
                k: source[k]
                for k in (
                    "stock",
                    "barcode",
                    "enableSN",
                    "enableBatch",
                    "productUnitExchangeList",
                    "buyPrice",
                    "lastBuyPrice",
                )
            }
            data.update(
                txtUid=source["uid"],
                orderPrice=source[field],
                missingSpecifiedRationPrice=False,
                MergeItem=False,
            )
            css = "noSelectRow" if blocked else ""
            disabled = "disabled" if blocked else ""
            view = (
                f'<table><tr data="{source["uid"]}" class="{css}" rowjson="{escape(encode(data))}">'
                f'<td><input class="cb_productOption" {disabled}></td></tr></table>'
            )
            return {"productNum": 1, "view": view, "groupByArtNO": False, "hasCombProduct": False}
        if route == "LoadProductPriceScheduleList":
            return {
                "view": table(["备注"], [({"data": k}, [r["remark"]]) for k, r in self.rules.items()])
            }
        if route == "FindProductPriceSchedule":
            return {"rule": self.rules[form["ruleId"]]}
        if route == "LoadUserProcessSetting":
            return {"wf": {"StockFlowOut": self.workflow}}
        if route == "LoadStockFlowJson":
            return {"stockFlow": self.documents[form["stockFlowId"]]}
        if route == "LoadStockFlow":
            doc = self.documents[form["id"]]
            button = (
                "btnConfirmStockFlowOutAndCreateStockFlowIn"
                if doc["stockflowTypeNumber"] == 13
                else "btnConfirmStockFlowIn"
            )
            return {
                "model": {"id": doc["id"], "stockflowTypeNumber": doc["stockflowTypeNumber"]},
                "hasProductAreaAuth": False,
                "detailData": {"hasSFItemArea": False},
                "view": "" if doc["confirmed"] else f'<a class="{button}" data="{doc["id"]}"></a>',
            }
        if route in ("LoadStockFlowByPage", "LoadStockFlowSummary"):
            rows = []
            for doc in self.documents.values():
                if doc["toUserId"] != form["userId"]:
                    continue
                rows.append(
                    (
                        {"data": doc["id"], "data-typenumber": doc["stockflowTypeNumber"]},
                        [
                            doc["orderNumber"],
                            doc["sn"],
                            doc["remarks"],
                            "CG01" if "productPurchaseId" in doc else "",
                            "已完成进货" if doc["confirmed"] else "待确认",
                        ],
                    )
                )
            return {
                "totalRecord": len(rows),
                "contentView": table(["新货流单号", "货流单号", "备注", "采购单据号", "状态"], rows),
            }
        if route in ("LoadProductPurchaseSummary", "LoadProductPurchaseByPage"):
            return {"totalRecord": int(bool(self.order)), "contentView": self.order_table()}
        if route == "FindProductPurchaseWithItems":
            return self.detail()
        if route == "LoadStockChangeHistory":
            return {
                "stockChangeLogs": [
                    r
                    for r in self.history[form["userId"]]
                    if r.get("barcode", form["barcode"]) == form["barcode"]
                ]
            }
        raise AssertionError(route)

    def sku(self, store, uid):
        return next(p for p in self.products.values() if p["userId"] == store and p["uid"] == uid)

    def new_flow(self, docid, store, kind, body):
        purchase = "fromUserId" not in body
        doc = {
            "id": docid,
            "uid": body.get("uid", "905"),
            "toUserId": store,
            "stockflowTypeNumber": kind,
            "remarks": body["remarks"],
            "confirmed": 0,
            "orderNumber": "FLOW-" + docid,
            "confirmationRequired": True,
            "sn": "SN-" + docid,
            "stockFlowExt": {"rationPriceType": body.get("rationPriceType"), "supplierUid": SUPPLIER},
            "stockFlowItems": [],
        }
        for i in body["items"]:
            code = i.get("barcode", CODE)
            product = next(
                p for p in self.products.values() if p["userId"] == store and p["barcode"] == code
            )
            total = Decimal(str(i["buyPrice"])) * int(i["quantity"])
            doc["stockFlowItems"].append(
                {
                    "productUid": product["uid"],
                    "barcode": code,
                    "stockflowid": docid,
                    "supplierUid": SUPPLIER,
                    "updateStock": i["quantity"],
                    "buyPrice": i["buyPrice"],
                    "amount": str(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "stockFlowItemExt": {"giftBaseUnitQuantity": i.get("giftQuantity", 0)},
                }
            )
        if purchase:
            doc["productPurchaseId"] = "301"
        else:
            doc["nextStockFlowUserId"] = body["toUserId"]
        self.documents[docid] = doc
        return doc

    def move(self, doc, direction):
        store = doc["toUserId"]
        doc["confirmed"] = 1
        for item in doc["stockFlowItems"]:
            qty = int(item["updateStock"]) + item["stockFlowItemExt"]["giftBaseUnitQuantity"]
            self.sku(store, item["productUid"])["stock"] += direction * qty
            self.history[store].append(
                {
                    "productUid": "0",
                    "barcode": item["barcode"],
                    "userId": store,
                    "linkKey": doc["sn"],
                    "updateQuantity": qty,
                    "changeType": "stockOut" if direction < 0 else "stockIn",
                    "stockflowTypeNumber": doc["stockflowTypeNumber"],
                }
            )

    def save(self, actor, action, form):
        if action == "product.disable":
            for uid in json.loads(form["productRange.productUidsJson"]):
                self.sku(actor, uid)["enable"] = form["enable"]
            return {}
        if action.startswith("category."):
            rows = self.categories[actor]
            if action == "category.create":
                uid = str(max(int(r["uid"]) for r in rows) + 1)
                parent = next((r["uid"] for r in rows if r["name"] == form["parentCategoryName"]), "0")
                rows.append(
                    {"uid": uid, "userId": actor, "name": form["categoryName"], "parentUid": parent}
                )
                return {"allocatedUid": uid}
            if action == "category.rename":
                next(r for r in rows if r["uid"] == form["categoryUid"])["name"] = form[
                    "newCategoryName"
                ]
            else:
                self.categories[actor] = [
                    r for r in rows if r["uid"] not in json.loads(form["categoryUidsJson"])
                ]
            return {}
        if action == "supplier.enable":
            self.suppliers[form["id"]]["enable"] = form["enable"]
            return {}
        if action in ("supplier.create", "supplier.update"):
            row = json.loads(form["supplierJson"])
            if action == "supplier.create":
                sid = str(max(map(int, self.suppliers)) + 1)
                # Native per-order details omit settlementValue and use numeric enums.
                row["businessMode"] = int(row["businessMode"])
                ext = row["supplierExt"]
                ext["settlementType"] = int(ext["settlementType"])
                if ext["settlementType"] == 2 and ext.get("settlementValue") == "":
                    del ext["settlementValue"]
                self.suppliers[sid] = dict(row, id=sid, uid=str(9000 + int(sid)))
            else:
                sid = row["id"]
                self.suppliers[sid].update(row)
            return {"supplierId": sid}
        if action in ("product.create", "product.update", "product.copy") or action.startswith(
            "variant."
        ):
            destination = form.get("userId", actor)
            rows = (
                json.loads(form["productsJson"])
                if "productsJson" in form
                else [json.loads(form["productJson"])]
            )
            for row in rows:
                if str(row["id"]) == "0":
                    key = str(10000 + len(self.products))
                    uid = str(int(key) + 10000)
                    if actor != destination:
                        source = next(
                            p
                            for p in self.products.values()
                            if p["userId"] == actor and p["barcode"] == row["barcode"]
                        )
                        uid = source["uid"]
                    product = dict(row, userId=destination, id=key, uid=uid, StockProductUid=uid)
                    self.products[key] = product
                    if action == "product.create":
                        product["spu"] = product["barcode"]
                else:
                    product = next(
                        p
                        for p in self.products.values()
                        if p["userId"] == destination and p["id"] == row["id"]
                    )
                    product.update(row)
                product["category"] = {"name": row["categoryName"]}
                if action.startswith("variant."):
                    product["spu"] = product["attribute5"]
            return {"productUid": product["uid"]}
        if action == "stocktake.finish":
            self.scheme_status = 4
            if not self.audit:
                self.products[actor]["stock"] = 9
            return {"hasStockTakingAuditAuth": self.audit}
        if action in ("stock.set", "stocktake.apply"):
            rows = (
                json.loads(form["productsJson"])
                if "productsJson" in form
                else [json.loads(form["productJson"])]
            )
            for row in rows:
                product = next(
                    p for p in self.products.values() if p["userId"] == actor and p["id"] == row["id"]
                )
                product.update(row)
                self.history[actor].append(
                    {
                        "productUid": product["uid"],
                        "barcode": product["barcode"],
                        "changeType": "editStock",
                        "exactStock": row["stock"],
                        "dateTime": "2030-01-01 12:00:00",
                    }
                )
            return {}
        if action == "product.barcode":
            self.products[actor].update(json.loads(form["productJson"]))
            return {"productUid": self.products[actor]["uid"]}
        if action == "price.create":
            rule = {k[5:-1]: v for k, v in form if k.startswith("rule[")}
            rule.update(
                assignUserIds=[v for k, v in form if k == "rule[assignUserIds][]"],
                id="401",
                state=0,
                products=json.loads(dict(form)["productDiscounts"]),
            )
            for row in rule["products"]:
                row["productTxtUid"] = row.pop("productUid")
                for tier in row["productCustomerPrices"]:
                    tier["customerCategoryTxtUid"] = tier.pop("customerCategoryUid")
            self.rules["401"] = rule
            return {"ruleId": "401"}
        if action == "transfer.create":
            body = json.loads(form["stockOrderJson"])
            self.new_flow("101", body["fromUserId"], 13, body)
        elif action == "transfer.dispatch":
            out = self.documents[form["stockFlowOutId"]]
            self.move(out, -1)
            out["nextStockFlowId"] = "102"
            arrival = dict(
                deepcopy(out),
                id="102",
                uid="903",
                prevStockFlowId="101",
                toUserId="30",
                confirmed=0,
                stockflowTypeNumber=12,
            )
            for item in arrival["stockFlowItems"]:
                item["stockflowid"] = "102"
            self.documents["102"] = arrival
        elif action == "transfer.receive":
            self.move(self.documents[form["stockFlowId"]], 1)
        elif action == "purchase.create":
            self.order = json.loads(form["productPurchaseJson"])
            self.approved = self.auto
            return {"purchaseId": "301"}
        elif action == "purchase.confirm":
            self.approved = True
        elif action == "purchase.receive":
            body = json.loads(form["stockOrderJson"])
            i = body["items"][0]
            self.received[0] += i["quantity"]
            self.received[1] += i["giftQuantity"]
            sfid = str(501 + len(self.documents))
            self.move(self.new_flow(sfid, actor, 12, body), 1)
            return {"sfId": sfid}
        else:
            raise AssertionError(action)
        return {}
