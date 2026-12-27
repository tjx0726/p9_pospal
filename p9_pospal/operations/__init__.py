"""One explicitly scoped job, with separate read, synthetic and submission modes."""

import hashlib
import os
import re
import stat
from contextlib import ExitStack
from copy import copy
from pathlib import Path

from .. import profiles, routes
from ..prices import load_job
from ..skill.web import QueryError
from . import correction, directory, disable, merchandising, stocktake, variants
from .adjust import adjust
from .catalog import price
from .core import encode, now, positive, require
from .purchase import purchase
from .transfer import transfer

WRITES = {
    "product.disable": "/Product/BatchUpdateProductEnable",
    "product.create": "/Product/SaveProduct",
    "product.update": "/Product/SaveProduct",
    "product.copy": "/Product/CopyNewProductsToStores",
    "variant.create": correction.VARIANT_ROUTE,
    "variant.group": correction.VARIANT_ROUTE,
    "variant.copy": "/Product/CopyNewProductsToStores",
    "category.create": "/Category/AddNewCategory",
    "category.rename": "/Category/Update",
    "category.delete": "/Category/Delete",
    "supplier.create": "/Supplier/SaveSupplier",
    "supplier.update": "/Supplier/SaveSupplier",
    "supplier.enable": "/Supplier/ChangeSupplierEnabled",
    "stocktake.finish": stocktake.FINISH,
    "stock.set": "/Product/SaveProduct",
    "stocktake.apply": "/Product/SaveProduct",
    "product.barcode": "/Product/SaveProduct",
    "price.create": "/Product/SaveProductPriceSchedule",
    "purchase.create": "/ProductPurchase/CreateProductPurchase",
    "purchase.confirm": "/ProductPurchase/AuditProductPurchase",
    "purchase.receive": "/ProductPurchase/CreateStockFlowIn",
    "transfer.create": "/StockFlow/CreateStockFlowOut",
    "transfer.dispatch": "/StockFlow/ConfirmStockFlowOutAndCreateStockFlowIn",
    "transfer.receive": "/StockFlow/ConfirmStockFlowIn",
}
INSPECT = (
    "supplier.inspect",
    "variant.inspect",
    "stocktake.inspect",
    "price.inspect",
    "purchase.inspect",
    "transfer.inspect",
)
GET = {
    "/ProductPurchase/AddNewProductPurchase",
    "/StockFlow/StockFlowOut",
    "/Product/ProductPriceScheduleOrder",
}
POST = {
    disable.CHECK,
    routes.SUPPLIER,
    routes.CATEGORY,
    directory.LIST,
    directory.FIND,
    stocktake.SUMMARY,
    stocktake.LIST,
    stocktake.DRAWER,
    stocktake.CONFIRM,
    "/Product/LoadProductPriceScheduleList",
    "/Product/FindProductPriceSchedule",
    "/ProductPurchase/FindProductPurchaseWithItems",
    "/ProductPurchase/LoadProductPurchaseSummary",
    "/ProductPurchase/LoadProductPurchaseByPage",
    "/StockFlow/LoadUserProcessSetting",
    "/StockFlow/QueryProduct",
    "/StockFlow/LoadStockFlowSummary",
    "/StockFlow/LoadStockFlowByPage",
    "/StockFlow/LoadStockFlow",
    "/StockFlow/LoadStockFlowJson",
    "/Inventory/LoadStockChangeHistory",
    "/Product/LoadProductSummary",
    "/Product/LoadProductsByPage",
    "/Product/FindProduct",
}


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


class Adapter:
    def __init__(self, session):
        self.session = session
        self.user_id = session.user_id
        self.snapshots = {}
        self.locked = False

    def request(self, path):
        require(path in GET, "READ_ONLY_ROUTE")
        return self._send(path, None)

    def _send(self, path, form):
        # The original login and all scoped readers retain their read-only route sets.
        client = copy(self.session)
        if form is None:
            client.GET = client.GET | {path}
        else:
            client.POST = client.POST | {path}
        return client.request(path, form)

    def post(self, path, form):
        require(path in POST, "READ_ONLY_ROUTE")
        result = self._send(path, form)
        require(isinstance(result, dict) and result.get("successed") is True, "READ_CONTRACT")
        if path == "/Product/FindProduct":
            p = result["product"]
            key = str(p["userId"]) + "/" + str(p["id"])
            fingerprint = digest(
                [
                    p,
                    result.get("moreSpecProducts"),
                    result.get("caseproductItems"),
                    result.get("specProductOrders"),
                ]
            )
            if self.locked:
                require(self.snapshots.get(key) == fingerprint, "CONCURRENT_CHANGE")
            else:
                self.snapshots[key] = fingerprint
        return result

    def submit(self, action, form):
        self.locked = False
        if action == "category.create":
            allocated = self._send(directory.CATEGORY_UID, {})
            require(isinstance(allocated, dict) and allocated.get("successed") is True, "CATEGORY_UID")
            form = dict(form, uid=positive(allocated["uid"]))
        if action in ("stock.set", "stocktake.apply") and "productsJson" in form:
            return self._send(correction.VARIANT_ROUTE, form)
        reply = self._send(WRITES[action], form)
        if action == "category.create" and isinstance(reply, dict):
            reply["allocatedUid"] = form["uid"]
        return reply


class Context:
    def __init__(self, job, stores, api, directory):
        self.job, self.stores, self.read = job, stores, api
        self.parent = api.user_id
        self.action = job["action"]
        self.key = job.get("key", "")
        self.apply = False
        self.directory = directory
        self.events = []
        self.plan = None

    def actor(self, store):
        require(store == self.parent, "ACTOR_SCOPE")
        return self.read

    def store(self, name):
        require(name in self.stores, "STORE_SCOPE")
        return self.stores[name]

    def record(self, state, **details):
        entry = dict(
            time=now().isoformat(),
            state=state,
            action=self.action,
            planId=self.plan,
            stores=list(self.stores),
            **details,
        )
        if self.directory:
            directory = self.directory
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = directory.lstat()
            require(
                stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
                "PRIVATE_DIRECTORY",
            )
            path = directory / (self.key + ".jsonl")
            flags = (
                os.O_WRONLY | os.O_NOFOLLOW | (os.O_APPEND if self.events else os.O_CREAT | os.O_EXCL)
            )
            try:
                fd = os.open(path, flags, 0o600)
            except FileExistsError:
                raise QueryError("JOURNAL_EXISTS_READ_ONLY_RECONCILIATION_REQUIRED") from None
            with os.fdopen(fd, "a") as stream:
                stream.write(encode(entry) + "\n")
                stream.flush()
                os.fsync(fd)
        self.events.append(entry)

    def write(self, action, store, form, verify, **evidence):
        require(self.apply and action == self.action and action in WRITES, "WRITE_SCOPE")
        actor = self.actor(store)
        if isinstance(actor, Adapter):
            actor.session.confirm_store()
        self.record("submitted", **evidence)
        try:
            reply = actor.submit(action, form)
            require(isinstance(reply, dict) and reply.get("successed") is True, "OUTCOME_UNKNOWN")
        except Exception as exc:
            if isinstance(exc, QueryError) and exc.code in ("BUSINESS_REJECTED", "ACCESS_OR_SESSION"):
                self.record("rejected_or_session_lost")
                if exc.code == "BUSINESS_REJECTED" and action.startswith("transfer."):
                    raise QueryError(action.upper().replace(".", "_") + "_REJECTED") from None
                raise
            self.record("response_uncertain")
            reply = {}
        else:
            ids = {
                k: positive(reply[k])
                for k in ("ruleId", "purchaseId", "sfId", "productUid")
                if re.fullmatch("[1-9][0-9]*", str(reply.get(k)))
            }
            self.record("acknowledged", **ids)
        try:
            result = verify(reply)
        except Exception:
            self.record("unresolved")
            raise
        self.record(
            "verified",
            **{
                k: result[k]
                for k in (
                    "ruleId",
                    "purchaseId",
                    "outId",
                    "inId",
                    "inboundId",
                    "stockTakingId",
                    "orderNo",
                    "uid",
                    "id",
                    "created",
                )
                if k in result
            },
        )
        return dict(result, verified=True, responseUncertain=not bool(reply))


def scope(job, profile):
    action = job.get("action")
    require(action in WRITES or action in INSPECT, "JOB_ACTION")
    if action in WRITES:
        require(re.fullmatch(r"[A-Za-z0-9_-]{8,64}", job.get("key", "")), "JOB_KEY")
    family = action.split(".")[0]
    copying = action in ("product.copy", "variant.copy")
    if copying:
        targets = ["London", job["store"]]
    elif family == "transfer":
        targets = [job["source"], job["destination"]]
    elif family == "price":
        targets = job["stores"]
    else:
        targets = [job["store"]]
    require(
        isinstance(targets, list)
        and len(targets) == len(set(targets))
        and set(targets) == set(profile.targets),
        "STORE_SCOPE",
    )
    require(
        profile.login == ("London" if family in ("price", "transfer") else targets[0]), "ACTOR_SCOPE"
    )
    if action in ("stock.set", "stocktake.apply"):
        return correction.correct
    if action in ("stocktake.inspect", "stocktake.finish"):
        return stocktake.native
    if action == "product.disable":
        return disable.disable
    if family == "product" and action != "product.barcode":
        return merchandising.manage
    if family == "variant":
        return variants.manage
    if family == "category":
        return directory.category
    if family == "supplier":
        return directory.supplier
    return {"price": price, "transfer": transfer, "purchase": purchase}.get(family, adjust)


def process(ctx, handler, identity, plan_id):
    preview = handler(ctx)
    ctx.plan = digest(
        [identity, ctx.parent, ctx.stores, ctx.job, preview, getattr(ctx.read, "snapshots", {})]
    )
    if plan_id is not None:
        require(plan_id == ctx.plan and ctx.action in WRITES, "PLAN_MISMATCH")
        if isinstance(ctx.read, Adapter):
            ctx.read.locked = True
        ctx.preview = preview
        ctx.apply = True
        return handler(ctx)
    return dict(preview, planId=ctx.plan)


def run(args, profile):
    if args.demo:
        require(profile.mode is None, "LOGIN_MODE_WEB_ONLY")
    else:
        path = Path(args.job)
        require(
            not path.resolve().is_relative_to(Path(__file__).resolve().parents[2]), "PRIVATE_LOCATION"
        )
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "PRIVATE_JOB",
        )
    job = load_job(args.job)
    require(isinstance(job, dict) and args.store, "JOB_SCOPE")
    handler = scope(job, profile)
    with ExitStack() as stack:
        if args.demo:
            from .synthetic import STORES, Server

            server = Server()
            api = server.connect(STORES[profile.login])
            server.prepare(job["action"])
            stores = {name: STORES[name] for name in profile.targets}
            directory = None
            identity = "synthetic"
        else:
            pool = stack.enter_context(profiles.Connections(profile, None))
            for name in pool.stores:
                with pool.reader(name):
                    pass
            account = pool.accounts[profile.login]
            api = Adapter(pool.connect(account))
            stores = {name: s.user_id for name, s in pool.stores.items()}
            directory = Path.home() / ".local/state/p9-pospal/operations"
            credentials = account.credentials()
            identity = [
                account.origin,
                profile.name,
                credentials["mode"],
                credentials["account"],
                credentials.get("staff_id"),
            ]
        ctx = Context(job, stores, api, directory)
        try:
            result = process(ctx, handler, identity, getattr(args, "plan_id", None))
        except Exception as exc:
            if not ctx.events:
                raise
            error = QueryError(exc.code if isinstance(exc, QueryError) else "OUTCOME_UNKNOWN")
            error.progress = {
                "recovery": "read_only",
                "verifiedSteps": sum(e["state"] == "verified" for e in ctx.events),
            }
            raise error from None
        return {
            "action": ctx.action,
            "synthetic": args.demo,
            "profile": profile.name,
            "stores": list(stores),
            "result": result,
        }, 0
