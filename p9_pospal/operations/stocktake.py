"""Generate a native history document from a summarized PosPal stocktaking scheme."""

from datetime import date

from ..skill.web import QueryError
from .core import Form, decimal, identity, positive, require, shape, single, string

SUMMARY = "/Stocktaking/SummaryStocktakingSchemeListV2"
LIST = "/Stocktaking/ListStocktakingSchemeListByPageV2"
DRAWER = "/Stocktaking/GetStocktakingSchemeDrawerData"
CONFIRM = "/Stocktaking/GetStocktakingCompletionConfirm"
FINISH = "/Stocktaking/FinishStocktaking"


def scheme(ctx, store):
    job = ctx.job
    day = string(job["createdDate"], 10)
    try:
        require(date.fromisoformat(day).isoformat() == day, "SCHEME_DATE")
    except ValueError:
        raise QueryError("SCHEME_DATE") from None
    number = string(job["schemeNumber"])
    filters = {
        "userId": store,
        "beginDatetime": day,
        "endDatetime": day + " 23:59:59",
        "stockTakingType": "",
        "status": "",
        "keyword": "",
    }
    count = ctx.read.post(SUMMARY, filters)["totalRecord"]
    require(type(count) is int and 0 < count <= 3000, "SCHEME_LIST")
    rows = {}
    for start in range(0, count, 10):
        page = ctx.read.post(LIST, dict(filters, pageIndex=start // 10 + 1, pageSize=10))
        records = [a for a, _ in Form(page["contentView"]).rows if "data-uid" in a]
        require(len(records) == min(count - start, 10), "SCHEME_LIST_COVERAGE")
        for row in records:
            uid = identity(row["data-uid"])
            require(row["data-userid"] == store and uid not in rows, "SCHEME_SCOPE")
            rows[uid] = row
    uid = single([k for k, v in rows.items() if v["data-plan-order-no"] == number], "SCHEME_NUMBER")
    if "schemeUid" in job:
        require(uid == identity(job["schemeUid"]), "SCHEME_UID")
    require(rows[uid]["data-status"] in ("3", "4"), "SCHEME_NOT_SUMMARIZED")
    return {"schemeUserId": store, "schemeUid": uid}, int(rows[uid]["data-status"])


def details(ctx, ref, status):
    lines = {}
    page = 1
    total = history = None
    while True:
        result = ctx.read.post(
            DRAWER,
            dict(
                ref,
                viewType="products",
                pageIndex=page,
                pageSize=10,
                dataType=0,
                keyword="",
                orderColumn="",
                asc=True,
                taskStatus="",
                taskUid="",
            ),
        )
        require(result["status"] == status and result["canViewStock"] is True, "SCHEME_STATE")
        if page == 1:
            total = result["totalRecord"]
            history = result.get("history")
            require(type(total) is int and 0 < total <= 10000, "SCHEME_SIZE")
        require(result["totalRecord"] == total and result.get("history") == history, "SCHEME_CHANGED")
        rows = result["rows"]
        require(len(rows) == min(total - len(lines), 10), "SCHEME_COVERAGE")
        for item in rows:
            uid = positive(item["ProductUid"])
            require(
                uid not in lines and not item.get("IsBatchProduct") and not item.get("Batches"),
                "SCHEME_COMPLEX_OR_DUPLICATE",
            )
            stock = decimal(item["Stock"])
            require(item["Quantity"] is not None, "SCHEME_PENDING")
            quantity = decimal(item["Quantity"])
            require(
                quantity >= 0 and decimal(item["Difference"]) == quantity - stock, "SCHEME_VARIANCE"
            )
            lines[uid] = {
                "barcode": string(item["Barcode"]),
                "book": format(stock.normalize(), "f"),
                "counted": format(quantity.normalize(), "f"),
                "variance": format((quantity - stock).normalize(), "f"),
            }
        if len(lines) == total:
            break
        page += 1
    report = {"schemeUid": ref["schemeUid"], "schemeNumber": ctx.job["schemeNumber"], "lines": lines}
    if status == 4:
        require(isinstance(history, dict), "MISSING_STOCKTAKE_DOCUMENT")
        return dict(
            report,
            state="document_created",
            stockTakingId=positive(history["id"]),
            orderNo=string(history["orderNo"]),
            auditStatus=history.get("statusName"),
        )
    require(not history, "EXISTING_STOCKTAKE_DOCUMENT")
    counts = ctx.read.post(CONFIRM, ref)
    expected = {
        "totalCount": total,
        "pendingCount": 0,
        "profitCount": sum(decimal(x["variance"]) > 0 for x in lines.values()),
        "lossCount": sum(decimal(x["variance"]) < 0 for x in lines.values()),
    }
    require(
        all(type(counts[k]) is int and counts[k] == n for k, n in expected.items()), "SCHEME_COUNTS"
    )
    require(type(counts["requiresAudit"]) is bool, "SCHEME_AUDIT_UNKNOWN")
    return dict(
        report,
        state="summarized",
        counts=expected,
        workflow="audit" if counts["requiresAudit"] else "direct",
    )


def native(ctx):
    job = ctx.job
    inspect = ctx.action == "stocktake.inspect"
    fields = "action store createdDate schemeNumber"
    shape(job, fields if inspect else fields + " key schemeUid workflow")
    store = ctx.store(job["store"])
    ref, status = scheme(ctx, store)
    if not inspect:
        require(status == 3, "SCHEME_ALREADY_FINISHED")
    before = details(ctx, ref, status)
    if inspect:
        return before
    require(before["workflow"] == job["workflow"], "SCHEME_AUDIT_CHANGED")
    if not ctx.apply:
        return before
    require(before == ctx.preview, "SCHEME_CHANGED")

    def verify(reply):
        require(not reply.get("requiresOriginalStockConfirmation"), "ORIGINAL_STOCK_MISMATCH")
        if "hasStockTakingAuditAuth" in reply:
            require(
                reply["hasStockTakingAuditAuth"] is (job["workflow"] == "audit"), "SCHEME_AUDIT_CHANGED"
            )
        fresh, state = scheme(ctx, store)
        require(fresh == ref and state == 4, "SCHEME_NOT_FINISHED")
        after = details(ctx, fresh, state)
        require(after["lines"] == before["lines"], "SCHEME_READBACK")
        return dict(after, workflow=job["workflow"])

    form = dict(ref, useSoftOriginalStockCheck=True, confirmOriginalStockMismatch=False)
    return ctx.write(
        ctx.action, store, form, verify, schemeUid=ref["schemeUid"], schemeNumber=job["schemeNumber"]
    )
