"""Disable an explicit set of ordinary products and complete variant groups in one store."""

from ..stock_evidence import disabled_stock
from .catalog import checked_product, product_detail, seed
from .core import decimal, encode, require, shape, string
from .merchandising import checked_ordinary
from .variants import peers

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
    groups = {}
    selected = {ref["uid"]: ref for ref in lines}
    for ref in lines:
        dto = product_detail(ctx.read, store, ref)
        spec = {}
        if dto.get("moreSpecProducts"):
            p = checked_product(dto, store, ref["barcode"])
            key = string(p["attribute5"])
            require(
                p.get("spu") == key
                and str(p.get("attribute7")) in ("0", "1")
                and not dto.get("caseproductItems")
                and not dto.get("mulColorSizeProducts"),
                "SPEC_RELATIONS",
            )
            members = peers(dto)
            require(all(selected.get(m["uid"]) == m for m in members), "FULL_GROUP_REQUIRED")
            group = groups.setdefault(key, {"members": members, "seen": [], "defaults": 0})
            require(group["members"] == members, "SPEC_GROUP_CHANGED")
            group["seen"].append(ref["uid"])
            spec = {
                "groupKey": key,
                "specification": string(p["attribute6"]),
                "default": str(p["attribute7"]) == "1",
            }
            group["defaults"] += int(spec["default"])
        else:
            p = checked_ordinary(dto, store, ref["barcode"])
        require(seed(p) == ref, "PRODUCT_IDENTITY")
        auth = ctx.read.post(CHECK, {"productId": ref["id"]})
        require(auth.get("successed") is True, "DISABLE_DENIED")
        changes.append(dict(ref, name=p["name"], stock=str(decimal(p["stock"])), enable=0, **spec))
    for group in groups.values():
        require(sorted(group["seen"]) == [m["uid"] for m in group["members"]], "SPEC_GROUP_CHANGED")
        require(group["defaults"] == 1, "DEFAULT_SPEC_REQUIRED")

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
                if "groupKey" in row:
                    require(
                        p.get("attribute5") == row["groupKey"]
                        and p.get("attribute6") == row["specification"]
                        and str(p.get("attribute7")) == str(int(row["default"])),
                        "SPEC_GROUP_CHANGED",
                    )
                require(
                    decimal(disabled_stock(ctx.read.post, p)) == decimal(row["stock"]), "STOCK_CHANGED"
                )
                verified.append(ref["uid"])
        require(verified == uids, "DISABLE_INCOMPLETE")
        return dict(report, changed=len(verified))

    return ctx.write(ctx.action, store, form, verify, productUids=uids)
