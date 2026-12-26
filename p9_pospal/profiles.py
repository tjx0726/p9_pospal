"""Named login profiles. Session lifetime is one command, never a cookie file."""

import configparser
import os
import re
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import routes
from .skill import web
from .skill.pricing import require
from .stores import STORES, Store, bindings, branch, settings


@dataclass(frozen=True)
class Profile:
    name: str
    login: str
    targets: tuple[str, ...]
    mode: str | None


def resolve(args):
    """Built-ins work without a config file. Custom profiles may pin a target and mode."""
    flags = {
        getattr(args, key) for key in ("profile", "root_profile", "group_profile") if hasattr(args, key)
    }
    require(len(flags) <= 1, "PROFILE_CONFLICT")
    explicit = next(iter(flags), None)
    require(explicit != "", "PROFILE")
    env = {} if args.demo else os.environ
    name = explicit or env.get("P9_POSPAL_PROFILE") or "London"
    require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", name), "PROFILE")
    mode = getattr(args, "login_mode", None)
    default = None
    if name.lower() in {"london", "cw", "rr", "bow", "direct"}:
        require(not getattr(args, "config_file", None), "BUILTIN_PROFILE")
        login = name = "direct" if name.lower() == "direct" else branch(name)
    else:
        require(not args.demo, "PROFILE_CONFIG_WEB_ONLY")
        provided = getattr(args, "config_file", None)
        path = Path(provided).resolve() if provided else env.get("P9_POSPAL_CONFIG_FILE")
        require(path and Path(path).is_absolute(), "UNKNOWN_PROFILE")
        config = configparser.ConfigParser(interpolation=None)
        try:
            with Path(path).open(encoding="utf-8-sig") as stream:
                config.read_file(stream)
        except (configparser.Error, OSError, UnicodeError):
            raise web.QueryError("PROFILE_CONFIG") from None
        require(name in config.sections() and not config.defaults(), "UNKNOWN_PROFILE")
        section = config[name]
        require(
            set(section) <= {"login", "store", "login_mode"} and section.get("login"), "PROFILE_CONFIG"
        )
        login = branch(section["login"])
        if "store" in section:
            default = branch(section["store"])
        if "login_mode" in section:
            pinned = section["login_mode"]
            require(pinned in ("owner", "staff") and mode in (None, pinned), "PROFILE_LOGIN_MODE")
            mode = pinned

    targets = tuple(args.store or ())
    if not targets and (default or login in ("CW", "RR")):
        targets = (default or login,)
    require(targets, "STORE_REQUIRED")
    require(len(set(targets)) == len(targets), "DUPLICATE_STORE")
    if default:
        require(targets == (default,), "PROFILE_STORE_MISMATCH")
    if login in ("CW", "RR"):
        require(targets == (login,), "PROFILE_STORE_MISMATCH")
    return Profile(name, login, targets, mode)


def normal(label):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(label or "").casefold())


def selector(client, account):
    result = client.request(routes.SELECTOR, {"withParent": True})
    require(isinstance(result, dict) and result.get("successed") is True, "STORE_SELECTOR_CONTRACT")
    rows = result.get("stores")
    require(
        isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows),
        "STORE_SELECTOR_CONTRACT",
    )
    by_id = {web.exact_id(row.get("id")): row for row in rows}
    require(
        len(rows) == len(by_id)
        and all(type(r.get("isParent")) is int and r["isParent"] in (0, 1) for r in rows),
        "STORE_MISMATCH",
    )
    require([uid for uid, r in by_id.items() if r["isParent"]] == [client.login_id], "STORE_MISMATCH")
    require(
        [uid for uid, r in by_id.items() if r.get("account") == account] == [client.login_id],
        "STORE_MISMATCH",
    )
    return by_id


@dataclass(frozen=True)
class Target(Store):
    """Expose only the scoped context to the existing price and product readers."""

    pool: object = None

    def session(self, demo):
        return self.pool.reader(self.alias)


class Connections:
    def __init__(self, profile, demo):
        self.profile, self.demo = profile, demo
        names = list(profile.targets)
        if profile.login != "direct" and profile.login not in names:
            names.append(profile.login)
        self.accounts = bindings(
            names, demo, profile.mode, login_alias=None if profile.login == "direct" else profile.login
        )
        self.stack = ExitStack()
        self.sessions = {}
        self.failures = {}
        self.stores = {}
        for name in profile.targets:
            target = self.accounts[name]
            login = self.actor(name)
            self.stores[name] = Target(
                name, target.user_id, login.origin, login.block, login.mode, login.env_text, self
            )

    def actor(self, name):
        return self.accounts[name if self.profile.login == "direct" else self.profile.login]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stack.close()
        self.sessions.clear()

    def connect(self, login):
        if login.alias in self.failures:
            raise web.QueryError(*self.failures[login.alias])
        if login.alias not in self.sessions:
            try:
                self.sessions[login.alias] = self.stack.enter_context(login.session(self.demo))
            except web.QueryError as exc:
                if exc.stage and self.profile.login != "direct" and len(self.stores) > 1:
                    exc.stage = "shared_" + exc.stage
                self.failures[login.alias] = (exc.code, exc.stage)
                raise
        return self.sessions[login.alias]

    @contextmanager
    def reader(self, name):
        login, store = self.actor(name), self.stores[name]
        parent = self.connect(login)
        if login.alias == name:
            client = parent
            row = {}
        else:
            require(login.alias == "London", "PROFILE_STORE_MISMATCH")
            account = login.credentials()["account"] if self.demo is None else "London"
            visible = selector(parent, account)
            require(store.user_id in visible, "STORE_NOT_VISIBLE")
            row = visible[store.user_id]
            if self.demo is None:
                # A swapped pair of otherwise valid numeric IDs is still the wrong store.
                # Account names are optional. Never retrieve a branch password for a parent read.
                key = f"POSPAL_{self.accounts[name].block.upper()}_ACCOUNT"
                mapped = settings(login.env_text)(key, web.canonical(key))
                require(not mapped or row.get("account") == mapped, "STORE_MAPPING_MISMATCH")
            # The actor stays signed in as London. Only the request filter and expected
            # record owner change. No store-switch endpoint, no default target fallback.
            client = parent.scoped_reader(store.user_id)
        client.alias = name
        client.chain_member = client is not parent
        client.labels = {normal(name), normal(STORES[name])}
        if name == "RR":
            client.labels.add("bow")
        for key in ("account", "storeName"):
            if normal(row.get(key)):
                client.labels.add(normal(row[key]))
        try:
            yield client
            client.confirm_store()
            if client is not parent:
                check = selector(client, account)
                require(
                    store.user_id in check
                    and check[store.user_id].get("account") == row.get("account"),
                    "STORE_SCOPE_CHANGED",
                )
        finally:
            if client is not parent:
                client.close()
