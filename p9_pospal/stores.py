"""Resolve explicit branch mappings before accessing a PosPal web session."""

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .skill import web
from .skill.pricing import require

STORES = {"RR": "Roman Road", "CW": "Canary Wharf"}
ALIASES = {"rr": "RR", "roman road": "RR", "bow": "RR", "cw": "CW", "canary wharf": "CW"}


def branch(text):
    alias = ALIASES.get(text.strip().lower())
    require(alias, "UNKNOWN_STORE")
    return alias


def positive_id(value):
    require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value), "ID_REQUIRED_AS_STRING")
    return value


@dataclass(frozen=True)
class Store:
    alias: str
    user_id: str
    origin: str
    block: str

    def credentials(self):
        # Never infer an account from a checkout or a nearby .env. The host selects
        # an owner block explicitly. Resolve nothing in demo mode.
        selected = os.environ.get("POSPAL_CREDENTIALS_FILE")
        if selected:
            path = Path(selected)
            require(path.is_absolute() and path.is_file(), "ACCESS_SOURCE")
            for root in (Path.cwd().resolve(), Path(__file__).resolve().parents[1]):
                require(not path.resolve().is_relative_to(root), "PRIVATE_FILE_LOCATION")
        return web.resolve_credentials(
            block=self.block,
            # Respect employee mode even when an owner password is also bound.
            # The skill rejects ambiguous identities and unsupported staff login.
            mode=os.environ.get("POSPAL_LOGIN_MODE"),
            credential_file=selected,
            local_texts=None if selected else [],
        )

    @contextmanager
    def session(self, demo):
        opener = demo.opener(self.user_id) if demo is not None else None
        client = web.Session(self.origin, self.user_id, opener)
        try:
            if demo is None:
                client.login(self.credentials())
            client.confirm_store()
            yield client
        finally:
            client.close()


def bindings(aliases, demo):
    require(len(aliases) == len(set(aliases)), "DUPLICATE_STORE")
    if demo is not None:
        return {alias: Store(alias, demo.ids[alias], demo.origin, "") for alias in aliases}

    origin = os.environ.get("POSPAL_URL", "").rstrip("/")
    require(origin, "SETUP_REQUIRED")
    require(re.fullmatch(r"https://[a-z0-9]+(?:-[a-z0-9]+)*\.pospal\.cn", origin), "ORIGIN")
    configured = {}
    for alias in (*STORES, "HQ"):
        uid = os.environ.get(f"P9_POSPAL_{alias}_USER_ID")
        if uid:
            configured[alias] = positive_id(uid)
    require(len(set(configured.values())) == len(configured), "DUPLICATE_STORE_MAPPING")
    result = {}
    for alias in aliases:
        require(alias in configured, "MISSING_STORE_MAPPING")
        block = os.environ.get(f"P9_POSPAL_{alias}_BLOCK", alias.lower())
        require(
            re.fullmatch(r"[a-z][a-z0-9_-]*", block) and block not in ("master", "default"), "BLOCK"
        )
        result[alias] = Store(alias, configured[alias], origin, block)
    require(len({store.block for store in result.values()}) == len(result), "DUPLICATE_STORE_BLOCK")
    return result


def issuer_id(stores, demo, alias):
    if alias in stores:
        return stores[alias].user_id
    require(alias == "HQ", "ISSUER_SCOPE")
    value = demo.ids["HQ"] if demo is not None else os.environ.get("P9_POSPAL_HQ_USER_ID")
    require(value, "MISSING_ISSUER_MAPPING")
    return positive_id(value)
