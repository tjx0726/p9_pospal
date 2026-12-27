"""Zero-stock SKU creation and additive chain copy, based on p9_skills product_variants."""

from ..skill.pricing import money
from .catalog import (
    barcode_seeds,
    checked_product,
    find_exact,
    member_prices,
    product_detail,
    seed,
    writable_product,
)
from .core import decimal, encode, identity, positive, require, shape, single, string
from .directory import binding
from .merchandising import codes, make_new, ordinary, unclaimed, verify_codes


def peers(dto):
    refs = [seed(dto["product"])]
    for r in dto["moreSpecProducts"]:
        refs.append(
            {
                "id": positive(r["productId"]),
                "uid": positive(r["productTxtUid"]),
                "barcode": string(r["barcode"]),
            }
        )
    require(
        1 < len(refs) <= 100
        and all(len({r[k] for r in refs}) == len(refs) for k in ("uid", "id", "barcode")),
        "SPEC_MEMBERS",
    )
    return sorted(refs, key=lambda r: r["uid"])


def group(ctx, store, ref):
    shape(ref, "barcode id uid")
    dto = product_detail(ctx.read, store, ref)
    refs = peers(dto)
    rows = {}
    for r in refs:
        detail = dto if r == ref else product_detail(ctx.read, store, r)
        p = checked_product(detail, store, r["barcode"])
        require(
            peers(detail) == refs
            and detail.get("caseproductItems") == []
            and not detail.get("mulColorSizeProducts"),
            "SPEC_RELATIONS",
        )
        require(
            p.get("attribute5")
            and p.get("attribute5") == dto["product"]["attribute5"]
            and str(p.get("attribute7")) in ("0", "1"),
            "SPEC_GROUP",
        )
        rows[r["uid"]] = writable_product(p, allow_unitless=True)
    single([r for r in rows.values() if str(r["attribute7"]) == "1"], "DEFAULT_SPEC_REQUIRED")
    return rows


def summary(rows):
    return [
        {
            "id": r["id"],
            "barcode": r["barcode"],
            "uid": uid,
            "specification": r["attribute6"],
            "default": str(r["attribute7"]) == "1",
            "buyPrice": str(r["buyPrice"]),
            "sellPrice": r["sellPrice"],
            "stock": str(r["stock"]),
            "unit": r["baseUnitName"],
        }
        for uid, r in rows.items()
    ]


def new_variant(source, spec):
    shape(spec, "sourceUid barcode name specification retailPrice memberPrices", "pinyin buyPrice")
    tiers = spec["memberPrices"]
    require(isinstance(tiers, list), "MEMBER_SCHEMA")
    for t in tiers:
        shape(t, "categoryUid price", "salable")
        identity(t["categoryUid"])
    known = {x["categoryUid"] for x in source["customerPrices"] if "categoryUid" in x}
    prices = member_prices(tiers)
    require(all(t["categoryUid"] in known for t in prices), "UNVERIFIED_MEMBER_CATEGORY")
    price = money(spec["retailPrice"])
    cost = decimal(spec.get("buyPrice", source["buyPrice"]))
    require(cost >= 0 and cost.as_tuple().exponent >= -6, "COST")
    return dict(
        source,
        id="0",
        barcode=string(spec["barcode"]),
        name=string(spec["name"]),
        attribute6=string(spec["specification"]),
        attribute7="0",
        stock=0,
        enable=1,
        maxStock="",
        minStock="",
        buyPrice=str(cost),
        sellPrice=price,
        sellPrice2=price,
        customerPrice=price,
        customerPrices=prices,
        isCustomerDiscount=0,
        productExtBarcodes=[],
        pinyin=string(spec.get("pinyin", ""), 120, True),
    )


def manage(ctx):
    job = ctx.job
    store = ctx.store(job["store"])
    actor = ctx.parent
    copying = ctx.action == "variant.copy"
    initial = ctx.action == "variant.group"
    existing = {}
    expected = {}
    if initial:
        shape(job, "action key store template groupKey products")
        shape(job["template"], "id uid barcode")
        template = ordinary(ctx, actor, job["template"])
        key = string(job["groupKey"], 13)
        require(len(key) == 13 and key.isascii() and key.isdigit(), "GROUP_KEY")
        require(isinstance(job["products"], list) and 2 <= len(job["products"]) <= 50, "SPEC_COUNT")
        new = []
        for i, fields in enumerate(job["products"]):
            fields = dict(fields)
            spec = string(fields.pop("specification"))
            row = make_new(template, fields)
            known = {
                t["categoryUid"]
                for t in member_prices(template["customerPrices"])
                if "categoryUid" in t
            }
            require(
                all(t["categoryUid"] in known for t in row["customerPrices"]),
                "UNVERIFIED_MEMBER_CATEGORY",
            )
            new.append(dict(row, attribute5=key, attribute6=spec, attribute7="1" if i == 0 else "0"))
        submit = new
    else:
        rows = group(ctx, actor, job["source"])
        key = rows[job["source"]["uid"]]["attribute5"]
        if ctx.action == "variant.inspect":
            shape(job, "action store source")
            return {"groupKey": key, "members": summary(rows)}
        if copying:
            shape(job, "action key store source uids", "target")
            uids = job["uids"]
            require(
                isinstance(uids, list)
                and uids
                and len(set(uids)) == len(uids)
                and set(uids) <= rows.keys(),
                "SPEC_SELECTION",
            )
            if "target" in job:
                existing = group(ctx, store, job["target"])
                require(existing.keys() == rows.keys() - set(uids), "SPEC_TARGET_MEMBERS")
                for uid, r in existing.items():
                    require(
                        all(
                            r[k] == rows[uid][k]
                            for k in ("barcode", "attribute5", "attribute6", "attribute7")
                        ),
                        "SPEC_TARGET_GROUP",
                    )
            else:
                require(set(uids) == rows.keys(), "FULL_GROUP_REQUIRED")
            new = []
            submit = []
            for uid in sorted(uids, key=lambda u: str(rows[u]["attribute7"]) != "1"):
                source = rows[uid]
                require(all("categoryUid" in p for p in source["customerPrices"]), "PERSONAL_PRICE")
                out = dict(source, id="0", stock=0)
                if existing:
                    target = existing[job["target"]["uid"]]
                    require(target["baseUnitName"] == source["baseUnitName"], "TARGET_UNIT")
                    out["buyPrice"] = target["buyPrice"]
                else:
                    require(not out["productUnitExchangeList"], "TARGET_UNIT")
                submit.append(out)
                row = dict(out, userId=store)
                if existing:
                    row["productUnitExchangeList"] = target["productUnitExchangeList"]
                new.append(row)
                expected[row["barcode"]] = uid
        else:
            shape(job, "action key store source specifications")
            existing = rows
            specs = job["specifications"]
            require(isinstance(specs, list) and 1 <= len(specs) <= 50, "SPEC_COUNT")
            new = []
            for spec in specs:
                uid = identity(spec["sourceUid"])
                require(uid in rows, "SPEC_SOURCE")
                new.append(new_variant(rows[uid], spec))
            default = single(
                [r for r in rows.values() if str(r["attribute7"]) == "1"], "DEFAULT_SPEC_REQUIRED"
            )
            submit = [default, *new]
    if not existing:
        for flag in (0, 1):
            require(not barcode_seeds(ctx.read, store, key, flag), "GROUP_KEY_IN_USE")
    labels = [string(r["attribute6"]).casefold() for r in [*existing.values(), *new]]
    require(len(labels) == len(set(labels)) and len(labels) <= 100, "DUPLICATE_SPEC")
    unclaimed(ctx.read, [store], [code for r in new for code in codes(r)])
    bindings = {}
    for row in new:
        pair = (row["categoryUid"], row["supplierUid"])
        if pair not in bindings:
            keys = {k: row[k] for k in ("categoryUid", "supplierUid")}
            binding(ctx, store, keys)
            bindings[pair] = keys
        keys = bindings[pair]
        require(all(row[k] == v for k, v in keys.items()), "TARGET_BINDING")
    report = {
        "store": job["store"],
        "groupKey": key,
        "existing": summary(existing),
        "new": [
            {
                k: r[k]
                for k in (
                    "barcode",
                    "name",
                    "attribute6",
                    "attribute7",
                    "buyPrice",
                    "sellPrice",
                    "customerPrices",
                    "stock",
                    "baseUnitName",
                )
            }
            for r in new
        ],
    }
    if not ctx.apply:
        return report
    require(report == ctx.preview, "CONCURRENT_CHANGE")
    form = {"productsJson": encode(submit), "caseproductsJson": "[]", "specProductOrders": "[]"}
    if copying:
        form.update(fromUserId=actor, userId=store)
    else:
        form.update(isMulColorSize=False)

    def verify(reply):
        dto = single(find_exact(ctx.read, store, new[0]["barcode"]), "SPEC_LOOKUP")
        actual = group(ctx, store, seed(dto["product"]))
        require(
            len(actual) == len(existing) + len(new)
            and all(actual.get(k) == v for k, v in existing.items()),
            "SPEC_EXISTING_CHANGED",
        )
        created = []
        for wanted in new:
            uid = single(
                [u for u, r in actual.items() if r["barcode"] == wanted["barcode"]], "SPEC_LOOKUP"
            )
            got = actual[uid]
            require(uid not in existing and uid == expected.get(wanted["barcode"], uid), "SPEC_UID")
            for field, value in wanted.items():
                if field == "id":
                    continue
                if field in ("buyPrice", "stock"):
                    require(decimal(got[field]) == decimal(value), "SPEC_PRICE_STOCK")
                else:
                    require(got.get(field) == value, "SPEC_READBACK")
            verify_codes(ctx, store, wanted, uid)
            created.append({"id": got["id"], "uid": uid, "barcode": got["barcode"]})
        if copying:
            require(group(ctx, actor, job["source"]) == rows, "SOURCE_CHANGED")
        if initial:
            require(ordinary(ctx, actor, job["template"]) == template, "SOURCE_CHANGED")
        return dict(report, created=created)

    return ctx.write(
        ctx.action, actor, form, verify, groupKey=key, barcodes=[r["barcode"] for r in new]
    )
