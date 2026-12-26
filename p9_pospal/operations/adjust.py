"""Scoped ordinary-product changes and counted-stock reconciliation."""

from .catalog import find_exact, product, projection, seed
from .core import decimal, encode, require, shape, string
from .stock import base_unit, items


def quantity(n, minimum=0):
    require(type(n) is int and minimum <= n <= 99999999, "WHOLE_UNITS_REQUIRED")
    return n


def prepare(ctx, store, line):
    action = ctx.action
    fields = {
        "product.barcode": "newBarcode",
        "stock.set": "expected quantity",
        "stocktake.apply": "expected book counted",
    }
    shape(line, "barcode id uid " + fields[action])
    original = product(ctx.read, store, {k: line[k] for k in ("barcode", "id", "uid")})
    base_unit(original)
    before = projection(original)
    after = dict(before)
    change = dict(seed(original))
    if action == "product.barcode":
        code = string(line["newBarcode"])
        require(
            code != original["barcode"]
            and all(a["extBarcode"] != code for a in original["productExtBarcodes"]),
            "BARCODE_IN_USE",
        )
        require(not find_exact(ctx.read, store, code), "BARCODE_IN_USE")
        after["barcode"] = change["newBarcode"] = code
    else:
        current = quantity(line["expected"], -99999999)
        require(decimal(original["stock"]) == current, "STOCK_CHANGED")
        if action == "stock.set":
            target = quantity(line["quantity"])
        else:
            diff = quantity(line["counted"]) - quantity(line["book"], -99999999)
            change.update(book=line["book"], counted=line["counted"], variance=diff)
            target = quantity(current + diff if ctx.job["method"] == "delta" else line["counted"])
        change.update(before=current, after=target)
        after["stock"] = target
    return before, after, change


def adjust(ctx):
    job = ctx.job
    count = ctx.action == "stocktake.apply"
    shape(job, "action key store reason lines" + (" method" if count else ""))
    string(job["reason"], 160)
    if count:
        require(job["method"] in ("delta", "replace"), "COUNT_METHOD")
    store = ctx.store(job["store"])
    rows = items(job)
    require(count or len(rows) == 1, "SINGLE_PRODUCT")
    entries = [prepare(ctx, store, line) for line in rows.values()]
    require(len({row["uid"] for _, _, row in entries}) == len(entries), "DUPLICATE_PRODUCT")
    report = {"changes": [row for _, _, row in entries], "changed": sum(a != b for a, b, _ in entries)}
    if not ctx.apply:
        return report
    results = []
    if count:
        ctx.record("counted", method=job["method"], reason=job["reason"], changes=report["changes"])
    for before, after, row in entries:
        if before == after:
            continue
        require(prepare(ctx, store, rows[row["barcode"]]) == (before, after, row), "CONCURRENT_CHANGE")

        def verify(reply, row=row, after=after):
            if reply.get("productUid") is not None:
                require(str(reply["productUid"]) == row["uid"], "PRODUCT_UID")
            ref = dict(seed(row), barcode=after["barcode"])
            fresh = product(ctx.read, store, ref)
            require(projection(fresh) == after, "PRODUCT_READBACK")
            if ctx.action == "product.barcode":
                matches = find_exact(ctx.read, store, ref["barcode"])
                require(
                    len(matches) == 1
                    and seed(matches[0]["product"]) == ref
                    and not find_exact(ctx.read, store, row["barcode"]),
                    "BARCODE_READBACK",
                )
            return row

        result = ctx.write(ctx.action, store, {"productJson": encode(after)}, verify, **row)
        results.append(result)
        require(
            not result["responseUncertain"] or len(results) == report["changed"],
            "RECONCILE_BEFORE_CONTINUING",
        )
    return dict(report, results=results, verified=True)
