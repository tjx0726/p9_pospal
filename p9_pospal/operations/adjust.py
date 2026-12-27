"""Scoped ordinary-product barcode changes."""

from .catalog import find_exact, product, projection, seed
from .core import encode, require, shape, string
from .stock import base_unit, items


def prepare(ctx, store, line):
    shape(line, "barcode id uid newBarcode")
    original = product(ctx.read, store, {k: line[k] for k in ("barcode", "id", "uid")})
    base_unit(original)
    before = projection(original)
    code = string(line["newBarcode"])
    require(
        code != original["barcode"]
        and all(a["extBarcode"] != code for a in original["productExtBarcodes"])
        and not find_exact(ctx.read, store, code),
        "BARCODE_IN_USE",
    )
    return before, dict(before, barcode=code), dict(seed(original), newBarcode=code)


def adjust(ctx):
    job = ctx.job
    require(ctx.action == "product.barcode", "JOB_ACTION")
    shape(job, "action key store reason lines")
    string(job["reason"], 160)
    store = ctx.store(job["store"])
    rows = items(job)
    require(len(rows) == 1, "SINGLE_PRODUCT")
    line = next(iter(rows.values()))
    before, after, row = prepare(ctx, store, line)
    report = {"changes": [row], "changed": 1}
    if not ctx.apply:
        return report
    require(prepare(ctx, store, line) == (before, after, row), "CONCURRENT_CHANGE")

    def verify(reply):
        if reply.get("productUid") is not None:
            require(str(reply["productUid"]) == row["uid"], "PRODUCT_UID")
        ref = dict(seed(row), barcode=after["barcode"])
        fresh = product(ctx.read, store, ref)
        require(projection(fresh) == after, "PRODUCT_READBACK")
        matches = find_exact(ctx.read, store, ref["barcode"])
        require(
            len(matches) == 1
            and seed(matches[0]["product"]) == ref
            and not find_exact(ctx.read, store, row["barcode"]),
            "BARCODE_READBACK",
        )
        return row

    result = ctx.write(ctx.action, store, {"productJson": encode(after)}, verify, **row)
    return dict(report, results=[result], verified=True)
