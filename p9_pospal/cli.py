"""Agent-facing commands. All results and errors are single JSON documents."""

import argparse
import json
import sys

from . import prices
from .demo import Demo
from .skill import web
from .skill.pricing import require
from .stores import STORES, bindings, branch, positive_id


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        # argparse's usual message contains untrusted argument values.
        raise web.QueryError("ARGUMENTS")


def parser():
    root = Parser(prog="p9-pospal", description="P9 Card Game · PosPal web back office")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities", help="List implemented modes without opening a session")

    def scoped(p, *, simulation=False):
        modes = p.add_mutually_exclusive_group(required=True)
        modes.add_argument("--demo", action="store_true", help="Offline synthetic data")
        if not simulation:
            modes.add_argument("--web", action="store_true", help="Authorized PosPal dashboard reads")
            p.add_argument(
                "--login-mode",
                choices=["owner", "staff"],
                help="Explicit login mode for the selected accounts (web only)",
            )
        p.add_argument(
            "--store",
            type=branch,
            required=True,
            action="append",
            help="London, CW or RR. Repeat for independent account lookups.",
        )

    check = commands.add_parser("check", help="Verify each requested store identity")
    scoped(check)
    products = commands.add_parser("products", help="Look up products and selling prices")
    scoped(products)
    selectors = products.add_mutually_exclusive_group(required=True)
    selectors.add_argument("--keyword")
    selectors.add_argument("--barcode", help="Exact main or alternate barcode, as text")
    selectors.add_argument("--product-id", action="append", help="Record ID. Single store, repeatable.")
    products.add_argument("--disabled", action="store_true", help="Search only disabled products")
    products.add_argument("--max-pages", type=int, default=20, help="1 to 100, 50 rows per page")
    sub = commands.add_parser("prices", help="Immediate retail and existing tier price schedules")
    actions = sub.add_subparsers(dest="action", required=True)
    impact = actions.add_parser(
        "impact", help="Estimate changes by exact barcode without a native form"
    )
    scoped(impact)
    impact.add_argument("--barcode", required=True)
    impact.add_argument("--to", required=True, help="New selling price as a decimal")
    impact.add_argument(
        "--tier", action="append", default=[], help="Also adjust this existing tier UID. Repeatable."
    )
    for action, description in (
        ("plan", "Validate and preview exact changes without writing"),
        ("simulate", "Exercise the reviewed plan against synthetic data only"),
    ):
        p = actions.add_parser(action, help=description)
        scoped(p, simulation=action == "simulate")
        p.add_argument("--issuer", choices=["HQ", *STORES], required=True, help="Operation account")
        p.add_argument("--job", required=True, help="Private skill JSON file or - for stdin")
        if action == "simulate":
            p.add_argument("--plan-id", required=True, help="Digest returned by prices plan --demo")
    return root


def capabilities():
    return {
        "channel": "web-back-office",
        "stores": STORES,
        "loginModes": ["owner", "staff"],
        "roleVerified": False,
        "commands": {
            "check": ["web", "demo"],
            "products": ["web", "demo"],
            "prices impact": ["web", "demo"],
            "prices plan": ["web", "demo"],
            "prices simulate": ["demo"],
        },
        "deferred": ["desktop-client", "public-api"],
    }


def read_store(args, store, demo):
    if args.command == "check":
        with store.session(demo):
            return {"identityVerified": True, "writePermission": "unverified", "complete": True}
    result = web.query_products(
        store.origin,
        store.user_id,
        product_ids=args.product_id or (),
        keyword=args.keyword,
        barcode=args.barcode,
        enable="0" if args.disabled else "1",
        max_pages=args.max_pages,
        credentials=store.credentials() if demo is None else None,
        opener=demo.opener(store.user_id) if demo is not None else None,
    )
    # Keep the confirmed alias and product identifiers. Do not print account IDs.
    for item in result["products"]:
        item.pop("userId")
        require(item["uid"] is not None, "PRODUCT_UID_MISMATCH")
    if "search" in result:
        result["search"].pop("keyword")
    return result


def dispatch(args):
    if args.command == "capabilities":
        return capabilities(), 0
    demo = Demo() if args.demo else None
    stores = bindings(args.store, demo, getattr(args, "login_mode", None))
    if args.command == "prices":
        if args.action == "impact":
            return prices.impact(stores, demo, args.barcode, args.to, args.tier), 0
        job = prices.load_job(args.job)
        prepared = prices.preview(job, stores, args.issuer, demo)
        if args.action == "simulate":
            return prices.simulate(prepared, demo, args.plan_id), 0
        return prepared.summary, 0

    if args.command == "products" and args.product_id:
        require(len(stores) == 1 and not args.disabled, "PRODUCT_ID_SCOPE")
        for product_id in args.product_id:
            positive_id(product_id)
    results = {}
    for name, store in stores.items():
        try:
            results[name] = read_store(args, store, demo)
        except web.QueryError as error:
            results[name] = {"error": error.code, "complete": False}
    complete = all(result["complete"] for result in results.values())
    failed = all("error" in result for result in results.values())
    return {"stores": results, "complete": complete}, (1 if failed else 0 if complete else 2)


def main(argv=None):
    envelope = {"schemaVersion": 1, "liveWrites": False}
    try:
        args = parser().parse_args(argv)
        if args.command != "capabilities":
            envelope["mode"] = "demo" if args.demo else "web"
        payload, code = dispatch(args)
        text = json.dumps({**envelope, **payload}, ensure_ascii=False, allow_nan=False)
    except Exception as error:  # noqa: BLE001 - final redaction boundary
        reason = error.code if isinstance(error, web.QueryError) else "UNEXPECTED_RESPONSE"
        text = json.dumps({**envelope, "error": reason, "complete": False})
        code = 1
    print(text, file=sys.stderr if code == 1 else sys.stdout)
    return code
