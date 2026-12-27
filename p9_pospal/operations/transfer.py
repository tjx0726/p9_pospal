# Adapted from P9 p9_skills@538ad7e, p9-pospal-web.
"""Only the three-stage transfer workflow. Bind both numeric documents and ledgers."""

from decimal import Decimal

from ..skill.web import QueryError
from ..stock_evidence import stock_evidence
from ..units import exchanges, unit_details
from .catalog import product_detail
from .core import (
    Form,
    decimal,
    decode,
    encode,
    identity,
    independent,
    positive,
    product_reads,
    require,
    shape,
    single,
    string,
    variable,
)
from .stock import (
    amount,
    base_unit,
    check_ledger,
    check_stock,
    cost,
    duplicate,
    flow,
    items,
    listing,
    quantities,
    verify_items,
)

VALUATIONS = {"last": "5", "average": "2"}


def quote_form(source, destination, uid, valuation):
    """Native stockFlowOut quick-selector detail for one SKU, without a draft."""
    return {
        "userId": positive(source),
        "toUserId": positive(destination),
        "productUid": positive(uid),
        "categoryUidsJson": "[]",
        "supplierUid": "",
        "brandUid": "",
        "quickSelector": True,
        "stockFlowOut": True,
        "rationPriceType": VALUATIONS[valuation],
        "sceneId": "",
        "checkSpecifiedRationPrice": True,
        "withStockFlowItemSNs": True,
        "withEnableBatch": True,
        "withAreaStockList": False,
        "hasAreaCol": False,
        "stockflowId": 0,
        "filterNoStockProduct": True,
    }


def transfer_product(api, store, ref):
    detail = product_detail(api, store, ref)
    p = detail["product"]
    require(type(p.get("enable")) is int and p["enable"] in (0, 1), "PRODUCT_IDENTITY")
    require(unit_details(detail)["ordinarySingleUnit"] is True, "TRANSFER_UNIT_UNVERIFIED")
    base_unit(p)
    return {**p, **stock_evidence(api.post, p)}


def quote_number(value):
    # Native JSON pads money and quantities with zeros. Keep all significant
    # digits for validation, including explicit zero, without binary rounding.
    if isinstance(value, Decimal):
        require(value.is_finite() and -16 <= value.as_tuple().exponent <= 12, "NUMBER_INPUT")
        text = format(value, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return value


def native_quote(ctx, product, destination, valuation, disabled):
    """Use the same per-destination selectability and price checks as the native picker."""
    source, uid = positive(product["userId"]), positive(product["uid"])
    try:
        result = ctx.read.post(
            "/StockFlow/QueryProduct", quote_form(source, destination, uid, valuation)
        )
    except QueryError as error:
        if error.code == "BUSINESS_REJECTED":
            raise QueryError("TRANSFER_QUOTE_REJECTED") from None
        raise
    blocked = "DESTINATION_PRODUCT_DISABLED" if disabled else "TRANSFER_PRODUCT_UNAVAILABLE"
    require(type(result.get("productNum")) is int and result["productNum"] == 1, blocked)
    require(
        isinstance(result.get("view"), str)
        and result.get("groupByArtNO") is False
        and result.get("hasCombProduct") is False,
        "TRANSFER_QUOTE_SCHEMA",
    )
    form = Form(result["view"])
    row = single([a for a, _ in form.rows if "rowjson" in a], blocked)
    options = [a for a in form.tags if "cb_productOption" in a.get("class", "").split()]
    require(
        "noSelectRow" not in row.get("class", "").split()
        and len(options) == 1
        and "disabled" not in options[0],
        blocked,
    )
    data = decode(row["rowjson"], parse_float=Decimal)
    require(
        isinstance(data, dict)
        and row.get("data") == uid
        and data.get("txtUid") == uid
        and data.get("barcode") == product["barcode"]
        and str(data.get("userId", source)) == source
        and str(data.get("toUserId", destination)) == destination
        and str(data.get("rationPriceType", VALUATIONS[valuation])) == VALUATIONS[valuation]
        and data.get("MergeItem") is False
        and data.get("enableBatch") == data.get("enableSN") == 0
        and decimal(quote_number(data.get("stock"))) == decimal(product["stock"]),
        "TRANSFER_QUOTE_IDENTITY",
    )
    require(
        exchanges(data.get("productUnitExchangeList"), source, uid)
        == exchanges(product["productUnitExchangeList"], source, uid)
        and all(
            u.get("exchangeQuantity") == 1 and u.get("enable") == 1
            for u in data["productUnitExchangeList"]
        ),
        "TRANSFER_QUOTE_UNIT",
    )
    field = "lastBuyPrice" if valuation == "last" else "buyPrice"
    require(
        data.get("missingSpecifiedRationPrice") is False
        and data.get("orderPrice") is not None
        and data.get(field) is not None,
        "TRANSFER_COST_UNAVAILABLE",
    )
    price = cost({"cost": quote_number(data["orderPrice"])})
    require(price == decimal(quote_number(data[field])), "TRANSFER_COST_MISMATCH")
    return price


def workflow(ctx, source):
    result = ctx.read.post("/StockFlow/LoadUserProcessSetting", {"userId": source, "processType": 5})
    flags = (result.get("wf") or {}).get("StockFlowOut")
    require(isinstance(flags, dict), "TRANSFER_WORKFLOW_UNVERIFIED")
    require(flags.get("ConfirmStockOut") == flags.get("ConfirmStockIn") == 1, "COMBINED_WORKFLOW")


def check_confirmation_control(ctx, doc, dispatch):
    """The list's confirmation controls are scoped to a particular pending document."""
    doc_id = positive(doc["id"])
    result = ctx.read.post("/StockFlow/LoadStockFlow", {"id": doc_id})
    model = result["model"]
    require(
        positive(model["id"]) == doc_id
        and str(model["stockflowTypeNumber"]) == str(doc["stockflowTypeNumber"])
        and result["hasProductAreaAuth"] is False
        and not result["detailData"]["hasSFItemArea"],
        "TRANSFER_CONFIRM_SCOPE",
    )
    button = "btnConfirmStockFlowOutAndCreateStockFlowIn" if dispatch else "btnConfirmStockFlowIn"
    controls = [a for a in Form(result["view"]).tags if button in a.get("class", "").split()]
    require(
        len(controls) == 1
        and controls[0].get("data") == doc_id
        and "disabled" not in controls[0]
        and "disabled" not in controls[0]["class"].split(),
        "DISPATCH_CONTROL_UNAVAILABLE" if dispatch else "RECEIPT_CONTROL_UNAVAILABLE",
    )


def paired(ctx, source, destination, oid, lines, left, right):
    outward = flow(ctx, oid, source, (13,))
    require(outward.get("confirmationRequired") is True, "COMBINED_WORKFLOW")
    require(
        str(outward["nextStockFlowUserId"]) == destination
        and not outward.get("productPurchaseId")
        and not outward.get("IsMultipleRation"),
        "TRANSFER_DESTINATION",
    )
    # Existing documents are valued at their original cost, never a fresh quote.
    for item in outward["stockFlowItems"]:
        code = item["barcode"]
        require(code in lines, "FLOW_LINES")
        if "cost" not in lines[code]:
            lines[code]["cost"] = str(cost({"cost": item["buyPrice"]}))
    verify_items(outward, left, lines)
    inbound = None
    if outward["confirmed"]:
        inbound = flow(ctx, positive(outward["nextStockFlowId"]), destination, (12, 15))
        require(inbound.get("confirmationRequired") is True, "COMBINED_WORKFLOW")
        require(
            str(inbound["prevStockFlowId"]) == oid
            and not inbound.get("productPurchaseId")
            and outward["orderNumber"] == inbound["orderNumber"],
            "TRANSFER_LINK",
        )
        verify_items(inbound, right, lines)
    else:
        require(str(outward.get("nextStockFlowId")) in ("None", "0"), "UNEXPECTED_INBOUND")
    return outward, inbound


def state(outward, inbound):
    return {
        "outId": positive(outward["id"]),
        "outUid": positive(outward["uid"]),
        "number": outward["orderNumber"],
        "dispatched": bool(outward["confirmed"]),
        "inId": positive(inbound["id"]) if inbound else None,
        "received": bool(inbound and inbound["confirmed"]),
    }


def stock_state(left, right):
    return {
        code: {
            "uid": positive(p["uid"]),
            "sourceId": positive(p["id"]),
            "destinationId": positive(right[code]["id"]),
            "sourceStock": str(decimal(p["stock"])),
            "destinationStock": str(decimal(right[code]["stock"])),
            "destinationEnabled": bool(right[code]["enable"]),
            "destinationStockSource": right[code]["stockSource"],
            "destinationStockConcealed": right[code].get("stockConcealed", False),
            "unit": p["baseUnitName"],
            "ordinarySingleUnit": True,
        }
        for code, p in left.items()
    }


def transfer(ctx):
    job = ctx.job
    action = ctx.action
    base = "action source destination lines"
    if action == "transfer.create":
        shape(job, base + " key reference valuation", "days")
        require(job["valuation"] in ("last", "average"), "VALUATION")
        require(len(string(job["reference"], 80)) >= 4, "DOCUMENT_REFERENCE")
    elif action == "transfer.inspect":
        shape(job, base + " outId", "days")
    else:
        shape(
            job,
            base + " key outId outUid number" + (" inId" if action == "transfer.receive" else ""),
            "days",
        )
    source, destination = ctx.store(job["source"]), ctx.store(job["destination"])
    require(source != destination, "SAME_STORE")
    lines = {code: dict(line) for code, line in items(job).items()}
    tasks = []
    for code, line in lines.items():
        shape(line, "barcode quantity", "cost sourceRef destinationRef")
        quantities(line, False)
        if "cost" in line:
            cost(line)
        for store, key in ((source, "sourceRef"), (destination, "destinationRef")):
            ref = line.get(key, {})
            shape(ref, "", "id uid")
            tasks.append((store, dict(ref, barcode=code)))

    # The London actor owns all three submissions. Only the document and ledger scopes vary.
    def products(c):
        return product_reads(c.read, tasks, transfer_product)

    if action == "transfer.create":
        snapshots, _, _, text = independent(
            ctx,
            products,
            lambda c: workflow(c, source),
            lambda c: duplicate(c, source, job["reference"]),
            lambda c: c.read.request("/StockFlow/StockFlowOut"),
        )
    elif action == "transfer.inspect":
        snapshots = products(ctx)
    else:
        snapshots, _ = independent(ctx, products, lambda c: workflow(c, source))
    left, right = dict(zip(lines, snapshots[::2])), dict(zip(lines, snapshots[1::2]))
    require(len({positive(p["uid"]) for p in left.values()}) == len(lines), "DUPLICATE_PRODUCT")
    for code, line in lines.items():
        qty = line["quantity"]
        require(left[code]["enable"] == 1, "SOURCE_PRODUCT_DISABLED")
        require(
            positive(left[code]["uid"]) == positive(right[code]["uid"])
            and left[code]["baseUnitName"] == right[code]["baseUnitName"]
            and string(left[code]["name"], 512) == right[code]["name"],
            "CROSS_STORE_SKU",
        )
        if action in ("transfer.create", "transfer.dispatch"):
            require(decimal(left[code]["stock"]) >= qty, "INSUFFICIENT_STOCK")
    if action == "transfer.create":
        form = Form(text)
        uid = positive(form.field("stockFlowUid")["value"])
        require(form.field("hasPriceAuth").get("value") == "True", "TRANSFER_COST_PERMISSION")
        confirm_out = variable(text, "cfgAuthData").get("confirmOut") is True
        button = single(
            [
                a
                for a in form.tags
                if a.get("data-flag") == "1" and "btnCreateStockFlowOut" in a.get("class", "").split()
            ],
            "TRANSFER_BUTTON",
        )
        require(
            button["data"] == "1" and "data-next" not in button and "disabled" not in button,
            "COMBINED_WORKFLOW",
        )
        for selector, store in (("storeOutOptions", source), ("storeInOptions", destination)):
            require(store in {str(r["value"]) for r in variable(text, selector)}, "TRANSFER_SELECTOR")
        order = {
            "id": 0,
            "uid": uid,
            "fromUserId": source,
            "toUserId": destination,
            "stockflowTypeNumber": "13",
            "remarks": job["reference"] + " [" + ctx.key + "]",
            "needCorfirm": "1",
            "ProductAreaUid": None,
            "CreatedDateTime": None,
            "SFTagMappingList": [],
            "rationPriceType": VALUATIONS[job["valuation"]],
            "items": [],
        }
        for code, line in lines.items():
            # New unlinked transfer. The form omits originalStockFlowId and preserves zero amounts.
            price = native_quote(
                ctx, left[code], destination, job["valuation"], not right[code]["enable"]
            )
            if "cost" in line:
                require(cost(line) == price, "TRANSFER_COST_CHANGED")
            line["cost"] = str(price)
            order["items"].append(
                {
                    "barcode": code,
                    "quantity": str(line["quantity"]),
                    "buyPrice": str(price),
                    "ItemAmount": str(amount(line["quantity"], price)),
                    "missingSpecifiedRationPrice": False,
                    "productUnitExchange": base_unit(left[code]),
                    "productBatchDropItems": [],
                    "remark": "",
                }
            )
        preview = {
            "lines": len(lines),
            "items": order["items"],
            "stage": "submit_only",
            "valuation": job["valuation"],
            "total": str(sum(Decimal(item["ItemAmount"]) for item in order["items"])),
            "costSource": "native.orderPrice",
            "stock": stock_state(left, right),
            "workflow": {"confirmOut": True, "confirmIn": True, "formConfirmOutAuth": confirm_out},
        }
        if not ctx.apply:
            return preview
        require(ctx.preview == preview, "CONCURRENT_CHANGE")

        def created(reply):
            records, after_left, after_right = independent(
                ctx,
                lambda c: listing(c, source),
                lambda c: check_stock(c, left, lines, 0, lookup=transfer_product),
                lambda c: check_stock(c, right, lines, 0, lookup=transfer_product),
            )
            oid = single(
                [
                    i
                    for i, r in records.items()
                    if ctx.key in r["备注"] and r["attrs"]["data-typenumber"] == "13"
                ],
                "OUTBOUND_LOOKUP",
            )
            out, inbound = paired(ctx, source, destination, oid, lines, left, right)
            require(
                str(out["uid"]) == uid
                and not out["confirmed"]
                and ctx.key in out["remarks"]
                and str(out["stockFlowExt"]["rationPriceType"]) == order["rationPriceType"],
                "OUTBOUND_STATE",
            )
            return dict(state(out, inbound), stock=stock_state(after_left, after_right))

        return ctx.write(
            action,
            ctx.parent,
            {
                "stockOrderJson": encode(order),
                "updateOriginalStockFlowId": True,
                "checkSpecifiedRationPrice": True,
                "sceneId": "",
            },
            created,
            outUid=uid,
        )

    oid = identity(job["outId"])
    out, inbound = paired(ctx, source, destination, oid, lines, left, right)
    native_type = str((out.get("stockFlowExt") or {}).get("rationPriceType"))
    valuation = single([k for k, v in VALUATIONS.items() if v == native_type], "VALUATION")
    preview = dict(
        state(out, inbound),
        valuation=valuation,
        stock=stock_state(left, right),
        quantities={code: line["quantity"] for code, line in lines.items()},
        costs={code: str(cost(line)) for code, line in lines.items()},
        total=str(sum(amount(line["quantity"], cost(line)) for line in lines.values())),
    )
    if action == "transfer.inspect":
        verified = []
        if out["confirmed"]:
            number = check_ledger(ctx, left, lines, -1, out)
            preview["flowNumber"] = number
            verified.append(job["source"])
            if inbound["confirmed"]:
                require(check_ledger(ctx, right, lines, 1, inbound, out) == number, "TRANSFER_DOCUMENT")
                verified.append(job["destination"])
        return dict(preview, ledgersVerified=verified)
    require(
        positive(out["uid"]) == identity(job["outUid"]) and out["orderNumber"] == string(job["number"]),
        "OUTBOUND_IDENTITY",
    )
    dispatch = action == "transfer.dispatch"
    if dispatch:
        require(not out["confirmed"] and inbound is None, "ALREADY_DISPATCHED")
        form = {"stockFlowOutId": oid}
    else:
        require(
            inbound and positive(inbound["id"]) == identity(job["inId"]) and not inbound["confirmed"],
            "INBOUND_IDENTITY_OR_RECEIVED",
        )
        preview["flowNumber"] = check_ledger(ctx, left, lines, -1, out)
        form = {"stockFlowId": job["inId"]}
    for code, p in right.items():
        if not p["enable"]:
            native_quote(ctx, left[code], destination, valuation, True)
    check_confirmation_control(ctx, out if dispatch else inbound, dispatch)
    preview["confirmationControl"] = "dispatch" if dispatch else "receive"
    if not ctx.apply:
        return preview
    require(ctx.preview == preview, "CONCURRENT_CHANGE")
    require(
        paired(ctx, source, destination, oid, lines, left, right) == (out, inbound), "CONCURRENT_CHANGE"
    )

    def verified(reply):
        current, arrived = paired(ctx, source, destination, oid, lines, left, right)
        require(
            positive(current["uid"]) == job["outUid"]
            and current["orderNumber"] == job["number"]
            and str(current["stockFlowExt"]["rationPriceType"]) == native_type
            and current["confirmed"] == 1
            and arrived
            and arrived["confirmed"] == int(not dispatch),
            "TRANSFER_STATE",
        )
        if not dispatch:
            require(positive(arrived["id"]) == job["inId"], "INBOUND_CHANGED")
        checks = [
            lambda c: check_ledger(c, left, lines, -1, current),
            lambda c: check_stock(c, left, lines, -1 if dispatch else 0, lookup=transfer_product),
            lambda c: check_stock(c, right, lines, 0 if dispatch else 1, lookup=transfer_product),
        ]
        if not dispatch:
            checks.append(lambda c: check_ledger(c, right, lines, 1, arrived, current))
        sn, after_left, after_right, *receipts = independent(ctx, *checks)
        require(dispatch or receipts == [sn], "TRANSFER_DOCUMENT")
        return dict(state(current, arrived), flowNumber=sn, stock=stock_state(after_left, after_right))

    return ctx.write(
        action,
        ctx.parent,
        form,
        verified,
        outId=oid,
        stock={code: str(p["stock"]) for code, p in (left if dispatch else right).items()},
    )
