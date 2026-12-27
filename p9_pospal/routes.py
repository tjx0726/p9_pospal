"""Reviewed read-only web forms. No raw route or arbitrary form in the CLI."""

SELECTOR = "/Account/LoadSubStoresWithGradeDDLJson"
SUPPLIER = "/Supplier/LoadSupplierDDLJson"
CATEGORY = "/Category/LoadCategoryDDLJson"
SALES = "/Report/LoadBusinessSummaryV2"
RANKING = "/ReportV2/LoadProductSaleByPage"
MOVEMENTS = "/Inventory/LoadStockChangeHistory"
SCHEDULES = "/Product/LoadProductPriceScheduleList"
ASSIGNMENT = "/Product/FindProductPriceScheduleAssignment"
CASHIERS = "/Cashier/LoadCashiersV2"
PRESALES = "/EshopMarketing/LoadPreSaleRuleList"
PAYMENTS = "/Setting/LoadPayMethod"
DASHBOARD = {
    "overview": "/Dashboard/LoadRetailBusinessSummary",
    "online": "/Dashboard/LoadEshopBusinessSummary",
    "top": "/Dashboard/LoadBabyProductSalesSummary",
    "special": "/Dashboard/LoadSpecialOperationSummary",
    "alerts": "/Dashboard/LoadStoreMessageData",
    "targets": "/Dashboard/LoadUserTicketSummary",
}

PAGES = {
    "purchases": (
        "/ProductPurchase/LoadProductPurchaseSummary",
        "/ProductPurchase/LoadProductPurchaseByPage",
    ),
    "flows": ("/StockFlow/LoadStockFlowSummary", "/StockFlow/LoadStockFlowByPage"),
    "recharges": ("/CardReport/LoadRechargeLogsSummary", "/CardReport/LoadRechargelogsByPage"),
    "members": ("/Customer/LoadCustomerSummary", "/Customer/LoadCustomersByPage"),
    "lines": ("/Report/LoadProductSaleDetailsSummary", "/Report/LoadProductSaleDetailsByPage"),
    "tickets": ("/Report/LoadTicketSummary", "/Report/LoadTicketsByPage"),
    "logs": ("/Setting/LoadOperationLogSummary", "/Setting/LoadOperationLogByPage"),
    "inventory": ("/Inventory/LoadStockCountSummary", "/Inventory/LoadStockCountByPage"),
    "movements": (
        "/StockFlow/LoadProductStockFlowHistorySummary",
        "/StockFlow/LoadProductStockFlowHistoryByPage",
    ),
    # The status page really uses the Product controller, not ProductPurchase.
    "status": ("/Product/GetProductLifecycleSchedulesSummary", "/Product/LoadProductPurchaseByPage"),
}
READS = frozenset(
    {
        SELECTOR,
        CATEGORY,
        SUPPLIER,
        SALES,
        RANKING,
        MOVEMENTS,
        SCHEDULES,
        ASSIGNMENT,
        CASHIERS,
        PRESALES,
        PAYMENTS,
        *DASHBOARD.values(),
    }
    | {path for pair in PAGES.values() for path in pair}
)


def criteria(kind, uid, start="", end="", *, keyword="", source="web", reversed_only=False):
    dates = {"beginDateTime": start, "endDateTime": end}
    times = {"beginTime": start, "endTime": end}
    period = {"beginDatetime": start, "endDatetime": end}
    common = {"userId": uid, "cashierUid": "", "supplierUid": "", "timeType": "0"}
    if kind == "alerts":
        return {"userId": uid}
    if kind == "summary" or kind in DASHBOARD:
        return {**dates, "userIds[]": uid}
    if kind == "ranking":
        return {
            "groupByArtNo": False,
            "keyword": keyword,
            "userIds[]": uid,
            "isSellWell": "1",
            "beginDateTime": start.replace("-", "."),
            "endDateTime": end.replace("-", "."),
            "productbrand": "",
            "supplierUid": "",
            "productTagUidsJson": "",
            "tagSelect": "null",
            "categorysJson": "[]",
            "productbrands": "[]",
            "supplierUids": "[]",
            "isCustomer": "",
            "isNewly": "",
            "artKeyword": "",
            "orderColumn": "barcode",
            "asc": True,
        }
    if kind == "lines":
        return {
            **dates,
            "userIds[]": uid,
            "orderSource": "",
            "guiderUid": "",
            "categorysJson": "[]",
            "keyword": keyword,
        }
    if kind == "movements":
        return {
            **times,
            "userIds[]": uid,
            "unitType": "0",
            "supplierUid": "",
            "stockFlowTypes": "[]",
            "stockFlowState": "",
            "timeType": "0",
            "keyword": keyword,
        }
    if kind == "status":
        return dict(
            period,
            userId=uid,
            orderStatusList='["1","0","2","-1"]',
            dateRangeType="0",
            keywordType="0",
            keyword=keyword,
        )
    if kind == "presales":
        return {"userId": uid, "keyword": keyword, "status": ""}
    if kind == "tickets":
        return {
            **times,
            "userIds[]": uid,
            "sn": keyword,
            "reversed": "1" if reversed_only else "0",
            "orderSource": "",
            "verificationSource": "",
            "onlyCustomer": False,
            "onlyWholesale": False,
            "onlyReturn": False,
            "cashierUid": "",
            "guiderUid": "",
            "tableUids": "[]",
            "paymethod": "",
            "paymethodNames": "",
            "cashCouponCode": "",
            "webOrderNo": "",
            "appointmentNo": "",
        }
    if kind == "purchases":
        return dict(common, **period, keyword=keyword, status="", payStatus="")
    if kind == "flows":
        return dict(common, **times, sn=keyword, stockFlowType="", stockFlowState="")
    if kind == "inventory":
        return {
            "groupByArtNo": False,
            "mulUserIds": f"[{uid}]",
            "enable": "1",
            "categorysJson": "[]",
            "productTagUidsJson": "[]",
            "keyword": keyword,
        }
    if kind == "members":
        return {
            "createUserId": uid,
            "categoryUid": "",
            "tagUid": "",
            "type": "1",
            "guiderUid": "",
            "keyword": keyword,
        }
    if kind == "recharges":
        return dict(
            dates,
            userId=uid,
            cashierUid="",
            rechargeType="",
            categoryUid="",
            payMethod="",
            guiderUid="",
        )
    if kind == "schedules":
        return dict(period, userId=uid, keyword=keyword)
    if kind == "logs":
        return dict(dates, userId=uid, operateSource=source, operateTypes="")
    if kind == "cashiers":
        return {
            "userId": uid,
            "enable": "",
            "keyword": "",
            "orderColumn": "",
            "asc": True,
            "roleUid": "",
        }
    raise ValueError("Unregistered query")


def page_form(kind, form, index, size):
    result = dict(form, pageIndex=index, pageSize=size)
    if kind == "members":
        result.update(orderColumn="createdDate", asc=False)
    elif kind in ("logs", "tickets"):
        result.update(orderColumn="", asc=False)
    return result
