"""Agent-facing commands. All results and errors are single JSON documents."""

import argparse
import json
import sys

from . import operations, prices, profiles, reports, routes
from .demo import Demo
from .skill import web
from .skill.pricing import require
from .stock_evidence import annotate_stock
from .stores import STORES, branch, positive_id


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        # argparse's usual message contains untrusted argument values.
        raise web.QueryError("ARGUMENTS")


QUERIES = {
    "check": "Verify login and target visibility",
    "stores": "Check requested chain members",
    "account": "Signed-in store and configured time zone",
    "payments": "Payment methods in dashboard order",
    "products": "Product details and sellPrice",
    "categories": "Product categories",
    "suppliers": "Supplier selector by store, optionally filter by name or number",
    "stock": "Exact SKU or keyword stock, including stock flags",
    "inventory": "Paged stock report for enabled products, including category names",
    "stock-history": "Native stock changes for one exact SKU",
    "purchases": "Purchase orders",
    "flows": "Stock flow documents",
    "movements": "Inbound and outbound item lines",
    "members": "Member profiles by creation store",
    "recharges": "Membership recharge history",
    "cashiers": "Cashier record IDs and status",
    "logs": "Operation log metadata, no raw log text",
    "sales summary": "Business summary, sales and receipts",
    "sales ranking": "All product sales ranked by quantity or amount",
    "sales lines": "Itemized ticket lines with itemRemark",
    "sales tickets": "Sales receipts with ticketRemark",
    "prices list": "Price schedules assigned to the selected store",
    "status": "Lifecycle schedules for the signed-in branch",
    "dashboard overview": "Dashboard totals and e-shop receipts",
    "dashboard top": "Native quantity and amount leaderboards",
    "dashboard alerts": "Current dashboard alerts",
    "dashboard special": "Reversals, returns, free orders and gifts",
    "dashboard targets": "Current month target and progress",
    "presales": "Presale campaigns where the service is available",
}


def profile_option(p, prefix=""):
    p.add_argument(
        "--profile",
        dest=prefix + "profile",
        default=argparse.SUPPRESS,
        help="London (default), CW, RR, direct, or a named profile",
    )


def scoped(p, *, simulation=False):
    profile_option(p)
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument("--demo", action="store_true", help="Offline synthetic data")
    if not simulation:
        modes.add_argument("--web", action="store_true", help="Authorized PosPal dashboard reads")
        p.add_argument(
            "--login-mode", choices=["owner", "staff"], help="Explicit login mode (web only)"
        )
    p.add_argument(
        "--store",
        type=branch,
        action="append",
        help="London, CW or RR. Repeat for separate results. Branch profiles pin their store.",
    )


def query_options(p, kind):
    p.set_defaults(kind=kind)
    scoped(p)
    if kind in ("products", "stock"):
        selectors = p.add_mutually_exclusive_group(required=True)
        selectors.add_argument("--keyword")
        selectors.add_argument("--barcode", help="Exact main or alternate barcode as text")
        selectors.add_argument(
            "--product-id", action="append", help="Local ID. Single store, repeatable."
        )
        p.add_argument("--max-pages", type=int, default=20, help="1 to 100, 50 rows per page")
    if kind in ("products", "stock", "stock-history"):
        p.add_argument("--disabled", action="store_true", help="Search only disabled products")
    if kind == "stock-history":
        p.add_argument("--barcode", required=True)
    if kind in {*routes.PAGES, "ranking"}:
        p.add_argument("--page-size", type=int, default=100)
        p.add_argument("--max-pages", type=int, default=20, help="1 to 100. Exit 2 if truncated.")
    if kind in (
        "suppliers",
        "ranking",
        "lines",
        "members",
        "purchases",
        "movements",
        "schedules",
        "status",
        "presales",
    ):
        p.add_argument("--keyword")
    if kind in ("flows", "tickets"):
        p.add_argument("--sn", dest="keyword", help="Document number")
    if kind == "members":
        p.add_argument(
            "--identify", action="store_true", help="Include name and number for a targeted search"
        )
    if kind == "recharges":
        p.add_argument("--payment", help="Exact dashboard payment option, e.g. Card or Cash")
    if kind == "ranking":
        p.add_argument("--sort", choices=["quantity", "amount"], default="quantity")
    if kind == "tickets":
        p.add_argument("--reversed", action="store_true", help="Reversed tickets only")
    if kind == "logs":
        p.add_argument("--source", choices=["web", "client"], default="web")
    if kind in {
        "summary",
        "ranking",
        "lines",
        "tickets",
        "overview",
        "top",
        "special",
        "stock-history",
        "purchases",
        "flows",
        "movements",
        "recharges",
        "logs",
        "schedules",
        "status",
    }:
        dates = p.add_mutually_exclusive_group()
        dates.add_argument("--date", help="London date YYYY-MM-DD, defaults to today")
        dates.add_argument("--period", choices=["today", "yesterday", "week", "month"])
        dates.add_argument("--from", dest="start", help="Inclusive start date")
        p.add_argument("--to", dest="end", help="Inclusive end date")


def parser():
    root = Parser(prog="p9-pospal", description="P9 Card Game · PosPal web back office")
    profile_option(root, "root_")
    root.add_argument("--config-file", help="Named profile INI. Use with --profile.")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities", help="List implemented modes without opening a session")
    groups = {}
    for command, description in QUERIES.items():
        group, _, leaf = command.partition(" ")
        if not leaf:
            p = commands.add_parser(command, help=description)
        else:
            if group not in groups:
                family = commands.add_parser(group, help=f"{group.capitalize()} queries")
                profile_option(family, "group_")
                groups[group] = family.add_subparsers(dest="action", required=True)
            p = groups[group].add_parser(leaf, help=description)
        query_options(p, "schedules" if group == "prices" else leaf or command)
    actions = groups["prices"]
    impact = actions.add_parser(
        "impact", help="Estimate changes by exact barcode without a native form"
    )
    scoped(impact)
    impact.add_argument("--barcode", required=True)
    impact.add_argument("--to", required=True, help="New selling price as a decimal")
    impact.add_argument("--tier", action="append", default=[], help="Existing tier UID. Repeatable.")
    for action, description in (
        ("plan", "Validate and preview exact changes without writing"),
        ("simulate", "Exercise the reviewed plan against synthetic data only"),
    ):
        p = actions.add_parser(action, help=description)
        scoped(p, simulation=action == "simulate")
        p.add_argument("--issuer", choices=["HQ", *STORES], required=True, help="Operation account")
        p.add_argument("--job", required=True, help="Private price job JSON file or - for stdin")
        if action == "simulate":
            p.add_argument("--plan-id", required=True, help="Digest returned by prices plan --demo")
    ops = commands.add_parser("ops", help="Plan, inspect or submit a private operation")
    actions = ops.add_subparsers(dest="action", required=True)
    for action in ("plan", "apply"):
        p = actions.add_parser(action)
        profile_option(p)
        modes = p.add_mutually_exclusive_group(required=True)
        modes.add_argument("--demo", action="store_true", help="Synthetic in-memory operation")
        if action == "plan":
            modes.add_argument("--web", action="store_true", help="Authorized read-only preview")
        else:
            modes.add_argument(
                "--submit", action="store_true", help="Submit a separately authorized live job"
            )
            p.add_argument("--plan-id", required=True)
        p.add_argument("--job", required=True)
        p.add_argument("--store", type=branch, action="append", required=True)
        p.add_argument("--login-mode", choices=["owner", "staff"])
    return root


def capabilities():
    return {
        "channel": "web-back-office",
        "stores": STORES,
        "defaultProfile": "London",
        "profiles": ["London", "CW", "RR", "direct"],
        "loginModes": ["owner", "staff"],
        "roleVerified": False,
        "commands": {
            **{name: ["web", "demo"] for name in QUERIES},
            "ops plan": ["web", "demo"],
            "ops apply": ["submit", "demo"],
            "prices impact": ["web", "demo"],
            "prices plan": ["web", "demo"],
            "prices simulate": ["demo"],
        },
        "operations": {
            "submit": sorted(operations.WRITES),
            "inspect": list(operations.INSPECT),
            "liveVerified": False,
            "transfer": {
                "profile": "London",
                "stages": ["create", "dispatch", "receive"],
                "valuation": ["last", "average"],
                "cost": "Native quote on create, original document on subsequent stages",
                "disabledDestination": "Existing SKU only, requires native selection at each stage",
                "verification": "Linked documents, per-SKU movements and both stores' stock",
            },
            "stockCorrection": {
                "actions": ["stock.set", "stocktake.apply"],
                "maxLines": 100,
                "supports": [
                    "ordinary",
                    "disabled",
                    "independent-stock variants",
                    "case-linked independent SKUs",
                ],
                "verification": "product, specification order, case links and editStock per changed SKU",
            },
            "stocktake": "stocktake.finish creates native history from a summarized scheme. stocktake.apply only adjusts products",
        },
        "limitations": {
            "logs": "metadata only",
            "presales": "requires the native campaign table",
            "account": "time zone may be missing",
            "cashiers": "identifiers, role and status",
            "ledger": "landing page only",
            "branchProfile": ["account", "status", "logs --source client"],
        },
        "deferred": ["desktop-client", "public-api"],
    }


def read_store(args, client):
    if args.kind not in ("products", "stock"):
        return reports.query(client, args)
    result = web.query_products(
        client.origin,
        client.user_id,
        session=client,
        product_ids=args.product_id or (),
        keyword=args.keyword,
        barcode=args.barcode,
        enable="0" if args.disabled else ("all" if args.barcode is not None else "1"),
        max_pages=args.max_pages,
        include_stock=args.kind == "stock",
    )
    if args.kind == "stock":
        annotate_stock(client, result)
    for item in result["products"]:
        item.pop("userId")
        require(item["uid"] is not None, "PRODUCT_UID_MISMATCH")
    if "search" in result:
        result["search"].pop("keyword")
    return result


def execute(args, connections):
    stores, demo = connections.stores, connections.demo
    if args.command == "prices" and args.action != "list":
        if args.action == "impact":
            return prices.impact(stores, demo, args.barcode, args.to, args.tier), 0
        prepared = prices.preview(prices.load_job(args.job), stores, args.issuer, demo)
        if args.action == "simulate":
            return prices.simulate(prepared, demo, args.plan_id), 0
        return prepared.summary, 0

    reports.prepare(args)
    if getattr(args, "product_id", None):
        require(len(stores) == 1 and not args.disabled, "PRODUCT_ID_SCOPE")
        for product_id in args.product_id:
            positive_id(product_id)
    if getattr(args, "identify", False):
        require(args.keyword, "MEMBER_SEARCH_REQUIRED")
    results = {}
    for name, store in stores.items():
        try:
            if args.kind in ("status", "account") or getattr(args, "source", None) == "client":
                require(connections.actor(name).alias == name, "BRANCH_PROFILE_REQUIRED")
            with store.session(demo) as session:
                result = read_store(args, session)
            results[name] = result
        except web.QueryError as error:
            results[name] = {"error": error.code, "complete": False}
            if error.stage:
                results[name]["stage"] = error.stage
    complete = all(result["complete"] for result in results.values())
    failed = all("error" in result for result in results.values())
    return {"stores": results, "complete": complete}, (1 if failed else 0 if complete else 2)


def dispatch(args):
    if args.command == "capabilities":
        return capabilities(), 0
    profile = profiles.resolve(args)
    if args.command == "ops":
        return operations.run(args, profile)
    with profiles.Connections(profile, Demo() if args.demo else None) as connections:
        result, code = execute(args, connections)
    return {"profile": profile.name, **result}, code


def main(argv=None):
    envelope = {"schemaVersion": 1, "liveWrites": False}
    try:
        args = parser().parse_args(argv)
        if args.command != "capabilities":
            envelope["mode"] = "demo" if args.demo else "web"
        if getattr(args, "submit", False):
            envelope.update(mode="submit", liveWrites=True)
        payload, code = dispatch(args)
        text = json.dumps({**envelope, **payload}, ensure_ascii=False, allow_nan=False)
    except Exception as error:  # noqa: BLE001 - final redaction boundary
        reason = error.code if isinstance(error, web.QueryError) else "UNEXPECTED_RESPONSE"
        text = json.dumps(
            {**envelope, **getattr(error, "progress", {}), "error": reason, "complete": False}
        )
        code = 1
    print(text, file=sys.stderr if code == 1 else sys.stdout)
    return code
