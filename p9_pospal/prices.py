"""Prepare a bounded, independently checked, two-store price preview."""

import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from .skill import pricing
from .skill.pricing import money, require
from .skill.web import QueryError, exact_id, query_products
from .stores import issuer_id, positive_id


def _unique_keys(items):
    result = dict(items)
    require(len(result) == len(items), "DUPLICATE_JSON_KEY")
    return result


def load_job(filename):
    limit = 2 * 1024 * 1024
    try:
        if filename == "-":
            raw = sys.stdin.buffer.read(limit + 1)
        else:
            with Path(filename).open("rb") as file:
                raw = file.read(limit + 1)
        require(len(raw) <= limit, "JOB_TOO_LARGE")
        return json.loads(raw, object_pairs_hook=_unique_keys, parse_constant=_reject_constant)
    except (ValueError, OSError, RecursionError):
        raise QueryError("INVALID_JOB") from None


def _reject_constant(_):
    raise QueryError("INVALID_JOB")


def _scope(job, stores, issuer):
    # The input form, requested aliases and host-configured IDs are independent.
    require(set(job) == {"source", "scope", "price", "productSeeds"}, "JOB_FIELDS")
    scope = job["scope"]
    require(
        set(scope) == {"operationUserId", "assignUserIds", "products", "categoryUids", "operationKey"},
        "SCOPE_INPUT",
    )
    require(positive_id(scope["operationUserId"]) == issuer, "ISSUER_SCOPE")
    target_ids = {store.user_id for store in stores.values()}
    require({positive_id(x) for x in scope["assignUserIds"]} == target_ids, "STORE_SCOPE")
    for tier in scope["categoryUids"]:
        positive_id(tier)
    for item in scope["products"]:
        require(
            set(item) == {"uid", "barcode"}
            and isinstance(item["barcode"], str)
            and item["barcode"].strip(),
            "PRODUCT_SCOPE",
        )
        positive_id(item["uid"])
    require(isinstance(job["price"], str), "PRICE_INPUT")
    source = job["source"]
    require(set(source) == {"rule", "items"}, "PRICE_FORM")
    for item in source["items"]:
        require(set(item) == pricing.ITEM_FIELDS, "UNSUPPORTED_PRICE_ROW")
        for tier in item["productCustomerPrices"]:
            money(tier["price"])
    plan = pricing.prepare_plan(source, scope, job["price"])
    datetime.strptime(plan["rule"]["executionTime"], "%Y-%m-%d %H:%M:%S")
    expected = {(store, row["uid"]) for store in target_ids for row in scope["products"]}
    seeds = job["productSeeds"]
    require(isinstance(seeds, list) and len(seeds) == len(expected), "BASELINE_INCOMPLETE")
    used = set()
    for seed in seeds:
        require(set(seed) == {"id", "uid", "userId"}, "PRODUCT_IDENTITY")
        pair = (positive_id(seed["userId"]), positive_id(seed["uid"]))
        record = positive_id(seed["id"])
        require(pair in expected and record not in used, "PRODUCT_IDENTITY")
        expected.remove(pair)
        used.add(record)
    return plan


def general_prices(record):
    """Keep personal exceptions out of both the preview and its output."""
    prices = {}
    for tier in record["customerPrices"]:
        require("customerUid" in tier, "MEMBER_SCHEMA")
        if exact_id(tier["customerUid"]) != "0":
            continue
        category = exact_id(tier["categoryUid"])
        require(exact_id(tier.get("categoryTxtUid", category)) == category, "MEMBER_SCOPE")
        require(category not in prices, "MEMBER_SCOPE")
        prices[category] = money(tier["price"])
    return prices


def impact_row(store, product, price, categories):
    changes = []
    retail = money(product["sellPrice"])
    if retail != price:
        changes.append({"field": "sellPrice", "from": retail, "to": price})
    if categories:
        levels = general_prices(product)
        for category in categories:
            require(category in levels, "MEMBER_SCOPE")
            if levels[category] != price:
                changes.append(
                    {
                        "field": "memberPrice",
                        "categoryUid": category,
                        "from": levels[category],
                        "to": price,
                    }
                )
    return {
        "store": store,
        "id": exact_id(product["id"]),
        "uid": exact_id(product["uid"]),
        "barcode": product["barcode"],
        "changes": changes,
    }


def impact_summary(rows):
    return {
        "checkedRecords": len(rows),
        "changedRecords": sum(bool(row["changes"]) for row in rows),
        "changedFields": sum(len(row["changes"]) for row in rows),
        "rows": rows,
        "applied": False,
    }


def impact(stores, demo, barcode, amount, categories):
    """An estimate only. Never construct a writable native form from search DTOs."""
    price = money(amount)
    require(barcode.strip() == barcode and barcode, "PRODUCT_INPUT")
    require(len({positive_id(uid) for uid in categories}) == len(categories), "MEMBER_SCOPE")
    rows = []
    for alias, store in stores.items():
        with store.session(demo) as session:
            result = query_products(store.origin, store.user_id, barcode=barcode, opener=session.opener)
            require(result["complete"], "INCOMPLETE_COVERAGE")
            require(result["products"], "NO_ENABLED_MATCH")
            require(len(result["products"]) == 1, "AMBIGUOUS_BARCODE")
            match = result["products"][0]
            product = session.read_product(match["id"])
            require(
                exact_id(product["uid"]) == match["uid"]
                and product["barcode"] == match["barcode"]
                and product["sellPrice"] == match["sellPrice"]
                and str(product["enable"]) == "1",
                "CONCURRENT_PRODUCT_CHANGE",
            )
            require(
                barcode == product["barcode"]
                or any(r["extBarcode"] == barcode for r in product.get("productExtBarcodes") or []),
                "CONCURRENT_PRODUCT_CHANGE",
            )
            rows.append(impact_row(alias, product, price, categories))
    require(len({row["uid"] for row in rows}) == 1, "CROSS_STORE_SKU_MISMATCH")
    return {
        "estimateOnly": True,
        "scope": "enabled",
        "targetPrice": price,
        "categoryUids": categories,
        **impact_summary(rows),
    }


def read_baseline(stores, seeds, demo):
    baseline = []
    for store in stores.values():
        with store.session(demo) as session:
            for seed in seeds:
                if seed["userId"] != store.user_id:
                    continue
                record = session.read_product(seed["id"])
                require(exact_id(record["uid"]) == seed["uid"], "PRODUCT_UID_MISMATCH")
                baseline.append(record)
    return baseline


@dataclass
class Preview:
    plan: dict
    seeds: list
    summary: dict


def preview(job, stores, issuer, demo):
    try:
        owner = issuer_id(stores, demo, issuer)
        plan = _scope(job, stores, owner)
        seeds = job["productSeeds"]
        baseline = read_baseline(stores, seeds, demo)
        pricing.verify_baseline(plan, baseline)
        by_id = {store.user_id: name for name, store in stores.items()}
        rows = [
            impact_row(by_id[exact_id(p["userId"])], p, plan["price"], plan["scope"]["categoryUids"])
            for p in baseline
        ]
        binding = {
            "v": 1,
            "mode": "demo" if demo else "web",
            "issuer": issuer,
            "stores": by_id,
            "origin": next(iter(stores.values())).origin,
            "plan": plan,
            "seeds": seeds,
            "before": baseline,
        }
        encoded = json.dumps(binding, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        summary = {
            "planId": hashlib.sha256(encoded).hexdigest(),
            "issuer": issuer,
            "targetStores": list(stores),
            "baselineVerified": True,
            **impact_summary(rows),
        }
        return Preview(plan, seeds, summary)
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        raise QueryError("INVALID_JOB_OR_BASELINE") from None


def simulate(prepared, demo, plan_id):
    """Exercise the skill's save/read/execute/read contract against synthetic records only."""
    require(demo is not None, "LIVE_WRITE_DISABLED")
    require(plan_id == prepared.summary["planId"], "PLAN_CHANGED")
    if not prepared.summary["changedRecords"]:
        return {"planId": plan_id, "simulated": True, "noop": True, "audit": [], "applied": False}
    # Include the unassigned issuer copies in the preservation check.
    source = prepared.plan["scope"]["operationUserId"]
    uids = {seed["uid"] for seed in prepared.seeds}
    protected = [
        row
        for row in demo.products
        if str(row["userId"]) == source
        and row["uid"] in uids
        and source not in prepared.plan["scope"]["assignUserIds"]
    ]
    with TemporaryDirectory(prefix="p9-pospal-demo-") as temp:
        journal = Path(temp) / "demo.json"
        result = pricing.execute_plan(demo, prepared.plan, prepared.seeds + protected, journal)
        # Re-open the journal to verify that recovery cannot re-submit a Save or Batch.
        recovered = pricing.execute_plan(demo, prepared.plan, prepared.seeds, journal)
        require(
            recovered["readOnlyRecovery"]
            and recovered["executed"]
            and result["executed"]
            and demo.events.count("save") == 1
            and demo.events.count("execute") <= 1,
            "RECONCILE_REQUIRED",
        )
    return {
        "planId": plan_id,
        "simulated": True,
        "applied": False,
        "simulatedResult": result,
        "readOnlyRecoveryVerified": True,
        "audit": demo.events,
        "completedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
