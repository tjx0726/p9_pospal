"""Small synthetic dashboard contracts. No store records or real account identifiers."""

from . import routes
from .dashboard import ALERTS
from .skill.pricing import require


def table(row, attrs="", extra=""):
    headers = "".join(f'<th data="{name}">{name}</th>' for name in row)
    cells = "".join(f"<td>{value}</td>" for value in row.values())
    return f"<table><tr>{headers}</tr><tr {attrs}>{cells}</tr>{extra}</table>"


def dashboard(kind, qty):
    if kind == "overview":
        return {
            "view": "".join(
                f'<div class="bussinessItem-left"><p class="blue">{value}</p>'
                f'<div class="subtitle">{label}</div></div>'
                for label, value in (("营业实收(元)", qty * 16), ("订单总数(笔)", 1))
            )
        }
    if kind == "online":
        return {"eshopTicketAmount": 0, "eshopTicketNum": 0}
    if kind == "top":
        return {
            "view": "".join(
                f'<div class="{key}"><div class="percentBar__top">'
                '<div class="percentBar__top-left">Synthetic Box</div>'
                f'<div class="percentBar__tipItem"><span class="blue">{value}</span></div></div></div>'
                for key, value in (("itemNum", qty), ("itemAmount", qty * 16))
            )
        }
    if kind == "alerts":
        return {
            "view": "".join(
                '<div class="message__order-item"><div class="title">'
                + label
                + '</div><a class="msgQuantity">0</a>'
                + ('<a class="msgQuantity">0</a>' if label == "本周新增数据" else "")
                + "</div>"
                for label in ALERTS
            )
        }
    if kind == "special":
        return {
            "view": "<tr><th>项目</th><th>单数</th><th>商品数量</th><th>金额</th></tr>"
            + "".join(
                f"<tr><td>{label}</td><td>0</td><td>0</td><td>0</td></tr>"
                for label in ("反结账", "退货", "免单", "赠送")
            )
        }
    return {
        "yesterdayTotalAmount": 16,
        "thisMonthTotalAmount": 32,
        "thisMonthTargetAmount": 64,
        "thisMonthTargetComplete": 50,
    }


def report(kind, form, name, uid, product, qty):
    amount = qty * 16
    barcode, sku = product["barcode"], product["uid"]
    ticket = "000-" + name
    stamp = "2026-01-02 12:30:00"
    if kind == "purchases":
        return table(
            {
                "orderNumber": "00022",
                "storeName": name,
                "supplierName": "Demo",
                "status": "已审核",
                "purchaseNum": qty,
                "stockInQuantity": qty,
                "purchaseAmount": amount,
                "createdDatetime": stamp,
            },
            f'data="7" data-userid="{uid}"',
        )
    if kind == "flows":
        return table(
            {
                "fromStore": "",
                "toStore": name,
                "sfNo": "00002",
                "stockflowType": "进货",
                "PurchaseOrderNumber": "00022",
                "createdDateTime": stamp,
                "stockFlowStatus": "完成",
                "totalQuantity": qty,
                "amount": amount,
            },
            'data="7"',
        )
    if kind == "movements":
        return table(
            {
                "StockFlowNo": "00002",
                "PurchaseOrderNumber": "00022",
                "StockFlowTypeName": "进货",
                "StatusName": "完成",
                "OutCompany": "",
                "InCompany": name,
                "Barcode": barcode,
                "ProductName": "Synthetic Box",
                "Quantity": qty,
                "GiftQuantity": "0",
                "UnitName": "box",
                "Amount": amount,
                "CreatedDateTime": stamp,
                "ConfirmedTime": stamp,
            }
        )
    if kind == "recharges":
        return table(
            {
                "companyName": name,
                "datetime": stamp,
                "rechargeType": "Synthetic",
                "rechargeMoney": "16.00",
                "giftMoney": "0.00",
                "payMethod": "Cash" if form.get("payMethod") == "1" else "Card",
                "customerName": "PRIVATE-MARKER",
            }
        )
    if kind == "members":
        return table(
            {
                "createdUserName": name,
                "name": "Synthetic Member",
                "number": "0001",
                "categoryName": "Demo",
                "money": "16",
                "point": "2",
                "createdDate": stamp,
                "tel": "PRIVATE-MARKER",
            },
            'data="opaque" data-id="9007199254740999"',
        )
    if kind == "tickets":
        note = '<span class="ticketRemark">备注：eBay</span>' if name == "RR" else ""
        return table(
            {
                "门店": name,
                "流水号": ticket,
                "datetime": stamp,
                "类型": "销售",
                "商品数量": qty,
                "实收金额": amount,
                "商品原价": amount,
            },
            extra=f'<tr class="ticketItemRow sn_{ticket}"><td>PRIVATE-MARKER{note}</td></tr>',
        )
    if kind == "lines":
        return table(
            {
                "流水号": ticket,
                "销售时间": stamp,
                "销售门店": name,
                "TicketItemRemark": "A &amp; B" if name == "RR" else "-",
                "barcode": barcode,
                "productName": product["name"],
                "totoalProductNum": qty,
                "totalAmount": amount,
            }
        )
    if kind == "logs":
        cols = {"操作时间": stamp, "日志内容": "PRIVATE-MARKER"}
        if form["operateSource"] == "web":
            cols.update({"类型": "商品", "影响门店": name})
        else:
            cols.update({"收银端版本号": "0"})
        return table(cols)
    if kind == "status":
        return table({"调整单号": "00001", "单据状态": "已审核", "制单时间": stamp, "审核时间": stamp})
    if kind == "inventory":
        return table(
            {
                "barcode": barcode,
                "name": product["name"],
                "categoryName": "Demo",
                "supplierName": "PRIVATE-MARKER",
                "stock": product["stock"],
                "baseUnitName": "box",
                "OnWayStocks": 0,
                "minStock": 0,
                "maxStock": 10,
            },
            f'data-productuid="{sku}"',
        )
    return table(
        {
            "barcode": barcode,
            "商品名称": product["name"],
            "totoalProductNum": qty,
            "totalAmount": amount,
            "stock": product["stock"],
        },
        f'data="{sku}"',
    )


def reply(path, form, actor, demo):
    uid = (
        form.get("userIds[]")
        or form.get("userId")
        or form.get("createUserId")
        or form.get("mulUserIds", "").strip("[]")
        or form.get("ruleId")
        or actor
    )
    require(actor == demo.ids["London"] or actor == uid, "STORE_MISMATCH")
    name = next(k for k, value in demo.ids.items() if value == uid and k != "HQ")
    product = next(p for p in demo.products if str(p["userId"]) == uid)
    qty = {"London": 1, "CW": 3, "RR": 2}[name]
    ok = {"successed": True}
    if path in routes.DASHBOARD.values():
        kind = next(k for k, v in routes.DASHBOARD.items() if v == path)
        return {**ok, **dashboard(kind, qty)}
    if path == routes.SUPPLIER:
        return dict(
            ok,
            suppliersJson=[
                {
                    "userId": uid,
                    "uid": "701",
                    "id": {"London": "500", "CW": "501", "RR": "502"}[name],
                    "name": "Synthetic supplier",
                    "number": "0001",
                }
            ],
        )
    if path == routes.CATEGORY:
        return dict(
            ok,
            categorys=[{"uid": "702", "parentUid": "0", "userId": uid, "name": "Synthetic category"}],
        )
    if path == routes.SALES:
        return dict(
            ok,
            view=f'<tr data-row-key="ticket"><td><span data="totalAmount">{16 * qty}</span>'
            '<span data="totalRecord">1</span></td></tr><tr data-row-key="memberCard">'
            '<td><span data="totalRechargeMoney">0</span><span data="totalGiftMoney">0</span></td>'
            f'</tr><tr class="totalRow"><td>营业实收</td><td>金额 {16 * qty}</td></tr>',
        )
    if path == routes.MOVEMENTS:
        require(
            form["changeType"] == "allStockChange" and form["barcode"] == product["barcode"],
            "HISTORY_SCOPE",
        )
        return dict(
            ok,
            stockChangeLogs=[
                {
                    "changeType": "stockIn",
                    "dateTime": form["beginDateTime"],
                    "productUid": "0",
                    "updateQuantity": qty,
                    "linkKey": "00002",
                }
            ],
        )
    if path == routes.SCHEDULES:
        return dict(
            ok,
            view=table(
                {
                    "调价单号": "00001",
                    "状态": "完成",
                    "操作门店": "London",
                    "生效时间": "2026-01-02",
                    "商品数": 1,
                    "执行类型": "一次",
                },
                f'data="{uid}"',
            ),
        )
    if path == routes.ASSIGNMENT:
        return dict(ok, list=[name])
    if path == routes.CASHIERS:
        cells = (
            '<td data-col="jobNumber"></td><td></td><td>Demo</td>'
            f'<td>{name}</td><td data-col="password">PRIVATE-MARKER</td>'
            "<td></td><td></td><td>启用</td><td></td>"
        )
        return dict(ok, view=f'<tr data-userid="{uid}" data-id="1" data-uid="2">{cells}</tr>')
    if path == routes.PAYMENTS:
        return dict(ok, contentView="<li><h1>Card</h1></li><li><h1>Cash</h1></li>")
    if path == routes.PRESALES:
        return dict(
            ok, view='<tr><th>活动</th></tr><tr><td colspan="1">无记录</td></tr>', isLaunchView=False
        )
    if path == routes.RANKING:
        kind = "ranking"
        if int(form["pageIndex"]) > 1:
            return dict(ok, contentView="<tr><th>barcode</th></tr>")
    else:
        kind = next(k for k, pair in routes.PAGES.items() if path in pair)
        if path == routes.PAGES[kind][0]:
            return dict(ok, totalRecord=1)
    return dict(ok, contentView=report(kind, form, name, uid, product, qty))
