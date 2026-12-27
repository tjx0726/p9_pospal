"""Stock-only corrections. Save related variants together without recreating case links."""

from collections import Counter
from datetime import timedelta

from ..stock_evidence import disabled_stock
from .catalog import read_product, writable_product
from .core import decimal, encode, identity, now, positive, require, shape, string
from .stock import base_unit, items

VARIANT_ROUTE = "/Product/SaveProducts"


def quantity(n, minimum=0):
    require(type(n) is int and minimum <= n <= 99999999, "WHOLE_UNITS_REQUIRED")
    return n


def snapshot(ctx, store, line):
    ref = {k: identity(line[k]) for k in ("id", "uid")}
    dto = read_product(ctx.read, dict(ref, userId=store))
    p = dto["product"]
    require(p["barcode"] == line["barcode"] and p["enable"] in (0, 1), "PRODUCT_IDENTITY")
    if p["enable"] == 0:
        p = dict(p, stock=disabled_stock(ctx.read.post, p))
    require(
        not dto.get("mulColorSizeProducts")
        and not any(
            p.get(k)
            for k in (
                "enableBatch",
                "enableSN",
                "ignoreStock",
                "noStock",
                "isCaseProduct",
                "isEnableVirtualStock",
                "TotalProductBatchCurrentStock",
            )
        )
        and str(p.get("StockProductUid", p["uid"])) == ref["uid"],
        "SPECIAL_STOCK_UNIT",
    )
    base_unit(p)
    peers = {
        positive(r["productTxtUid"]): (positive(r["productId"]), string(r["barcode"]))
        for r in dto.get("moreSpecProducts") or []
    }
    orders = dto.get("specProductOrders") or []
    spu = p.get("spu") or ""
    # Ordinary products created in the back office can echo their barcode as SPU.
    if spu == p["barcode"] and not p.get("attribute5"):
        spu = ""
    if spu or peers or orders or p.get("UseSpec") or p.get("specNum"):
        require(
            spu
            and spu == p.get("attribute5")
            and len(peers) == len(dto.get("moreSpecProducts") or [])
            and ref["uid"] not in peers
            and peers,
            "SPEC_GROUP",
        )
        members = {**peers, ref["uid"]: (ref["id"], p["barcode"])}
        require(
            sorted(r["Barcode"] for r in orders) == sorted(code for _, code in members.values())
            and len({code for _, code in members.values()}) == len(members),
            "SPEC_ORDER",
        )
    else:
        members = {}
    links = dto.get("caseproductItems") or []
    for link in links:
        require(
            positive(link["userId"]) == store
            and positive(link["caseItemProductUid"]) == ref["uid"]
            and positive(link["caseProductUid"]) != ref["uid"]
            and decimal(link["caseItemProductQuantity"]) > 0,
            "CASE_LINK",
        )
    data = {
        "supplierName": "",
        "productionDate": "",
        "noStock": 0,
        "customerPrice": 0,
        "description": "",
        **p,
    }
    if data.get("productCommonAttribute") is None:
        data["productCommonAttribute"] = {}
    suppliers = p.get("supplierRangeList") or []
    extended = suppliers and not (len(suppliers) == 1 and suppliers[0].get("fromProductDefault"))
    if extended:
        require(
            all(
                not r["fromProductDefault"]
                and r["sourceType"] == 1
                and positive(r["userId"]) == store
                and positive(r["productUid"]) == ref["uid"]
                and positive(r["supplierUid"]) == positive(r["supplierTxtUid"])
                for r in suppliers
            )
            and [(str(r["supplierUid"]), r["supplierName"]) for r in suppliers if r["isDefault"] == 1]
            == [(str(p["supplierUid"]), data["supplierName"])],
            "SUPPLIER_RANGE_UNVERIFIED",
        )
    data["supplierRangeList"] = []
    fields = writable_product(data, allow_unitless=True)
    if extended:
        fields["supplierRangeList"] = suppliers
    for k in ("customerPrice", "productCommonAttribute", "description"):
        if p.get(k) is None:
            fields[k] = None
    return fields, {"spu": spu, "members": members, "orders": orders, "links": links}


def history(ctx, store, row, window):
    result = ctx.read.post(
        "/Inventory/LoadStockChangeHistory",
        dict(window, userId=store, barcode=row["barcode"], changeType="allStockChange"),
    )
    logs = result.get("stockChangeLogs")
    require(isinstance(logs, list), "HISTORY_CONTRACT")
    edits = Counter()
    for r in logs:
        require(
            str(r.get("userId", store)) == store
            and r.get("barcode", row["barcode"]) == row["barcode"]
            and str(r.get("productUid")) in ("0", row["uid"]),
            "HISTORY_SCOPE",
        )
        if r["changeType"] == "editStock":
            edits[(string(r["dateTime"]), decimal(r["exactStock"]))] += 1
    return edits


def submit(ctx, store, group):
    changed = [entry for entry in group if entry[0]["before"] != entry[0]["after"]]
    structure = group[0][2]
    if structure["spu"]:
        order = [r["Barcode"] for r in structure["orders"]]
        changed.sort(key=lambda entry: order.index(entry[0]["barcode"]))
    today = now().date()
    window = {
        "beginDateTime": (today - timedelta(days=1)).strftime("%Y.%m.%d 00:00"),
        "endDateTime": (today + timedelta(days=2)).strftime("%Y.%m.%d 23:59"),
    }
    prior = {row["uid"]: history(ctx, store, row, window) for row, _, _ in changed}
    for row, fields, meta in group:
        require(snapshot(ctx, store, row) == (fields, meta), "CONCURRENT_CHANGE")
    products = [dict(fields, stock=row["after"]) for row, fields, _ in changed]
    if structure["spu"]:
        form = {
            "productsJson": encode(products),
            "specProductOrders": encode(structure["orders"]),
            "caseproductsJson": "[]",
            "isMulColorSize": False,
        }
    else:
        form = {"productJson": encode(products[0])}

    def verify(reply):
        if not structure["spu"] and reply.get("productUid") is not None:
            require(positive(reply["productUid"]) == changed[0][0]["uid"], "PRODUCT_UID")
        results = []
        for row, fields, meta in group:
            fresh, links = snapshot(ctx, store, row)
            require(links == meta and fresh == dict(fields, stock=row["after"]), "PRODUCT_READBACK")
            if row["before"] != row["after"]:
                old = prior[row["uid"]]
                current = history(ctx, store, row, window)
                delta = list((current - old).elements())
                require(
                    not old - current and len(delta) == 1 and delta[0][1] == row["after"],
                    "STOCK_EDIT_HISTORY",
                )
                results.append(dict(row, editStockAt=delta[0][0]))
        return {"changes": results}

    return ctx.write(ctx.action, store, form, verify, changes=[r for r, _, _ in changed])


def correct(ctx):
    job = ctx.job
    count = ctx.action == "stocktake.apply"
    shape(job, "action key store reason lines" + (" method" if count else ""))
    string(job["reason"], 160)
    if count:
        require(job["method"] in ("delta", "replace"), "COUNT_METHOD")
    store = ctx.store(job["store"])
    groups = {}
    rows = []
    for line in items(job).values():
        shape(line, "barcode id uid expected " + ("book counted" if count else "quantity"))
        fields, meta = snapshot(ctx, store, line)
        before = quantity(line["expected"], -99999999)
        require(decimal(fields["stock"]) == before, "STOCK_CHANGED")
        row = {k: line[k] for k in ("barcode", "id", "uid")}
        if count:
            diff = quantity(line["counted"]) - quantity(line["book"], -99999999)
            row.update(book=line["book"], counted=line["counted"], variance=diff)
            target = quantity(before + diff if job["method"] == "delta" else line["counted"])
        else:
            target = quantity(line["quantity"])
        row.update(
            before=before,
            after=target,
            enabled=fields["enable"],
            unit=fields["baseUnitName"],
            specGroup=meta["spu"],
            caseLinks=[
                {"uid": positive(r["caseProductUid"]), "quantity": str(r["caseItemProductQuantity"])}
                for r in meta["links"]
            ],
        )
        rows.append(row)
        key = ("spec", meta["spu"]) if meta["spu"] else ("single", row["uid"])
        group = groups.setdefault(key, [])
        if group:
            require(all(group[0][2][k] == meta[k] for k in ("members", "orders")), "SPEC_GROUP_CHANGED")
        group.append((row, fields, meta))
    for k in ("uid", "id"):
        require(len({r[k] for r in rows}) == len(rows), "DUPLICATE_PRODUCT")
    membership = {}
    for key, group in groups.items():
        for uid in group[0][2]["members"] or [group[0][0]["uid"]]:
            require(membership.setdefault(uid, key) == key, "SPEC_GROUP_CHANGED")
    pending = [g for g in groups.values() if any(r["before"] != r["after"] for r, _, _ in g)]
    report = {
        "changes": rows,
        "changed": sum(r["before"] != r["after"] for r in rows),
        "submissions": len(pending),
    }
    if not ctx.apply:
        return report
    require(report == ctx.preview, "CONCURRENT_CHANGE")
    if count:
        ctx.record("counted", method=job["method"], reason=job["reason"], changes=rows)
    results = []
    for group in pending:
        result = submit(ctx, store, group)
        results.append(result)
        require(
            not result["responseUncertain"] or len(results) == len(pending),
            "RECONCILE_BEFORE_CONTINUING",
        )
    return dict(report, results=results, verified=True)
