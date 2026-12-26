"""Resolve explicit accounts and store identities for the PosPal web client."""

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .skill import web
from .skill.pricing import require

STORES = {"London": "London", "CW": "Canary Wharf", "RR": "Roman Road"}
ALIASES = {
    "london": "London",
    "rr": "RR",
    "roman road": "RR",
    "bow": "RR",
    "cw": "CW",
    "canary wharf": "CW",
}


def branch(text):
    alias = ALIASES.get(text.strip().lower())
    require(alias, "UNKNOWN_STORE")
    return alias


def positive_id(value):
    require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value), "ID_REQUIRED_AS_STRING")
    return value


def project_env():
    # Running from the checkout should work even when the caller's cwd differs.
    root = Path(__file__).resolve().parents[1]
    if (root / "p9-pospal").is_file() and (root / "pyproject.toml").is_file():
        return root / ".env"
    return Path.cwd() / ".env"


def read_env():
    """Read data once per command, never source a shell file or alter os.environ."""
    selected = os.environ.get("POSPAL_CREDENTIALS_FILE")
    default = project_env()
    path = Path(selected) if selected else default
    if selected:
        require(path.is_absolute() and path.is_file(), "ACCESS_SOURCE")
        if path != default:
            for root in (Path.cwd().resolve(), Path(__file__).resolve().parents[1]):
                require(not path.resolve().is_relative_to(root), "PRIVATE_FILE_LOCATION")
    if path == default:
        require(not path.is_symlink() and (not path.exists() or path.is_file()), "ACCESS_SOURCE")
    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        if not selected:
            return ""
        raise web.QueryError("ACCESS_SOURCE") from None
    except (OSError, UnicodeError):
        raise web.QueryError("ACCESS_SOURCE") from None


def settings(text):
    parsed = web.parse_credentials(text)

    def get(*keys):
        for source in (os.environ, parsed):
            values = set()
            for key in keys:
                items = [source.get(key)] if source is os.environ else source.get(key, [])
                require(len(items) <= 1, "CREDENTIAL_CONFLICT")
                values.update(item for item in items if item)
            require(len(values) <= 1, "CREDENTIAL_CONFLICT")
            if values:
                return values.pop()
        return None

    return get


@dataclass(frozen=True)
class Store:
    alias: str
    user_id: str
    origin: str
    block: str
    mode: str | None = None
    env_text: str = field(default="", repr=False, compare=False)

    def credentials(self):
        return web.resolve_credentials(block=self.block, mode=self.mode, local_texts=[self.env_text])

    @contextmanager
    def session(self, demo):
        credentials = self.credentials() if demo is None else None
        opener = demo.opener(self.user_id) if demo is not None else None
        client = web.Session(self.origin, self.user_id, opener)
        try:
            if credentials is not None:
                client.login(credentials)
            client.confirm_store()
            yield client
        finally:
            client.close()


def configured_id(get, alias):
    return get(f"POSPAL_{alias.upper()}_USER_ID", f"P9_POSPAL_{alias.upper()}_USER_ID")


def bindings(aliases, demo, login_mode=None, *, login_alias=None):
    require(len(aliases) == len(set(aliases)), "DUPLICATE_STORE")
    if demo is not None:
        require(login_mode is None, "LOGIN_MODE_WEB_ONLY")
        return {alias: Store(alias, demo.ids[alias], demo.origin, "") for alias in aliases}

    text = read_env()
    get = settings(text)
    configured = {}
    for alias in (*STORES, "HQ"):
        uid = configured_id(get, alias)
        if uid:
            configured[alias] = positive_id(uid)
    require(len(set(configured.values())) == len(configured), "DUPLICATE_STORE_MAPPING")
    result = {}
    for alias in aliases:
        key = alias.upper()
        actor_key = login_alias.upper() if login_alias else key
        origin = (get(f"POSPAL_{actor_key}_URL") or get("POSPAL_URL") or "").rstrip("/")
        require(origin, "SETUP_REQUIRED")
        require(re.fullmatch(r"https://[a-z0-9]+(?:-[a-z0-9]+)*\.pospal\.cn", origin), "ORIGIN")
        require(alias in configured, "MISSING_STORE_MAPPING")
        block = get(f"P9_POSPAL_{key}_BLOCK") or alias.lower()
        require(
            re.fullmatch(r"[a-z][a-z0-9_-]*", block) and block not in ("master", "default"), "BLOCK"
        )
        mode = login_mode or get(f"POSPAL_{actor_key}_LOGIN_MODE") or get("POSPAL_LOGIN_MODE")
        require(mode in (None, "owner", "staff"), "LOGIN_MODE")
        result[alias] = Store(alias, configured[alias], origin, block, mode, text)
    require(len({store.block for store in result.values()}) == len(result), "DUPLICATE_STORE_BLOCK")
    return result


def issuer_id(stores, demo, alias):
    if alias in stores:
        return stores[alias].user_id
    require(alias in ("HQ", "London"), "ISSUER_SCOPE")
    value = (
        demo.ids[alias]
        if demo is not None
        else configured_id(settings(next(iter(stores.values())).env_text), alias)
    )
    require(value, "MISSING_ISSUER_MAPPING")
    return positive_id(value)
