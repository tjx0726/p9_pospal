"""Store-specific category and supplier forms. Never expose settlement details."""

import hashlib

from .. import routes
from ..skill.web import exact_id
from .core import Form, decode, encode, identity, positive, require, shape, single, string

FIND = "/Supplier/FindSupplier"
LIST = "/Supplier/LoadSuppliers"
CATEGORY_UID = "/Category/CreateCategoryUid"
CONTACT = ("name", "pinyin", "linkman", "tel", "email", "address", "remarks")
BANK = ("bankName", "bankAccountName", "bankAccount", "taxpayerRegisterNumber", "invoiceTitle")
FLAGS = (
    "enable",
    "canEditPrice",
    "isAllowReplaceProduct",
    "isAllowCreateProductRequest",
    "isAllowCreateShelvingApply",
    "isAllowCreateContractApply",
)


def suppliers(reply, store):
    rows = reply.get("suppliersJson")
    if isinstance(rows, str):
        rows = decode(rows)
    require(isinstance(rows, list), "SUPPLIER_LIST")
    result = {}
    for row in rows:
        require(positive(row["userId"]) == store, "SUPPLIER_SCOPE")
        uid = positive(row["uid"])
        require(uid not in result, "SUPPLIER_DUPLICATE")
        result[uid] = {
            "uid": uid,
            "id": positive(row["id"]),
            "name": string(row["name"]),
            "number": row.get("number"),
        }
        if result[uid]["number"] is not None:
            string(result[uid]["number"])
    require(len({r["id"] for r in result.values()}) == len(result), "SUPPLIER_DUPLICATE")
    return result


def categories(ctx, store):
    rows = ctx.read.post(routes.CATEGORY, {"userId": store})["categorys"]
    result = {}
    for row in rows:
        uid = positive(row["uid"])
        require(positive(row["userId"]) == store and uid not in result, "CATEGORY_SCOPE")
        result[uid] = {
            "uid": uid,
            "name": string(row["name"]),
            "parentUid": exact_id(row.get("parentUid") or 0),
            "mnemonicCode": row.get("mnemonicCode") or "",
        }
    return result


def binding(ctx, store, fields):
    if "supplierUid" in fields:
        uid = identity(fields["supplierUid"])
        rows = suppliers(ctx.read.post(routes.SUPPLIER, {"userId": store}), store)
        require(uid in rows, "SUPPLIER_NOT_FOUND")
        fields["supplierName"] = rows[uid]["name"]
    if "categoryUid" in fields:
        uid = identity(fields["categoryUid"])
        rows = categories(ctx, store)
        require(uid in rows, "CATEGORY_NOT_FOUND")
        fields["categoryName"] = rows[uid]["name"]


def category(ctx):
    job = ctx.job
    store = ctx.store(job["store"])
    create = ctx.action == "category.create"
    delete = ctx.action == "category.delete"
    shape(
        job, "action store key name " + ("parentUid" if create else "uid" if delete else "uid newName")
    )
    rows = categories(ctx, store)
    name = string(job["name"])
    uid = None if create else identity(job["uid"])
    if create:
        parent = job["parentUid"]
        require(parent == "0" or identity(parent) in rows, "CATEGORY_PARENT")
    else:
        require(uid in rows and rows[uid]["name"] == name, "CATEGORY_CHANGED")
        parent = rows[uid]["parentUid"]
    parent_name = rows[parent]["name"] if parent != "0" else ""
    if parent_name:
        single([r for r in rows.values() if r["name"] == parent_name], "AMBIGUOUS_PARENT")
    target = string(job.get("newName", name))
    if delete:
        require(not any(r["parentUid"] == uid for r in rows.values()), "CATEGORY_HAS_CHILDREN")
        for flag in (0, 1):
            form = {
                "userId": store,
                "enable": flag,
                "categorysJson": encode([uid]),
                "groupBySpu": False,
                "supplierUid": "",
                "productTagUidsJson": "[]",
                "keyword": "",
            }
            count = ctx.read.post("/Product/LoadProductSummary", form)["totalRecord"]
            require(type(count) is int and count == 0, "CATEGORY_NOT_EMPTY")
    else:
        require(
            not any(r["name"].casefold() == target.casefold() for r in rows.values()),
            "CATEGORY_NAME_IN_USE",
        )
    report = {
        "name": name,
        "parentUid": parent,
        "parentName": parent_name,
        "newName": None if delete else target,
        "uid": uid,
    }
    if not ctx.apply:
        return report
    require(report == ctx.preview, "CATEGORY_CHANGED")
    form = {"userId": store, "getSyncStores": True}
    if delete:
        form.update(categoryUidsJson=encode([uid]))
    elif create:
        form.update(categoryName=name, parentCategoryName=parent_name, categoryType=0, mnemonicCode="")
    else:
        form.update(
            categoryUid=uid,
            newCategoryName=target,
            parentCategoryName=parent_name,
            mnemonicCode=rows[uid]["mnemonicCode"],
        )

    def verify(reply):
        nonlocal uid
        if create:
            saved = categories(ctx, store)
            uid = single(
                [
                    key
                    for key, r in saved.items()
                    if key not in rows and r["name"] == name and r["parentUid"] == parent
                ],
                "CATEGORY_LOOKUP",
            )
            require(positive(reply.get("allocatedUid")) == uid, "CATEGORY_UID")
        expected = dict(rows)
        if delete:
            del expected[uid]
        else:
            expected[uid] = dict(
                rows.get(uid, {"mnemonicCode": ""}), uid=uid, name=target, parentUid=parent
            )
        require((saved if create else categories(ctx, store)) == expected, "CATEGORY_READBACK")
        return dict(report, uid=uid)

    return ctx.write(ctx.action, store, form, verify, categoryUid=uid)


def supplier_detail(ctx, store, sid):
    reply = ctx.read.post(FIND, {"id": sid})
    row = decode(reply["supplierJson"])
    require(positive(row["userId"]) == store and positive(row["id"]) == sid, "SUPPLIER_SCOPE")
    ext = reply.get("supplierExt")
    require(
        isinstance(ext, dict)
        and positive(ext.get("userId", store)) == store
        and positive(ext.get("supplierUid", row["uid"])) == positive(row["uid"]),
        "SUPPLIER_EXTENSION",
    )
    return row, ext


def supplier_payload(store, number, fields):
    shape(fields, "name", " ".join(CONTACT[1:]))
    data = {k: string(fields.get(k, ""), 500 if k == "remarks" else 120, k != "name") for k in CONTACT}
    return dict(
        data,
        id=0,
        userId=store,
        number=number,
        enable=1,
        gender="男",
        promotionPayment=1,
        businessMode="0",
        deliveryFee=0,
        fixedRebate=0,
        supplierExt=dict(dict.fromkeys(BANK, ""), userId=store, settlementType="2", settlementValue=""),
        supplierStore=dict(dict.fromkeys(FLAGS, 0), supplierAccount=""),
    )


def supplier_form(row, ext):
    require(
        str(row["businessMode"]) == "0" and not row.get("productSupplierRangeList"), "SPECIAL_SUPPLIER"
    )
    link = row.get("supplierStore")
    require(
        not link
        or (
            link.get("enable") == 0
            and not link.get("supplierAccount")
            and not link.get("supplierUserId")
        ),
        "LINKED_SUPPLIER",
    )
    data = {
        k: row[k]
        for k in (
            *CONTACT,
            "gender",
            "id",
            "enable",
            "number",
            "promotionPayment",
            "businessMode",
            "deliveryFee",
            "fixedRebate",
        )
    }
    data["businessMode"] = str(data["businessMode"])
    settlement = str(ext["settlementType"])
    # The web form omits the unused value for per-order settlement.
    require(settlement == "2" or "settlementValue" in ext, "SUPPLIER_SETTLEMENT")
    data["supplierExt"] = {k: ext[k] for k in BANK}
    data["supplierExt"].update(
        settlementType=settlement, settlementValue=ext.get("settlementValue", "")
    )
    if "inputTaxRate" in ext:
        data["supplierExt"]["inputTaxRate"] = ext["inputTaxRate"]
    data["supplierStore"] = dict(
        {k: link[k] for k in FLAGS} if link else dict.fromkeys(FLAGS, 0), supplierAccount=""
    )
    require(
        not any("*" in str(v) for v in [*data["supplierExt"].values(), data["tel"], data["email"]]),
        "MASKED_SUPPLIER",
    )
    return data


def supplier(ctx):
    job = ctx.job
    store = ctx.store(job["store"])
    create = ctx.action == "supplier.create"
    toggle = ctx.action == "supplier.enable"
    inspect = ctx.action == "supplier.inspect"
    shape(
        job,
        "action store "
        + ("" if inspect else "number key ")
        + ("" if create else "id uid ")
        + ("" if inspect else "enable" if toggle else "set"),
        "number" if inspect else "",
    )
    number = string(job["number"]) if "number" in job else None
    if create:
        data = supplier_payload(store, number, job["set"])
        before = None
    else:
        sid, uid = identity(job["id"]), identity(job["uid"])
        row, ext = supplier_detail(ctx, store, sid)
        require(
            positive(row["uid"]) == uid and (number is None or row["number"] == number),
            "SUPPLIER_CHANGED",
        )
        if inspect:
            return {k: str(row[k]) for k in ("id", "uid", "number", "name", "enable", "businessMode")}
        before = supplier_form(row, ext)
        data = dict(before)
        if toggle:
            require(type(job["enable"]) is int and job["enable"] in (0, 1), "SUPPLIER_ENABLE")
            data["enable"] = job["enable"]
        else:
            shape(job["set"], "", " ".join(CONTACT))
            for k, v in job["set"].items():
                data[k] = string(v, 500 if k == "remarks" else 120, k != "name")
        require(data != before, "NO_CHANGE")
    if create or data["name"] != before["name"]:
        for flag in (0, 1):
            for term in {number, data["name"]}:
                view = ctx.read.post(
                    LIST,
                    {
                        "userId": store,
                        "supplierEnable": flag,
                        "businessMode": "",
                        "keyword": term,
                        "orderColumn": "",
                        "asc": True,
                    },
                )["view"]
                require(
                    isinstance(view, str) and "<" in view and "signin" not in view.lower(),
                    "SUPPLIER_SEARCH",
                )
                table = Form(view)
                require("table" in view.lower() or table.rows, "SUPPLIER_SEARCH")
                for attrs, cells in table.rows:
                    if "data" in attrs and (create or attrs["data"] != sid):
                        require(
                            not any(
                                v.casefold() in (number.casefold(), data["name"].casefold())
                                for v in cells
                            ),
                            "SUPPLIER_IN_USE",
                        )
        listing = suppliers(ctx.read.post(routes.SUPPLIER, {"userId": store}), store)
        require(
            not any(
                (create or v["id"] != sid)
                and (v["name"].casefold() == data["name"].casefold() or v["number"] == number)
                for v in listing.values()
            ),
            "SUPPLIER_IN_USE",
        )
    report = {
        "number": number,
        "name": data["name"],
        "fields": sorted(job.get("set", {"enable": 1})),
        "enable": data["enable"],
        "baseline": hashlib.sha256(encode(before).encode()).hexdigest(),
    }
    if not ctx.apply:
        return report
    require(ctx.preview == report, "SUPPLIER_CHANGED")

    def verify(reply):
        if create:
            entries = suppliers(ctx.read.post(routes.SUPPLIER, {"userId": store}), store)
            match = single(
                [r for r in entries.values() if r["name"] == data["name"]], "SUPPLIER_LOOKUP"
            )
            actual = match["id"]
            require(positive(reply.get("supplierId", actual)) == actual, "SUPPLIER_ID")
        else:
            actual = sid
        fresh, extension = supplier_detail(ctx, store, actual)
        actual_uid = positive(fresh["uid"])
        require(actual_uid == (match["uid"] if create else uid), "SUPPLIER_UID")
        expected = dict(data, id=fresh["id"])
        if create:
            expected.pop("userId")
            expected["supplierExt"] = dict(expected["supplierExt"])
            expected["supplierExt"].pop("userId")
        require(supplier_form(fresh, extension) == expected, "SUPPLIER_READBACK")
        return dict(report, id=actual, uid=actual_uid)

    form = (
        {"id": sid, "enable": data["enable"]}
        if toggle
        else {"supplierJson": encode(data), "getSyncStores": True}
    )
    return ctx.write(ctx.action, store, form, verify)
