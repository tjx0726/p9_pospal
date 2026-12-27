"""Project only the unit and case evidence from a scoped FindProduct response."""

import re
from decimal import Decimal

from .skill.web import QueryError, exact_id


def _id(value):
    uid = exact_id(value)
    if not uid.strip("0"):
        raise QueryError("STOCK_UNIT_ID")
    return uid


def _quantity(value):
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", str(value)) or Decimal(str(value)) <= 0:
        raise QueryError("STOCK_UNIT_QUANTITY")
    return format(Decimal(str(value)).normalize(), "f")


def exchanges(rows, store, uid):
    if not isinstance(rows, list):
        raise QueryError("STOCK_UNIT_SCHEMA")
    result = []
    for row in rows:
        if (
            not isinstance(row, dict)
            or _id(row.get("userId", store)) != store
            or _id(row.get("productUid", uid)) != uid
            or not isinstance(row.get("productUnitName"), str)
            or not row["productUnitName"].strip()
            or type(row.get("isBase")) is not int
            or row["isBase"] not in (0, 1)
        ):
            raise QueryError("STOCK_UNIT_SCHEMA")
        result.append(
            {
                "uid": _id(row.get("productUnitUid")),
                "name": row["productUnitName"],
                "isBase": bool(row["isBase"]),
                "unitQuantity": _quantity(row.get("unitQuantity")),
                "baseUnitQuantity": _quantity(row.get("baseUnitQuantity")),
            }
        )
    return result


def case_links(rows, store, uid):
    if not isinstance(rows, list):
        raise QueryError("STOCK_CASE_SCHEMA")
    result = []
    for row in rows:
        if not isinstance(row, dict) or _id(row.get("userId")) != store:
            raise QueryError("STOCK_CASE_SCOPE")
        case, item = _id(row.get("caseProductUid")), _id(row.get("caseItemProductUid"))
        if case == item or uid not in (case, item):
            raise QueryError("STOCK_CASE_SCOPE")
        result.append(
            {
                "caseUid": case,
                "itemUid": item,
                "itemsPerCase": _quantity(row.get("caseItemProductQuantity")),
            }
        )
    return result


def unit_details(detail):
    p = detail["product"]
    uid, store = _id(p.get("uid")), _id(p.get("userId"))
    name = p.get("baseUnitName")
    if name is not None and not isinstance(name, str):
        raise QueryError("STOCK_UNIT_SCHEMA")
    rows = p.get("productUnitExchangeList")
    units = exchanges(rows, store, uid) if rows is not None else None
    links = case_links(detail.get("caseproductItems", []), store, uid)
    owner = exact_id(p["StockProductUid"]) if p.get("StockProductUid") is not None else None
    coefficient = p.get("ToMinUnitProductCoefficient")
    if coefficient is not None:
        coefficient = _quantity(coefficient)
    # Empty relation arrays are omitted for ordinary products. An SPU string
    # alone is not evidence of a variant group in the native product DTO.
    flags = (
        "IsBigProduct",
        "IsCaseItemProduct",
        "noStock",
        "ignoreStock",
        "isEnableVirtualStock",
        "enableBatch",
        "enableSN",
        "UseSpec",
        "specNum",
    )
    known = (
        name is not None
        and units is not None
        and owner is not None
        and coefficient is not None
        and all(p.get(k) in (0, 1) for k in flags)
    )
    plain = (
        owner == uid
        and coefficient is not None
        and Decimal(coefficient) == 1
        and not any(p.get(k) for k in (*flags, "isCaseProduct", "TotalProductBatchCurrentStock"))
        and not any(
            detail.get(k) for k in ("moreSpecProducts", "specProductOrders", "mulColorSizeProducts")
        )
        and str(p.get("BaseSpecProductUid", 0)) == "0"
        and not links
        and p.get("UnitName", name) == name
    )
    single = (name == "" and units == []) or (
        bool(name)
        and bool(units)
        and len(units) == 1
        and units[0]["isBase"]
        and units[0]["name"] == name
        and rows[0].get("enable", 1) == 1
        and Decimal(units[0]["unitQuantity"]) == Decimal(units[0]["baseUnitQuantity"]) == 1
        and rows[0].get("exchangeQuantity", 1) == 1
    )
    ordinary = plain and single if known else None
    return {
        "stockProductUid": owner,
        "toMinUnitCoefficient": coefficient,
        "exchanges": units,
        "caseLinks": links,
        "isCase": bool(p.get("isCaseProduct") or any(r["caseUid"] == uid for r in links)),
        "isCaseItem": bool(p.get("IsCaseItemProduct") or any(r["itemUid"] == uid for r in links)),
        "ordinarySingleUnit": ordinary,
        "blankMeansOneItem": name == "" and ordinary is True,
    }
