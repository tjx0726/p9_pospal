# Adapted from P9 p9_skills@538ad7e, p9-pospal-web.
"""Read exact products, project native fields and manage London price schedules."""

import copy
import urllib.parse
from datetime import datetime, timedelta
from html import unescape
from zoneinfo import ZoneInfo

from ..skill.pricing import money, require, save_form
from ..skill.web import exact_id
from .core import (
    Form,
    decimal,
    identity,
    independent,
    now,
    positive,
    product_reads,
    shape,
    single,
    string,
    variable,
)

SCALARS = [
    "id",
    "enable",
    "userId",
    "barcode",
    "name",
    "categoryUid",
    "sellPrice",
    "buyPrice",
    "isCustomerDiscount",
    "customerPrice",
    "sellPrice2",
    "pinyin",
    "supplierUid",
    "productionDate",
    "shelfLife",
    "maxStock",
    "minStock",
    "description",
    "noStock",
    "stock",
    "baseUnitName",
]
UNIT_FIELDS = [
    "productUnitUid",
    "unitQuantity",
    "baseUnitQuantity",
    "isBase",
    "isRequest",
    "productUnitName",
]
EMPTY_NATIVE_FIELDS = {"shelfLife": "", "maxStock": "", "minStock": ""}


def member_prices(rows):
    """A string '0' is an absent individual UID, not a truthy customer binding."""
    result, seen = [], set()
    require(isinstance(rows, list), "MEMBER_SCHEMA")
    for row in rows:
        category = exact_id(row.get("categoryUid", "0"))
        customer = exact_id(row.get("customerUid", "0"))
        require((int(category) > 0) != (int(customer) > 0), "MEMBER_ASSOCIATION")
        key, uid = ("customerUid", customer) if customer != "0" else ("categoryUid", category)
        require(
            (key, uid) not in seen
            and type(row.get("salable", 1)) is int
            and row.get("salable", 1) in (0, 1),
            "MEMBER_ASSOCIATION",
        )
        seen.add((key, uid))
        result.append({key: uid, "price": money(row["price"]), "salable": int(row.get("salable", 1))})
    return sorted(result, key=lambda x: (x.get("categoryUid", ""), x.get("customerUid", "")))


def writable_product(product, *, allow_unitless=False):
    """The observed native ordinary-product projection, not a lookup DTO echo."""
    p = copy.deepcopy(product)
    require(all(k in p or k in EMPTY_NATIVE_FIELDS for k in SCALARS), "WRITABLE_SCHEMA")
    require(
        int(p["noStock"]) == 0
        and p.get("attribute9") in (None, "")
        and p.get("attribute8") in (None, "", "0", 0)
        and not p.get("IsBigProduct")
        and not p.get("IsCaseItemProduct")
        and not p.get("isPassPromotionProduct")
        and not p.get("BindPassProductNames")
        and not p.get("IsBindTakeAway"),
        "UNSUPPORTED_PRODUCT_MODEL",
    )
    require(
        not any(not r.get("fromProductDefault") for r in p.get("supplierRangeList", [])),
        "SUPPLIER_RANGE_UNVERIFIED",
    )
    result = {k: p.get(k, EMPTY_NATIVE_FIELDS.get(k)) for k in SCALARS}
    for key in ("maxStock", "minStock"):
        if result[key] is None:
            result[key] = ""
    for key in ("id", "userId", "categoryUid", "supplierUid"):
        result[key] = exact_id(result[key])
    result["categoryName"] = p["category"]["name"]
    result["supplierName"] = p["supplierName"]
    result["supplierRangeList"] = []
    result.update({f"attribute{n}": p[f"attribute{n}"] for n in range(1, 11) if f"attribute{n}" in p})
    common = p.get("productCommonAttribute")
    require(isinstance(common, dict), "WRITABLE_SCHEMA")
    result["productCommonAttribute"] = {
        k: v for k, v in common.items() if k not in {"id", "userId", "productUid", "brandTxtUid"}
    }
    if common.get("brandTxtUid") not in (None, "", "0", 0):
        result["productCommonAttribute"]["brandUid"] = positive(common["brandTxtUid"])
    result["customerPrices"] = member_prices(p["customerPrices"])
    require(
        isinstance(p["productUnitExchangeList"], list)
        and (p["productUnitExchangeList"] or (allow_unitless and p.get("baseUnitName") == "")),
        "UNIT_SCHEMA",
    )
    result["productUnitExchangeList"] = []
    for unit in p["productUnitExchangeList"]:
        require(all(k in unit for k in UNIT_FIELDS), "UNIT_SCHEMA")
        row = {k: unit[k] for k in UNIT_FIELDS}
        row["productUnitUid"] = positive(row["productUnitUid"])
        require(row["unitQuantity"] > 0 and row["baseUnitQuantity"] > 0, "UNIT_SCHEMA")
        result["productUnitExchangeList"].append({**row, "isTicket": -1, "isDiscard": -1})
    result["productTags"] = [{"uid": positive(t["uid"]), "name": t["name"]} for t in p["productTags"]]
    result["productimages"] = [
        {k: image[k] for k in ("path", "isCover")} for image in p["productimages"]
    ]
    result["productExtBarcodes"] = [
        {"extBarcode": row["extBarcode"]} for row in p["productExtBarcodes"]
    ]
    for key in ("sellPrice", "customerPrice", "sellPrice2"):
        result[key] = money(result[key])
    return result


def read_product(api, seed):
    result = api.post("/Product/FindProduct", {"productId": positive(seed["id"])})
    require(
        result.get("successed") is True and isinstance(result.get("product"), dict), "PRODUCT_CONTRACT"
    )
    product = result["product"]
    require(
        all(positive(product[k]) == positive(seed[k]) for k in ("id", "uid", "userId")),
        "PRODUCT_IDENTITY",
    )
    return result


def barcode_seeds(api, store, barcode, enable):
    form = {
        "userId": store,
        "groupBySpu": False,
        "categorysJson": "[]",
        "enable": enable,
        "supplierUid": "",
        "productTagUidsJson": "[]",
        "keyword": barcode,
    }
    summary = api.post("/Product/LoadProductSummary", form)
    count = summary.get("totalRecord")
    require(
        summary.get("successed") is True and type(count) is int and 0 <= count <= 2000,
        "BARCODE_COVERAGE",
    )
    seeds = []
    for index in range(1, (count + 99) // 100 + 1):
        reply = api.post(
            "/Product/LoadProductsByPage",
            {**form, "pageIndex": index, "pageSize": 100, "orderColumn": "", "asc": False},
        )
        require(
            reply.get("successed") is True and isinstance(reply.get("contentView"), str),
            "BARCODE_COVERAGE",
        )
        for attrs, _ in Form(reply["contentView"]).rows:
            if "data" in attrs and "data-uid" in attrs:
                seeds.append({"id": positive(attrs["data"]), "uid": positive(attrs["data-uid"])})
    require(len(seeds) == len({s["id"] for s in seeds}) == count, "BARCODE_COVERAGE")
    return seeds


def find_exact(api, store, barcode):
    return exact_matches(
        api, store, barcode, (barcode_seeds(api, store, barcode, flag) for flag in (1, 0))
    )


def exact_matches(api, store, barcode, groups):
    found, seen = [], {}
    for seeds in groups:
        for seed in seeds:
            if seed["id"] in seen:
                require(seen[seed["id"]] == seed["uid"], "PRODUCT_IDENTITY")
                continue
            seen[seed["id"]] = seed["uid"]
            result = read_product(api, {**seed, "userId": store})
            p = result["product"]
            if p["barcode"] == barcode or any(
                x["extBarcode"] == barcode for x in p["productExtBarcodes"]
            ):
                found.append(result)
    return found


def product_detail(api, store, ref):
    """Known ID+UID avoids the enabled/disabled paging round-trip."""
    shape(ref, "barcode", "id uid")
    code = string(ref["barcode"])
    require(("id" in ref) == ("uid" in ref), "PRODUCT_SEED")
    if "id" in ref:
        seed = {"id": identity(ref["id"]), "uid": identity(ref["uid"]), "userId": store}
        dto = read_product(api, seed)
    else:
        dto = single(find_exact(api, store, code), "PRODUCT_MATCH")
    require(dto["product"]["barcode"] == code, "PRODUCT_IDENTITY")
    return dto


def product(api, store, ref):
    return checked_product(product_detail(api, store, ref), store, ref["barcode"])


def checked_product(dto, store, code):
    p = dto["product"]
    require(str(p["userId"]) == store and p["barcode"] == code and p["enable"] == 1, "PRODUCT_IDENTITY")
    require(
        not any(
            p.get(k)
            for k in (
                "IsBigProduct",
                "IsCaseItemProduct",
                "enableBatch",
                "enableSN",
                "ignoreStock",
                "noStock",
                "isEnableVirtualStock",
            )
        )
        and str(p.get("StockProductUid", p["uid"])) == str(p["uid"]),
        "SPECIAL_STOCK_UNIT",
    )
    return p


def seed(p):
    return {k: str(p[k]) for k in ("barcode", "id", "uid")}


def projection(p):
    require(not p.get("UseSpec") and not p.get("specNum"), "USE_PRODUCT_VARIANTS")
    return writable_product(p, allow_unitless=True)


def price_row(p, line):
    uid = positive(p["uid"])
    old = money(p["sellPrice"])
    require(old == money(line["old"]) and decimal(old) > 0, "PRICE_CHANGED")
    tiers = member_prices(p["customerPrices"])
    require(all("categoryUid" in t and t["salable"] == 1 for t in tiers), "SPECIAL_TIER")
    changes = line.get("tiers", {})
    require(
        isinstance(changes, dict) and changes.keys() <= {t["categoryUid"] for t in tiers},
        "MISSING_TIER",
    )
    rows = [
        {
            "productUid": uid,
            "customerCategoryUid": t["categoryUid"],
            "price": money(changes.get(t["categoryUid"], t["price"])),
        }
        for t in tiers
    ]
    row = {
        "productUid": uid,
        "oldSellPrice": old,
        "presetPrice": money(line["price"]),
        "sellPrice2": money(p["sellPrice2"]),
        "priceLabel": None,
        "productCustomerPrices": rows,
    }
    row.update({t["customerCategoryUid"]: t["price"] for t in rows})
    return row


SCHEDULE_ZONE = ZoneInfo("Asia/Shanghai")


def schedule_clock(ctx):
    """Check the price form's own clock. This zone is specific to the P9 scheduler."""
    start = now().timestamp()
    page = ctx.read.request("/Product/ProductPriceScheduleOrder")
    stamp = variable(page, "dbRule")["createdDatetime"]
    server = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=SCHEDULE_ZONE)
    require(start - 60 <= server.timestamp() <= now().timestamp() + 60, "SCHEDULE_CLOCK_MISMATCH")
    return server


def schedule_times(value, *, future=True):
    wall = datetime.strptime(value, "%Y-%m-%d %H:%M")
    london = wall.replace(tzinfo=ZoneInfo("Europe/London"))
    require(london.utcoffset() == london.replace(fold=1).utcoffset(), "DST_TRANSITION")
    require(not future or london > now(), "FUTURE_LOCAL_TIME_REQUIRED")
    return london, london.astimezone(SCHEDULE_ZONE)


def schedule_list(ctx, instant):
    for when in {now().astimezone(SCHEDULE_ZONE).date(), instant.date()}:
        listing = ctx.read.post(
            "/Product/LoadProductPriceScheduleList",
            {
                "userId": ctx.parent,
                "beginDatetime": str(when - timedelta(days=2)) + " 00:00:00",
                "endDatetime": str(when + timedelta(days=2)) + " 23:59:59",
                "keyword": "",
            },
        )
        require(isinstance(listing.get("view"), str), "SCHEDULE_LIST")
        yield listing["view"]


def verify_schedule(saved, rid, parent, stores, when, key, discounts):
    require(
        positive(saved["id"]) == rid
        and positive(saved["userId"]) == parent
        and sorted(map(positive, saved["assignUserIds"])) == sorted(stores)
        and saved["state"] in (0, 1)
        and str(saved["executionType"]) == "1"
        and saved["executionTime"] == when
        and "[" + key + "]" in saved["remark"],
        "SCHEDULE_READBACK",
    )
    rows = saved["products"]
    require(len(rows) == len(discounts), "PRICE_COUNT")
    for d in discounts:
        r = single([r for r in rows if str(r["productTxtUid"]) == d["productUid"]], "PRICE_UID")
        require(
            money(r["presetPrice"]) == d["presetPrice"]
            and sorted(
                (positive(t["customerCategoryTxtUid"]), money(t["price"]))
                for t in r["productCustomerPrices"]
            )
            == sorted((t["customerCategoryUid"], t["price"]) for t in d["productCustomerPrices"]),
            "PRICE_VALUE",
        )


def price(ctx):
    job = ctx.job
    inspect = ctx.action == "price.inspect"
    shape(
        job, "action stores lines executeAt " + ("operationKey ruleId" if inspect else "key"), "remark"
    )
    if inspect:
        rid = identity(job["ruleId"])
        key = string(job["operationKey"], 64)
    require(isinstance(job["stores"], list) and job["stores"], "STORES")
    stores = [ctx.store(s) for s in job["stores"]]
    require(len(set(stores)) == len(stores), "STORE_SCOPE")
    local, instant = schedule_times(job["executeAt"], future=not inspect)
    require(isinstance(job["lines"], list) and 0 < len(job["lines"]) <= 100, "LINE_COUNT")
    discounts, tasks = [], []
    for line in job["lines"]:
        shape(line, "barcode old price", "tiers refs")
        refs = line.get("refs", {})
        require(isinstance(refs, dict) and refs.keys() <= set(job["stores"]), "STORE_SCOPE")
        for alias, store in zip(job["stores"], stores):
            ref = refs.get(alias, {})
            shape(ref, "", "id uid")
            tasks.append((store, dict(ref, barcode=line["barcode"])))
    if inspect:
        saved = ctx.read.post("/Product/FindProductPriceSchedule", {"ruleId": rid})["rule"]
        before = product_reads(ctx.read, tasks, product)
    else:
        before, server = independent(
            ctx, lambda c: product_reads(c.read, tasks, product), schedule_clock
        )
        require(instant > server, "FUTURE_LOCAL_TIME_REQUIRED")
    for n, line in enumerate(job["lines"]):
        entries = before[n * len(stores) : (n + 1) * len(stores)]
        if inspect and saved.get("state") == 1:
            # Compare every live store and every existing tier with the saved target.
            expected = line.get("tiers", {})
            require(isinstance(expected, dict), "MISSING_TIER")
            for p in entries:
                tiers = {
                    t["categoryUid"]: money(t["price"]) for t in member_prices(p["customerPrices"])
                }
                require(all(tiers.get(k) == money(v) for k, v in expected.items()), "LIVE_TIER_CHANGED")
            line = dict(line, old=line["price"])
        current = [price_row(p, line) for p in entries]
        require(all(row == current[0] for row in current), "DIFFERENT_STORE_PRICES")
        discounts.append(current[0])
    require(len({r["productUid"] for r in discounts}) == len(discounts), "DUPLICATE_PRODUCT")
    rule = {
        "id": "0",
        "userId": ctx.parent,
        "assignUserIds": stores,
        "executionType": "1",
        "executionTime": instant.strftime("%Y-%m-%d %H:%M:00"),
        "remark": (string(job.get("remark", ""), 120, True) + " [" + ctx.key + "]").strip(),
    }
    plan = {"rule": rule, "productDiscounts": discounts}
    report = {
        "stores": job["stores"],
        "lines": len(discounts),
        "executeAt": local.strftime("%Y-%m-%d %H:%M:00"),
        "timeZone": "Europe/London",
        "serverExecuteAt": rule["executionTime"],
        "serverZone": SCHEDULE_ZONE.key,
    }
    report["changes"] = [
        {
            "barcode": line["barcode"],
            "old": row["oldSellPrice"],
            "price": row["presetPrice"],
            "tiers": {r["customerCategoryUid"]: r["price"] for r in row["productCustomerPrices"]},
        }
        for line, row in zip(job["lines"], discounts)
    ]
    if inspect:
        verify_schedule(saved, rid, ctx.parent, stores, rule["executionTime"], key, discounts)
        return dict(
            report,
            ruleId=rid,
            state="executed" if saved["state"] == 1 else "scheduled",
            livePricesVerified=saved["state"] == 1,
        )
    if not ctx.apply:
        return report
    for html in schedule_list(ctx, instant):
        require(ctx.key not in unescape(html), "EXISTING_OPERATION")

    def verify(reply):
        if reply.get("ruleId"):
            rid = positive(reply["ruleId"])
        else:
            matches = {
                a["data"]
                for html in schedule_list(ctx, instant)
                for a, cells in Form(html).rows
                if "data" in a and any("[" + ctx.key + "]" in cell for cell in cells)
            }
            rid = positive(single(list(matches), "UNRESOLVED_SCHEDULE"))
        saved = ctx.read.post("/Product/FindProductPriceSchedule", {"ruleId": rid})["rule"]
        verify_schedule(saved, rid, ctx.parent, stores, rule["executionTime"], ctx.key, discounts)
        require(saved["state"] == 0, "SCHEDULE_READBACK")
        after = product_reads(ctx.read, [(str(p["userId"]), seed(p)) for p in before], product)
        for p, fresh in zip(before, after):
            require(
                all(
                    fresh.get(k) == p.get(k)
                    for k in (
                        "sellPrice",
                        "sellPrice2",
                        "customerPrices",
                        "customerPrice",
                        "buyPrice",
                        "stock",
                    )
                ),
                "EARLY_OR_CONCURRENT_CHANGE",
            )
        return dict(report, ruleId=rid, state="scheduled")

    fields = urllib.parse.parse_qsl(save_form(plan), keep_blank_values=True)
    require(instant > now(), "FUTURE_LOCAL_TIME_REQUIRED")
    return ctx.write(ctx.action, ctx.parent, fields, verify)
