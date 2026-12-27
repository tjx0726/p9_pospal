"""Resolve disabled balances from the product settings table, including masked zeroes."""

from decimal import Decimal

from .skill.pricing import require
from .skill.web import QueryError, exact_id
from .tables import Table, number


def disabled_stock(post, product):
    """Cross-check the exact disabled SKU, even when a caller supplied its record ID."""
    code = product.get("barcode")
    require(isinstance(code, str) and code.strip(), "STOCK_SETTINGS_UNVERIFIED")
    store = exact_id(product["userId"])
    form = {
        "userId": store,
        "groupBySpu": False,
        "categorysJson": "[]",
        "enable": 0,
        "supplierUid": "",
        "productTagUidsJson": "[]",
        "keyword": code,
    }

    def summary():
        data = post("/Product/LoadProductSummary", form)
        require(isinstance(data, dict), "STOCK_SETTINGS_UNVERIFIED")
        count = data.get("totalRecord")
        require(
            data.get("successed") is True and type(count) is int and 1 <= count <= 100,
            "STOCK_SETTINGS_UNVERIFIED",
        )
        return count

    count = summary()
    page = post(
        "/Product/LoadProductsByPage", dict(form, pageIndex=1, pageSize=100, orderColumn="", asc=False)
    )
    require(
        isinstance(page, dict)
        and page.get("successed") is True
        and isinstance(page.get("contentView"), str),
        "STOCK_SETTINGS_UNVERIFIED",
    )
    rows = [r for r in Table(page["contentView"]).rows if "data" in r.attrs]
    require(
        len(rows) == len({r.attrs["data"] for r in rows}) == count == summary(),
        "STOCK_SETTINGS_UNVERIFIED",
    )
    matches = [r for r in rows if r.attrs["data"] == exact_id(product["id"])]
    require(len(matches) == 1, "STOCK_SETTINGS_UNVERIFIED")
    row = matches[0]
    unit = row.one("baseUnitName", optional=True)
    require(
        row.attrs.get("data-uid") == exact_id(product["uid"])
        and row.attrs.get("data-userid", store) == store
        and row.one("barcode", optional=True) == code
        and (unit is None or ("" if unit == "无" else unit) == product.get("baseUnitName")),
        "STOCK_SETTINGS_IDENTITY",
    )
    text = row.one("stock", optional=True)
    require(text, "STOCK_SETTINGS_UNVERIFIED")
    value = Decimal(number(text))
    reported = product.get("stock")
    if reported is not None:
        require(Decimal(number(reported)) in (Decimal(0), value), "STOCK_SETTINGS_CONFLICT")
    return int(value) if value == value.to_integral_value() else format(value, "f")


def stock_evidence(post, product):
    reported = product.get("stock")
    if str(product["enable"]) == "1":
        return {"stock": reported, "stockSource": "detail" if reported is not None else None}
    value = disabled_stock(post, product)
    return {
        "stock": value,
        "stockSource": "productSettings",
        "reportedStock": reported,
        "stockConcealed": reported is not None and Decimal(number(reported)) == 0 and value != 0,
    }


def annotate_stock(client, result):
    for product in result["products"]:
        try:
            product.update(stock_evidence(client.request, product))
        except QueryError as exc:
            if exc.code not in (
                "STOCK_SETTINGS_UNVERIFIED",
                "STOCK_SETTINGS_CONFLICT",
                "REPORT_NUMBER",
            ):
                raise
            product.update(stock=None, stockSource=None, stockError=exc.code)
        if product["stock"] is None:
            result["complete"] = False
    if result["complete"]:
        result["lookup"] = "found" if result["products"] else "no_match"
    else:
        result["lookup"] = "incomplete"
