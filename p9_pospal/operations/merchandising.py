"""Ordinary product maintenance, adapted from p9_skills@1e80ec7 ops_catalog."""

from ..skill.pricing import money
from .catalog import (
    checked_product,
    find_exact,
    member_prices,
    product_detail,
    projection,
    seed,
)
from .core import decimal, encode, identity, positive, product_reads, require, shape, single, string
from .directory import binding


def unclaimed(api, stores, codes):
    require(len(set(codes)) == len(codes), "DUPLICATE_BARCODE")
    tasks = [(store, string(code)) for store in stores for code in codes]
    require(not any(product_reads(api, tasks, find_exact)), "BARCODE_IN_USE")


def aliases(values):
    require(isinstance(values, list) and len(values) <= 40, "ALIAS_INPUT")
    return [string(v) for v in values]


def make_new(template, fields):
    shape(
        fields,
        "name barcode buyPrice sellPrice sellPrice2 customerPrice",
        "description pinyin aliases customerPrices",
    )
    source = projection(template) if template else {"baseUnitName": "", "productUnitExchangeList": []}
    require(not source["productUnitExchangeList"] and not source["baseUnitName"], "UNIT_TEMPLATE")
    # Whitelist the few shared choices. Never inherit a description, SKU, image, brand or stock.
    out = {
        k: source[k]
        for k in (
            "userId",
            "categoryUid",
            "categoryName",
            "supplierUid",
            "supplierName",
            "isCustomerDiscount",
            "baseUnitName",
        )
        if k in source
    }
    tiers = fields.get("customerPrices", [])
    for tier in tiers:
        shape(tier, "categoryUid price")
        identity(tier["categoryUid"])
    out.update(
        id="0",
        enable=1,
        name=string(fields["name"]),
        barcode=string(fields["barcode"]),
        stock=0,
        noStock=0,
        maxStock="",
        minStock="",
        productionDate="",
        shelfLife="",
        description=string(fields.get("description", ""), 2000, True),
        pinyin=string(fields.get("pinyin", ""), 120, True),
        productExtBarcodes=[{"extBarcode": c} for c in aliases(fields.get("aliases", []))],
        productCommonAttribute={},
        productTags=[],
        productimages=[],
        supplierRangeList=[],
        customerPrices=member_prices(tiers),
        productUnitExchangeList=[],
    )
    for k in ("sellPrice", "sellPrice2", "customerPrice"):
        out[k] = money(fields[k])
    cost = decimal(fields["buyPrice"])
    require(cost >= 0 and cost.as_tuple().exponent >= -6, "COST")
    out["buyPrice"] = str(fields["buyPrice"])
    return out


def check_product(p, expected):
    check_projection(projection(p), expected)


def check_projection(actual, expected):
    for k, value in expected.items():
        if k == "id" and value == "0":
            continue
        if k in ("stock", "buyPrice", "sellPrice", "customerPrice", "sellPrice2") and value is not None:
            require(decimal(actual[k]) == decimal(value), "PRODUCT_VALUE")
        elif k == "productExtBarcodes":
            require(
                sorted(i["extBarcode"] for i in actual[k]) == sorted(i["extBarcode"] for i in value),
                "ALIAS_READBACK",
            )
        elif k == "productCommonAttribute" and expected["id"] == "0" and not value:
            require(
                not actual[k].get("brandUid") or str(actual[k]["brandUid"]) == "0", "UNEXPECTED_BRAND"
            )
        else:
            require(actual.get(k) == value, "PRODUCT_READBACK")


def ordinary(ctx, store, ref):
    return checked_ordinary(product_detail(ctx.read, store, ref), store, ref["barcode"])


def checked_ordinary(dto, store, barcode):
    require(
        not any(
            dto.get(k)
            for k in (
                "moreSpecProducts",
                "caseproductItems",
                "mulColorSizeProducts",
                "specProductOrders",
            )
        )
        and dto["product"].get("spu") in (None, "", dto["product"]["barcode"])
        and not dto["product"].get("UseSpec")
        and not dto["product"].get("specNum")
        and not (dto["product"].get("spu") and dto["product"].get("attribute5")),
        "USE_PRODUCT_VARIANTS",
    )
    return checked_product(dto, store, barcode)


def codes(row):
    return [row["barcode"], *(x["extBarcode"] for x in row["productExtBarcodes"])]


def changed_fields(ctx, store, out, changes):
    shape(
        changes, "", "name description pinyin buyPrice categoryUid supplierUid addAliases removeAliases"
    )
    for k in changes.keys() & {"name", "description", "pinyin"}:
        out[k] = string(changes[k], 2000 if k == "description" else 120, k != "name")
    if "buyPrice" in changes:
        cost = decimal(changes["buyPrice"])
        require(cost >= 0 and cost.as_tuple().exponent >= -6, "COST")
        out["buyPrice"] = str(cost)
    bindings = {k: changes[k] for k in ("categoryUid", "supplierUid") if k in changes}
    binding(ctx, store, bindings)
    out.update(bindings)
    additions = aliases(changes.get("addAliases", []))
    removed = aliases(changes.get("removeAliases", []))
    current = codes(out)[1:]
    require(len(set(removed)) == len(removed) and set(removed) <= set(current), "UNKNOWN_ALIAS")
    require(not set(additions).intersection(codes(out)), "BARCODE_IN_USE")
    unclaimed(ctx.read, [store], additions)
    out["productExtBarcodes"] = [
        {"extBarcode": c} for c in aliases([x for x in current if x not in removed] + additions)
    ]


def verify_codes(ctx, store, out, uid):
    for code in codes(out):
        match = single(find_exact(ctx.read, store, code), "BARCODE_READBACK")["product"]
        require(
            positive(match["uid"]) == uid and match["barcode"] == out["barcode"], "BARCODE_READBACK"
        )


def manage(ctx):
    job = ctx.job
    store = ctx.store(job["store"])
    create = ctx.action == "product.create"
    copying = ctx.action == "product.copy"
    key = "template" if create else "source" if copying else "target"
    actor = ctx.parent
    direct = create and "template" not in job
    if direct:
        shape(job, "action key store product isCustomerDiscount")
        require(
            type(job["isCustomerDiscount"]) is int and job["isCustomerDiscount"] in (0, 1),
            "DISCOUNT_MODE",
        )
        original = None
        before = {"customerPrices": []}
    else:
        shape(job, "action key store " + key + (" product" if create else "" if copying else " set"))
        shape(job[key], "id uid barcode")
        original = ordinary(ctx, actor, job[key])
        before = projection(original)
    if create:
        fields = dict(job["product"])
        bindings = {k: fields.pop(k) for k in ("categoryUid", "supplierUid") if k in fields}
        out = make_new(original, fields)
        known = {t["categoryUid"] for t in before["customerPrices"] if "categoryUid" in t}
        require(
            all(t["categoryUid"] in known for t in out["customerPrices"]), "UNVERIFIED_MEMBER_CATEGORY"
        )
        out.update(bindings)
        if direct:
            require(set(bindings) == {"categoryUid", "supplierUid"}, "PRODUCT_BINDINGS")
            out.update(userId=store, isCustomerDiscount=job["isCustomerDiscount"])
    elif copying:
        require(
            actor != store and not before["productUnitExchangeList"] and not before["baseUnitName"],
            "COPY_SCOPE",
        )
        require(all("categoryUid" in t for t in before["customerPrices"]), "PERSONAL_PRICE")
        out = dict(before, id="0", stock=0)
    else:
        out = dict(before)
        changed_fields(ctx, store, out, job["set"])
        require(before != out, "NO_CHANGE")
    if create or copying:
        binding(ctx, store, out)
        unclaimed(ctx.read, [store], codes(out))
    fields = {k: v for k, v in out.items() if create or copying or v != before.get(k)}
    report = {
        "store": job["store"],
        "source": None if direct else seed(original),
        "name": out["name"],
        "barcode": out["barcode"],
        "stock": str(out["stock"]),
        "categoryUid": out["categoryUid"],
        "supplierUid": out["supplierUid"],
        "changes": {
            k: v
            for k, v in fields.items()
            if k
            in (
                "name",
                "barcode",
                "buyPrice",
                "sellPrice",
                "customerPrice",
                "sellPrice2",
                "customerPrices",
                "productExtBarcodes",
                "categoryName",
                "supplierName",
                "description",
                "pinyin",
            )
        },
    }
    if not ctx.apply:
        return report
    require(
        ctx.preview == report and (direct or projection(ordinary(ctx, actor, job[key])) == before),
        "CONCURRENT_CHANGE",
    )
    form = (
        {
            "productsJson": encode([out]),
            "caseproductsJson": "[]",
            "specProductOrders": "[]",
            "fromUserId": actor,
            "userId": store,
        }
        if copying
        else {"productJson": encode(out)}
    )

    def verify(reply):
        p = ordinary(ctx, store, {"barcode": out["barcode"]})
        uid = positive(p["uid"])
        if not direct:
            same_uid = uid == positive(original["uid"])
            require(same_uid == (not create), "PRODUCT_UID")
        require(positive(reply.get("productUid", uid)) == uid, "PRODUCT_UID")
        check_product(p, dict(out, userId=store))
        verify_codes(ctx, store, out, uid)
        for code in job.get("set", {}).get("removeAliases", []):
            require(not find_exact(ctx.read, store, code), "ALIAS_READBACK")
        if copying or (create and not direct):
            require(projection(ordinary(ctx, actor, job[key])) == before, "SOURCE_CHANGED")
        return dict(report, id=positive(p["id"]), uid=uid)

    return ctx.write(ctx.action, actor, form, verify, barcode=out["barcode"])
