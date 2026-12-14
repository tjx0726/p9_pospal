"""Adapted from p9_skills@5ca3807 p9-pospal-web/scripts/price_schedule.py."""

import copy
import hashlib
import html
import json
import os
import re
import urllib.parse
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .web import QueryError, exact_id

RULE_FIELDS = {"id", "userId", "assignUserIds", "timeType", "executionType", "executionTime", "remark"}
ITEM_FIELDS = {
    "barcode",
    "productUid",
    "discount",
    "oldSellPrice",
    "presetPrice",
    "sellPrice2",
    "oldStock",
    "oldBuyPrice",
    "tmpIsCustomerDiscount",
    "productCustomerPrices",
}


def require(condition, code):
    if not condition:
        raise QueryError(code)


def money(value):
    text = str(value)
    require(bool(re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", text)), "PRICE_INPUT")
    result = format(Decimal(text), ".2f")
    require(len(result) <= 9, "PRICE_INPUT")  # The observed editor uses maxlength=9.
    return result


def unique_ids(values):
    require(isinstance(values, list) and values, "SCOPE_INPUT")
    result = [exact_id(value) for value in values]
    require(len(set(result)) == len(result) and all(int(value) > 0 for value in result), "SCOPE_INPUT")
    return result


def prepare_plan(source, scope, new_price):
    """source is a fresh native {rule, items}; scope is separately reviewed task data."""
    rule, items = copy.deepcopy(source["rule"]), copy.deepcopy(source["items"])
    require(set(rule) == RULE_FIELDS and exact_id(rule["id"]) == "0", "NEW_RULE_REQUIRED")
    operation = exact_id(scope["operationUserId"])
    stores, categories = unique_ids(scope["assignUserIds"]), unique_ids(scope["categoryUids"])
    expected = {exact_id(row["uid"]): row["barcode"] for row in scope["products"]}
    require(len(expected) == len(scope["products"]) == len(items) and expected, "PRODUCT_SCOPE")
    require(
        exact_id(rule["userId"]) == operation
        and sorted(map(exact_id, rule["assignUserIds"])) == sorted(stores),
        "STORE_SCOPE",
    )
    require(str(rule["timeType"]) == str(rule["executionType"]) == "0", "IMMEDIATE_ONLY")
    require(
        bool(
            re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", rule["executionTime"]
            )
        ),
        "EXECUTION_TIME",
    )
    require(bool(re.fullmatch(r"[A-Za-z0-9_-]{8,80}", scope["operationKey"])), "OPERATION_KEY")
    amount = money(new_price)
    seen = set()
    for item in items:
        require(
            set(item) <= ITEM_FIELDS and item.get("tmpIsCustomerDiscount") is False,
            "UNSUPPORTED_PRICE_ROW",
        )
        uid = exact_id(item["productUid"])
        require(
            uid in expected and uid not in seen and item["barcode"] == expected[uid], "PRODUCT_SCOPE"
        )
        seen.add(uid)
        item["productUid"] = uid
        old = Decimal(money(item["oldSellPrice"]))
        require(old > 0, "OLD_PRICE_REQUIRED")
        item["presetPrice"] = amount
        item["discount"] = (
            format(
                (Decimal(amount) * 100 / old).quantize(Decimal(".01"), rounding=ROUND_HALF_UP), ".2f"
            )
            .rstrip("0")
            .rstrip(".")
        )
        tiers = item["productCustomerPrices"]
        require(isinstance(tiers, list), "MEMBER_SCHEMA")
        tier_ids = [exact_id(tier["customerCategoryUid"]) for tier in tiers]
        require(
            len(set(tier_ids)) == len(tier_ids) and set(categories) <= set(tier_ids), "MEMBER_SCOPE"
        )
        for tier in tiers:
            require(set(tier) == {"customerCategoryUid", "price", "productUid"}, "MEMBER_SCHEMA")
            require(exact_id(tier["productUid"]) == uid, "MEMBER_SCOPE")
            tier["customerCategoryUid"] = exact_id(tier["customerCategoryUid"])
            tier["productUid"] = uid
            if exact_id(tier["customerCategoryUid"]) in categories:
                tier["price"] = amount
    require(seen == set(expected), "PRODUCT_SCOPE")
    rule.update(id="0", userId=operation, assignUserIds=stores, timeType="0", executionType="0")
    if scope["operationKey"] not in rule["remark"]:
        rule["remark"] = (rule["remark"] + " [" + scope["operationKey"] + "]").strip()
    return {
        "schemaVersion": 1,
        "rule": rule,
        "productDiscounts": items,
        "beforeItems": copy.deepcopy(source["items"]),
        "scope": {
            **copy.deepcopy(scope),
            "operationUserId": operation,
            "assignUserIds": stores,
            "categoryUids": categories,
            "products": [{"uid": uid, "barcode": barcode} for uid, barcode in expected.items()],
        },
        "price": amount,
    }


def save_form(plan):
    fields = []
    for key, value in plan["rule"].items():
        if key == "assignUserIds":
            fields.extend(("rule[assignUserIds][]", exact_id(store)) for store in value)
        else:
            fields.append(("rule[" + key + "]", str(value)))
    fields.append(
        (
            "productDiscounts",
            json.dumps(plan["productDiscounts"], ensure_ascii=False, separators=(",", ":")),
        )
    )
    return urllib.parse.urlencode(fields)


def verify_rule(plan, rule, rule_id):
    require(
        exact_id(rule["id"]) == exact_id(rule_id)
        and exact_id(rule["userId"]) == plan["scope"]["operationUserId"],
        "RULE_IDENTITY",
    )
    require(
        sorted(map(exact_id, rule["assignUserIds"])) == sorted(plan["scope"]["assignUserIds"]),
        "RULE_STORE_SCOPE",
    )
    require(
        str(rule["executionType"]) == "0" and plan["scope"]["operationKey"] in rule["remark"],
        "RULE_SCOPE",
    )
    products = rule["products"]
    require(len(products) == len(plan["productDiscounts"]), "RULE_PRODUCT_SCOPE")
    actual = {exact_id(row.get("productTxtUid", row.get("productUid"))): row for row in products}
    require(len(actual) == len(products), "RULE_PRODUCT_SCOPE")
    for wanted in plan["productDiscounts"]:
        row = actual.get(wanted["productUid"])
        require(
            row is not None and money(row["presetPrice"]) == money(wanted["presetPrice"]), "RULE_PRICE"
        )
        tiers = row["productCustomerPrices"]
        values = {
            exact_id(tier.get("customerCategoryTxtUid", tier.get("customerCategoryUid"))): money(
                tier["price"]
            )
            for tier in tiers
        }
        require(
            len(values) == len(tiers)
            and values
            == {
                exact_id(t["customerCategoryUid"]): money(t["price"])
                for t in wanted["productCustomerPrices"]
            },
            "RULE_MEMBER_PRICE",
        )
    require(type(rule["state"]) is int and rule["state"] in (0, 1), "RULE_STATE")
    return rule["state"]


def verify_baseline(plan, products):
    expected = {
        (store, row["uid"])
        for store in plan["scope"]["assignUserIds"]
        for row in plan["scope"]["products"]
    }
    seen = set()
    old = {exact_id(row["productUid"]): row for row in plan["beforeItems"]}
    for product in products:
        store, uid = exact_id(product["userId"]), exact_id(product["uid"])
        require(
            store in set(plan["scope"]["assignUserIds"]) | {plan["scope"]["operationUserId"]}
            and uid in old,
            "BASELINE_SCOPE",
        )
        if store not in plan["scope"]["assignUserIds"]:
            continue
        require((store, uid) not in seen, "BASELINE_SCOPE")
        seen.add((store, uid))
        source = old[uid]
        require(
            product["barcode"] == source["barcode"]
            and money(product["sellPrice"]) == money(source["oldSellPrice"]),
            "CONCURRENT_PRICE_CHANGE",
        )
        require(money(product["sellPrice2"]) == money(source["sellPrice2"]), "CONCURRENT_PRICE_CHANGE")
        tiers = {
            exact_id(t["categoryUid"]): money(t["price"])
            for t in product["customerPrices"]
            if exact_id(t.get("customerUid", "0")) == "0"
        }
        source_tiers = {
            exact_id(t["customerCategoryUid"]): money(t["price"])
            for t in source["productCustomerPrices"]
        }
        require(tiers == source_tiers, "CONCURRENT_MEMBER_PRICE_CHANGE")
    require(seen == expected, "BASELINE_INCOMPLETE")


def verify_products(plan, before, after):
    require(len(before) == len(after), "READBACK_INCOMPLETE")
    actual = {exact_id(p["id"]): copy.deepcopy(p) for p in after}
    require(
        len(actual) == len(after) and set(actual) == {exact_id(p["id"]) for p in before},
        "READBACK_IDENTITY",
    )
    changed, differences = 0, []
    allowed_uids = {row["uid"] for row in plan["scope"]["products"]}
    for original in before:
        require(
            exact_id(original["uid"]) in allowed_uids
            and exact_id(original["userId"])
            in set(plan["scope"]["assignUserIds"]) | {plan["scope"]["operationUserId"]},
            "BASELINE_SCOPE",
        )
        expected = copy.deepcopy(original)
        current = actual[exact_id(original["id"])]
        if exact_id(original["userId"]) in plan["scope"]["assignUserIds"]:
            changed += 1
            old_price = original["sellPrice"]
            expected["sellPrice"] = float(plan["price"])
            for tier in expected["customerPrices"]:
                if (
                    exact_id(tier["categoryUid"]) in plan["scope"]["categoryUids"]
                    and exact_id(tier.get("customerUid", "0")) == "0"
                ):
                    tier["price"] = float(plan["price"])
            for timing in expected.get("ProductTimingRuleList", []):
                if (
                    all(str(timing.get(k)) == "0" for k in ("id", "uid", "userId", "productUid"))
                    and timing.get("atLeastMinutes") == timing.get("excessMinutes") == 0
                    and timing.get("excessAmount") == old_price
                ):
                    timing["excessAmount"] = float(plan["price"])
            if "updatedDatetime" in expected:
                expected["updatedDatetime"] = current.get("updatedDatetime")
        for row in (expected, current):
            row["customerPrices"] = sorted(
                row["customerPrices"],
                key=lambda t: (
                    exact_id(t["categoryUid"]),
                    exact_id(t.get("customerUid", "0")),
                    exact_id(t["id"]),
                ),
            )
        if expected != current:
            differences.append(exact_id(original["id"]))
    require(
        changed == len(plan["scope"]["assignUserIds"]) * len(plan["scope"]["products"]),
        "READBACK_INCOMPLETE",
    )
    return {
        "verified": not differences,
        "checkedRecords": len(before),
        "affectedRecords": changed,
        "mismatchedProductIds": differences,
    }


def write_journal(path, value, exclusive=False):
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def execute_plan(session, plan, seeds, journal_path):
    """One Save and one Batch maximum. Existing journals are read-only recovery."""
    path = Path(journal_path)
    require(
        not path.resolve().is_relative_to(Path(__file__).resolve().parents[1]), "PACKAGE_DATA_LOCATION"
    )
    fingerprint = hashlib.sha256(
        json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise QueryError("RECONCILE_REQUIRED") from None
        require(
            isinstance(saved, dict)
            and saved.get("fingerprint") == fingerprint
            and saved.get("ruleId")
            and isinstance(saved.get("before"), list),
            "RECONCILE_REQUIRED",
        )
        rule = session.read_rule(saved["ruleId"])
        state = verify_rule(plan, rule, saved["ruleId"])
        after = session.read_products(saved["before"])
        report = verify_products(plan, saved["before"], after)
        return {
            **report,
            "ruleId": saved["ruleId"],
            "orderNumber": rule.get("orderNumber"),
            "state": state,
            "readOnlyRecovery": True,
            "replayAllowed": False,
            "executed": state == 1 and report["verified"],
        }
    before = session.read_products(seeds)
    verify_baseline(plan, before)
    # A reviewed stable operation key also guards against reruns with a different journal path.
    instant = datetime.fromisoformat(plan["rule"]["executionTime"])
    listing = session.post(
        "/Product/LoadProductPriceScheduleList",
        {
            "userId": plan["scope"]["operationUserId"],
            "beginDatetime": (instant - timedelta(days=2)).strftime("%Y-%m-%d 00:00:00"),
            "endDatetime": (instant + timedelta(days=2)).strftime("%Y-%m-%d 23:59:59"),
            "keyword": plan["productDiscounts"][0]["barcode"],
        },
    )
    require(listing.get("successed") is True and isinstance(listing.get("view"), str), "SCHEDULE_LIST")
    require(plan["scope"]["operationKey"] not in html.unescape(listing["view"]), "EXISTING_OPERATION")
    journal = {"fingerprint": fingerprint, "stage": "save_submitted", "before": before}
    write_journal(path, journal, exclusive=True)
    try:
        session.confirm_store()
        reply = session.post(
            "/Product/SaveProductPriceSchedule",
            urllib.parse.parse_qsl(save_form(plan), keep_blank_values=True),
        )
        require(reply.get("successed") is True and reply.get("ruleId") is not None, "SAVE_UNCERTAIN")
        journal.update(stage="saved", ruleId=exact_id(reply["ruleId"]))
        write_journal(path, journal)
        rule = session.read_rule(journal["ruleId"])
        state = verify_rule(plan, rule, journal["ruleId"])
        if state == 0:
            journal["stage"] = "execute_submitted"
            write_journal(path, journal)
            session.confirm_store()
            try:
                response = session.post("/Product/BatchProductPriceSchedule", {"id": journal["ruleId"]})
                journal["acknowledged"] = response.get("successed") is True
            except Exception:  # noqa: BLE001 - only independent readback can resolve the outcome
                journal["executionResponseUncertain"] = True
            write_journal(path, journal)
        rule = session.read_rule(journal["ruleId"])
        state = verify_rule(plan, rule, journal["ruleId"])
        report = verify_products(plan, before, session.read_products(before))
        journal["stage"] = "complete" if state == 1 and report["verified"] else "review_required"
        write_journal(path, journal)
        return {
            **report,
            "ruleId": journal["ruleId"],
            "orderNumber": rule.get("orderNumber"),
            "state": state,
            "executed": journal["stage"] == "complete",
            "replayAllowed": False,
        }
    except Exception:
        journal["reconcileRequired"] = True
        write_journal(path, journal)
        raise
