"""Disable an explicit set of ordinary products in one store."""

from ..stock_evidence import disabled_stock
from .catalog import product_detail, seed
from .core import decimal, encode, require, shape, string
from .merchandising import ordinary

CHECK = "/Product/CheckDataForDisableProductAuth"


def disable(ctx):
    job = ctx.job
    shape(job, "action key store reason lines")
    store = ctx.store(job["store"])
    reason = string(job["reason"], 160)
    lines = job["lines"]
    require(isinstance(lines, list) and 1 <= len(lines) <= 100, "LINE_COUNT")
    for line in lines:
        shape(line, "id uid barcode")
    for key in ("id", "uid", "barcode"):
        require(len({string(line[key]) for line in lines}) == len(lines), "DUPLICATE_PRODUCT")

    changes = []
    for ref in lines:
        p = ordinary(ctx, store, ref)
        require(seed(p) == ref, "PRODUCT_IDENTITY")
        auth = ctx.read.post(CHECK, {"productId": ref["id"]})
        require(auth.get("successed") is True, "DISABLE_DENIED")
        changes.append(dict(ref, name=p["name"], stock=str(decimal(p["stock"])), enable=0))

    report = {"store": job["store"], "reason": reason, "changes": changes}
    if not ctx.apply:
        return report
    require(ctx.preview == report, "CONCURRENT_CHANGE")
    uids = [row["uid"] for row in changes]
    form = {
        "productRange.userId": store,
        "productRange.fromUserId": store,
        "productRange.isAddvancedSearch": False,
        "productRange.isUpdateAllProduct": False,
        "productRange.productUidsJson": encode(uids),
        "productRange.enable": 1,
        "productRange.UpdateAllType": 1,
        "enable": 0,
    }

    def verify(reply):
        verified = []
        for ref, row in zip(lines, changes):
            p = product_detail(ctx.read, store, ref)["product"]
            if seed(p) == ref and p["enable"] == 0 and p["name"] == row["name"]:
                require(
                    decimal(disabled_stock(ctx.read.post, p)) == decimal(row["stock"]), "STOCK_CHANGED"
                )
                verified.append(ref["uid"])
        require(verified == uids, "DISABLE_INCOMPLETE")
        return dict(report, changed=len(verified))

    return ctx.write(ctx.action, store, form, verify, productUids=uids)
