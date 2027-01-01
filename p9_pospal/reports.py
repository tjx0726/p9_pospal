"""Branch-scoped read models. Raw replies and credentials never cross this boundary."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from . import routes
from .profiles import normal
from .skill import web
from .skill.pricing import require
from .stores import STORES
from .tables import Table, number

# Display names seen in the branch selector and on native report rows. Exact matches only.
LABELS = {
    "CW": {"cw", "canarywharf", "p9cardgamecanarywharf"},
    "RR": {"rr", "romanroad", "bow", "p9cardgamebow", "p9cardgameromanroad"},
    "London": {"london", "p9cardgamelondon"},
}


def alias(value):
    return next((name for name, labels in LABELS.items() if normal(value) in labels), None)


def own(client, value):
    require(alias(value) == client.alias or normal(value) in client.labels, "ROW_STORE_MISMATCH")


def request(client, path, form):
    reply = client.request(path, form)
    require(isinstance(reply, dict) and reply.get("successed") is True, "REPORT_CONTRACT")
    return reply


def single(rows):
    require(len(rows) == 1, "REPORT_FIELD")
    return rows[0]


def period(args):
    today = datetime.now(ZoneInfo("Europe/London")).date()
    choice = getattr(args, "period", None)
    if args.kind == "targets":
        return today.replace(day=1), today
    if choice == "yesterday":
        return (today - timedelta(days=1),) * 2
    if choice == "week":
        return today - timedelta(days=today.weekday()), today
    if choice == "month":
        return today.replace(day=1), today
    try:
        if getattr(args, "start", None) or getattr(args, "end", None):
            require(args.start and args.end and not args.date and not choice, "DATE_RANGE")
            start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
            require(start <= end, "DATE_RANGE")
            return start, end
        day = date.fromisoformat(args.date) if getattr(args, "date", None) else today
        return day, day
    except ValueError:
        raise web.QueryError("DATE_RANGE") from None


def prepare(args):
    if hasattr(args, "page_size"):
        require(1 <= args.page_size <= 100 and 1 <= args.max_pages <= 100, "PAGINATION")
    if hasattr(args, "end"):
        require(not args.end or args.start, "DATE_RANGE")
    if hasattr(args, "date") or args.kind == "targets":
        start, end = period(args)
        args.begin, args.finish = f"{start} 00:00:00", f"{end} 23:59:59"
    for key in ("barcode", "keyword"):
        value = getattr(args, key, None)
        if value is not None:
            require(value and value.strip() == value, "SEARCH_INPUT")


def summary(data):
    rows = Table(data.get("view")).rows
    tickets = single([r for r in rows if r.attrs.get("data-row-key") == "ticket"])
    real = single(
        [
            r
            for r in rows
            if "totalRow" in r.attrs.get("class", "").split()
            and r.cells
            and r.cells[0].text == "营业实收"
        ]
    )
    amount = single([c.text.removeprefix("金额 ") for c in real.cells if c.text.startswith("金额 ")])
    cards = [r for r in rows if r.attrs.get("data-row-key") == "memberCard"]
    require(len(cards) <= 1, "REPORT_FIELD")
    return {
        "salesAmount": number(tickets.one("totalAmount")),
        "tickets": int(number(tickets.one("totalRecord"))),
        "actualReceipts": number(amount),
        "rechargePrincipal": number(cards[0].one("totalRechargeMoney")) if cards else None,
        "rechargeGift": number(cards[0].one("totalGiftMoney")) if cards else None,
    }


def categories(client):
    rows = request(client, routes.CATEGORY, {"userId": client.user_id}).get("categorys")
    require(isinstance(rows, list), "CATEGORY_CONTRACT")
    result = []
    for row in rows:
        require(
            isinstance(row, dict) and web.exact_id(row.get("userId")) == client.user_id,
            "ROW_STORE_MISMATCH",
        )
        require(isinstance(row.get("name"), str), "CATEGORY_CONTRACT")
        result.append(
            {
                "uid": web.exact_id(row.get("uid")),
                "name": row["name"],
                "parentUid": web.exact_id(row["parentUid"])
                if row.get("parentUid") is not None
                else None,
            }
        )
    require(len({row["uid"] for row in result}) == len(result), "DUPLICATE_RECORD")
    return result


def history(client, args):
    found = web.query_products(
        client.origin,
        client.user_id,
        session=client,
        barcode=args.barcode,
        enable="0" if args.disabled else ("all" if args.barcode is not None else "1"),
        include_stock=True,
    )
    require(found["complete"] and len(found["products"]) == 1, "UNIQUE_SKU_REQUIRED")
    product = found["products"][0]
    require(product["noStock"] not in (1, "1", True), "STOCK_NOT_TRACKED")
    code, uid = product["barcode"], product["uid"]
    require(code and uid, "UNIQUE_SKU_REQUIRED")
    rows = request(
        client,
        routes.MOVEMENTS,
        {
            "userId": client.user_id,
            "barcode": code,
            "changeType": "allStockChange",
            "beginDateTime": args.begin[:-3].replace("-", "."),
            "endDateTime": args.finish[:-3].replace("-", "."),
        },
    ).get("stockChangeLogs")
    require(isinstance(rows, list), "HISTORY_CONTRACT")
    result = []
    for item in rows:
        require(
            isinstance(item, dict)
            and web.exact_id(item.get("productUid")) in ("0", uid)
            and str(item.get("userId", client.user_id)) == client.user_id
            and item.get("barcode", code) == code,
            "HISTORY_SCOPE",
        )
        require(
            isinstance(item.get("changeType"), str) and isinstance(item.get("dateTime"), str),
            "HISTORY_CONTRACT",
        )
        result.append(
            {
                "type": item["changeType"],
                "datetime": item["dateTime"],
                "quantity": number(item.get("updateQuantity")),
                "reference": str(item["linkKey"]) if item.get("linkKey") is not None else None,
            }
        )
    return {"product": {"barcode": code, "uid": uid}, "rows": result}


def read_row(kind, client, row, args):
    attr, get = row.attrs, row.one
    if kind == "purchases":
        require(attr.get("data-userid") == client.user_id, "ROW_STORE_MISMATCH")
        own(client, get("storeName"))
        return {
            "id": web.exact_id(attr.get("data")),
            "number": get("orderNumber"),
            "supplier": get("supplierName"),
            "status": get("status"),
            "quantity": get("purchaseNum"),
            "received": get("stockInQuantity"),
            "amount": get("purchaseAmount"),
            "created": get("createdDatetime"),
        }
    if kind == "flows":
        src, dest = alias(get("fromStore")), alias(get("toStore"))
        require(client.alias in (src, dest), "ROW_STORE_MISMATCH")
        return {
            "id": web.exact_id(attr.get("data")),
            "number": get("sfNo"),
            "type": get("stockflowType"),
            "from": src,
            "to": dest,
            "purchaseNumber": get("PurchaseOrderNumber"),
            "created": get("createdDateTime"),
            "status": get("stockFlowStatus"),
            "quantity": get("totalQuantity"),
            "amount": get("amount"),
        }
    if kind == "recharges":
        own(client, get("companyName"))
        return {
            "datetime": get("datetime"),
            "type": get("rechargeType"),
            "principal": get("rechargeMoney"),
            "gift": get("giftMoney"),
            "payment": get("payMethod"),
        }
    if kind == "members":
        own(client, get("createdUserName"))
        data = {
            "id": web.exact_id(attr.get("data-id")),
            "tier": get("categoryName"),
            "balance": get("money"),
            "points": get("point"),
            "created": get("createdDate"),
        }
        if args.identify:
            data.update(name=get("name"), number=get("number"))
        return data
    if kind == "lines":
        own(client, get("销售门店"))
        remark = get("TicketItemRemark", optional=True)
        return {
            "ticket": get("流水号"),
            "itemRemark": "" if remark == "-" else remark,
            "datetime": get("销售时间"),
            "barcode": get("barcode"),
            "name": get("productName"),
            "quantity": number(get("totoalProductNum")),
            "amount": number(get("totalAmount")),
        }
    if kind == "tickets":
        if "门店" in row.fields:
            own(client, get("门店"))
        else:
            require(client.login_id == client.user_id, "ROW_STORE_MISMATCH")
        return {
            "number": get("流水号"),
            "ticketRemark": get("ticketRemark", optional=True) or "",
            "datetime": get("datetime"),
            "type": get("类型"),
            "quantity": get("商品数量"),
            "received": get("实收金额"),
            "original": get("商品原价"),
        }
    if kind == "ranking":
        return {
            "uid": web.exact_id(attr.get("data")),
            "barcode": get("barcode"),
            "name": get("商品名称"),
            "quantity": number(get("totoalProductNum")),
            "amount": number(get("totalAmount")),
            "stock": get("stock"),
        }
    if kind == "inventory":
        return {
            "uid": web.exact_id(attr.get("data-productuid")),
            "barcode": get("barcode"),
            "name": get("name"),
            "categoryName": get("categoryName", optional=True) or None,
            "stock": get("stock"),
            "unit": get("baseUnitName"),
            "inTransit": get("OnWayStocks"),
            "minimum": get("minStock"),
            "maximum": get("maxStock"),
        }
    if kind == "logs":
        return log_row(client, row, args)
    if kind == "movements":
        return movement_row(client, row)
    if kind == "status":
        return status_row(client, row)
    raise web.QueryError("UNKNOWN_QUERY")


def log_row(client, row, args):
    get = row.one
    if args.source == "web":
        own(client, get("影响门店"))
        result = {"datetime": get("操作时间"), "type": get("类型")}
    else:
        # The client report has no affected-store column. Only the branch itself
        # can read it. The free-text log may contain login and customer data.
        require(client.login_id == client.user_id, "BRANCH_PROFILE_REQUIRED")
        result = {"datetime": get("操作时间"), "version": get("收银端版本号")}
    return result


def movement_row(client, row):
    get = row.one
    src, dest = alias(get("OutCompany")), alias(get("InCompany"))
    require(client.alias in (src, dest), "ROW_STORE_MISMATCH")
    return {
        "number": get("StockFlowNo"),
        "purchaseNumber": get("PurchaseOrderNumber"),
        "type": get("StockFlowTypeName"),
        "status": get("StatusName"),
        "from": src,
        "to": dest,
        "barcode": get("Barcode"),
        "name": get("ProductName"),
        "quantity": get("Quantity"),
        "giftQuantity": get("GiftQuantity"),
        "unit": get("UnitName"),
        "amount": get("Amount"),
        "created": get("CreatedDateTime"),
        "confirmed": get("ConfirmedTime"),
    }


def status_row(client, row):
    require(client.user_id == client.login_id, "BRANCH_PROFILE_REQUIRED")
    return {
        "number": row.one("调整单号"),
        "status": row.one("单据状态"),
        "created": row.one("制单时间"),
        "reviewed": row.one("审核时间"),
    }


def paged(client, args, form):
    kind = args.kind
    if kind == "ranking":
        total, path = None, routes.RANKING
    else:
        count_path, path = routes.PAGES[kind]
        total = request(client, count_path, form).get("totalRecord")
        require(type(total) is int and total >= 0, "REPORT_COUNT")
    rows, seen = [], set()
    size = args.page_size
    complete = False
    for index in range(1, args.max_pages + 1):
        reply = request(client, path, routes.page_form(kind, form, index, size))
        table = Table(reply.get("contentView"))
        page = table.records(tickets=kind == "tickets")
        if total is not None:
            require(len(page) == min(size, total - len(rows)), "REPORT_PAGE_COUNT")
        else:
            require(len(page) <= size, "REPORT_PAGE_COUNT")
        for record in page:
            row = read_row(kind, client, record, args)
            unique = {
                "members": "id",
                "tickets": "number",
                "ranking": "uid",
                "inventory": "uid",
                "flows": "id",
                "purchases": "id",
                "status": "number",
            }.get(kind)
            if unique:
                key = row[unique]
                require(key and key not in seen, "DUPLICATE_RECORD")
                seen.add(key)
            rows.append(row)
        if (total is not None and len(rows) == total) or (total is None and len(page) < size):
            complete = True
            break
    if index > 1 and total is not None:
        require(request(client, count_path, form).get("totalRecord") == total, "REPORT_CHANGED")
    if kind == "ranking" and complete:
        rows.sort(key=lambda r: (-Decimal(r[args.sort]), r["barcode"], r["uid"]))
        for rank, row in enumerate(rows, 1):
            row["rank"] = rank
    if kind == "tickets" and total == 0 and not args.keyword and not args.reversed:
        stats = summary(
            request(
                client,
                routes.SALES,
                routes.criteria("summary", client.user_id, args.begin, args.finish),
            )
        )
        require(stats["tickets"] == 0, "TICKET_COUNT_CONFLICT")
    return {
        "rows": rows,
        "totalRecord": len(rows) if complete else total,
        "pages": index,
        "complete": complete,
    }


def schedules(client, form):
    records = Table(request(client, routes.SCHEDULES, form).get("view")).records()
    rows = []
    for row in records:
        # Issuer and recipient are independent. Do not infer scope from a rule's creator.
        rule_id = web.exact_id(row.attrs.get("data"))
        names = request(client, routes.ASSIGNMENT, {"ruleId": rule_id}).get("list")
        require(
            isinstance(names, list) and names and all(isinstance(x, str) for x in names),
            "ASSIGNMENT_CONTRACT",
        )
        if not any(alias(name) == client.alias for name in names):
            require(all(alias(name) is not None for name in names), "ASSIGNMENT_SCOPE_UNKNOWN")
            continue
        rows.append(
            {
                "id": rule_id,
                "number": row.one("调价单号"),
                "status": row.one("状态"),
                "issuer": alias(row.one("操作门店")),
                "effective": row.one("生效时间"),
                "products": row.one("商品数"),
                "type": row.one("执行类型"),
            }
        )
    return rows


def cashiers(client):
    data = request(client, routes.CASHIERS, routes.criteria("cashiers", client.user_id))
    rows = Table(data.get("view")).rows
    require(rows, "CASHIER_CONTRACT")
    out = []
    for row in rows:
        require(
            row.attrs.get("data-userid") == client.user_id and len(row.cells) == 9, "ROW_STORE_MISMATCH"
        )
        own(client, row.cells[3].text)
        require(
            row.cells[0].attrs.get("data-col") == "jobNumber"
            and row.cells[4].attrs.get("data-col") == "password",
            "CASHIER_CONTRACT",
        )
        out.append(
            {
                "id": web.exact_id(row.attrs.get("data-id")),
                "role": row.cells[2].text,
                "uid": web.exact_id(row.attrs.get("data-uid")),
                "status": row.cells[7].text,
            }
        )
    return out


def query(client, args):
    kind = args.kind
    if kind == "check":
        return {"identityVerified": True, "writePermission": "unverified", "complete": True}
    result = {"complete": True}
    if hasattr(args, "begin"):
        result.update(start=args.begin[:10], end=args.finish[:10], timezone="Europe/London")
    form = {}
    if kind in {*routes.PAGES, *routes.DASHBOARD, "summary", "ranking", "schedules", "presales"}:
        form = routes.criteria(
            kind,
            client.user_id,
            getattr(args, "begin", ""),
            getattr(args, "finish", ""),
            keyword=getattr(args, "keyword", None) or "",
            source=getattr(args, "source", "web"),
            reversed_only=getattr(args, "reversed", False),
        )
    if kind in routes.PAGES or kind == "ranking":
        result.update(paged(client, args, form))
        if kind == "recharges":
            # The dashboard selector can silently disagree with payment labels on historical rows.
            rows = result["rows"]
            result["paymentLabels"] = sorted({row["payment"] for row in rows})
            if args.payment:
                label = args.payment.casefold()
                accepted = {"cash", "现金", "现金支付"} if label == "cash" else {label}
                filtered = [row for row in rows if row["payment"].casefold() in accepted]
                result.update(
                    rows=filtered,
                    scanned=len(rows),
                    filter="displayedPayment",
                    totalRecord=len(filtered) if result["complete"] else None,
                )
    elif kind == "schedules":
        result["rows"] = schedules(client, form)
    elif kind == "cashiers":
        result["rows"] = cashiers(client)
    elif kind == "account":
        require(client.login_id == client.user_id, "BRANCH_PROFILE_REQUIRED")
        zone = client.confirm_store()
        result.update(name=client.alias, timeZoneId=zone, identityVerified=True)
        if zone is None:
            result.update(complete=False, warning="TIME_ZONE_NOT_EXPOSED")
    elif kind == "payments":
        from .dashboard import Blocks

        data = request(client, routes.PAYMENTS, {"userId": client.user_id})
        block = Blocks(data.get("contentView")).root
        entries = []
        for item in block.children:
            if item.tag == "li" and [c.tag for c in item.children] != ["span"]:
                entries.append(single([c.text for c in item.children if c.tag == "h1"]))
        require(entries and all(entries), "PAYMENT_CONTRACT")
        result["rows"] = [{"name": label, "position": i} for i, label in enumerate(entries, 1)]
    elif kind == "suppliers":
        from .operations.directory import suppliers

        rows = suppliers(request(client, routes.SUPPLIER, {"userId": client.user_id}), client.user_id)
        term = (args.keyword or "").casefold()
        result["rows"] = [
            r
            for r in rows.values()
            if term in r["name"].casefold() or term in (r["number"] or "").casefold()
        ]
    elif kind == "categories":
        result["rows"] = categories(client)
    elif kind == "stock-history":
        result.update(history(client, args))
    elif kind == "summary":
        result["metrics"] = summary(request(client, routes.SALES, form))
    elif kind in routes.DASHBOARD:
        from .dashboard import dashboard

        result.update(dashboard(client, kind, form))
    elif kind == "presales":
        data = request(client, routes.PRESALES, form)
        require(data.get("isLaunchView") is not True, "PRESALE_LANDING_ONLY")
        rows = Table(data.get("view")).records()
        require(not rows or client.user_id == client.login_id, "BRANCH_PROFILE_REQUIRED")
        result["rows"] = [
            {
                "name": r.one("活动名称"),
                "products": r.one("活动商品总数"),
                "sales": r.one("销量"),
                "period": r.one("有效期"),
                "status": r.one("状态"),
            }
            for r in rows
        ]
    elif kind == "stores":
        result.update(
            name=STORES[client.alias],
            visible=True,
            parent=client.alias == "London",
            verifiedBy="chainSelector" if client.chain_member else "signedInAccount",
        )
    else:
        raise web.QueryError("UNKNOWN_QUERY")
    return result
