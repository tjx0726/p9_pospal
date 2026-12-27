"""Adapted from p9_skills@5ca3807 p9-pospal-web/scripts/query_products.py."""

import gzip
import http.client
import http.cookiejar
import io
import json
import math
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from copy import copy
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from ..routes import READS, SELECTOR


class QueryError(Exception):
    def __init__(self, code, stage=None):
        self.stage = stage
        self.code = code
        super().__init__(code)


def transport_code(error):
    # Only fixed codes leave this boundary. Reasons may contain credentials.
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    if isinstance(error, TimeoutError):
        return "TRANSPORT_TIMEOUT"
    if isinstance(error, socket.gaierror):
        return "TRANSPORT_DNS"
    if isinstance(error, ssl.SSLError):
        return "TRANSPORT_TLS"
    if isinstance(error, (gzip.BadGzipFile, EOFError, zlib.error)):
        return "RESPONSE_COMPRESSION"
    if isinstance(error, UnicodeDecodeError):
        return "RESPONSE_ENCODING"
    if isinstance(error, http.client.IncompleteRead):
        return "RESPONSE_INCOMPLETE"
    if isinstance(error, ConnectionError):
        return "TRANSPORT_CONNECTION"
    if isinstance(error, http.client.HTTPException):
        return "RESPONSE_PROTOCOL"
    if isinstance(error, OSError):
        return "TRANSPORT_IO"
    return "TRANSPORT_OR_RESPONSE"


def exact_id(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return value
    if type(value) is int and value >= 0:
        return str(value)
    raise QueryError("PRODUCT_INPUT")


def canonical(key):
    name = re.sub(r"\s+", "", key).lower()
    if name in ("pospal_url", "pospal_store", "pospal_login_mode"):
        return name.upper()
    if re.fullmatch(r"(?:p9_)?pospal_(?:london|cw|rr|hq)_(?:url|user_id|login_mode|block)", name):
        return name.upper()
    aliases = {
        "账号": "account",
        "门店账号": "account",
        "密码": "password",
        "门店密码": "password",
        "总店账号": "master_account",
        "主账号": "master_account",
        "总店密码": "master_password",
        "主账号密码": "master_password",
        "工号": "staff_id",
        "员工工号": "staff_id",
        "工号密码": "staff_password",
        "员工密码": "staff_password",
    }
    if name in aliases:
        return aliases[name]
    match = re.fullmatch(
        r"pospal_([a-z][a-z0-9_-]*?)_(staff_id|staff_password|username|account|password)", name
    )
    if match:
        block, kind = match.groups()
        if kind.startswith("staff_"):
            return f"{block}.{kind}"
        if kind == "account":
            kind = "username"
        if block == "master":
            return "master_" + ("account" if kind == "username" else "password")
        if re.fullmatch(r"account[0-9]+", block):
            return block + ("_password" if kind == "password" else "")
        return block + (".account" if kind == "username" else ".password")
    match = re.fullmatch(r"(?:门店|子账号)([0-9]+)(账号|密码)?", name)
    if match:
        return "account" + match[1] + ("_password" if match[2] == "密码" else "")
    if re.fullmatch(r"account[0-9]+密码", name):
        return name.replace("密码", "_password")
    return (
        name
        if re.fullmatch(
            r"master_(?:account|password)|account[0-9]+(?:_password)?|account|password|staff_id|staff_password",
            name,
        )
        else None
    )


def parse_credentials(text):
    entries, section = {}, ""
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if re.fullmatch(r"\[[^\]]+\]", line):
            section = line[1:-1].strip()
            continue
        parts = re.split(r"[=:：]", line, maxsplit=1)
        if len(parts) != 2:
            continue
        label, value = (part.strip() for part in parts)
        key = canonical(label)
        if key is None:
            if not value:
                section = label
            continue
        if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1]
        if section and key in ("account", "password", "staff_id", "staff_password"):
            key = section + "." + key
        entries.setdefault(key, []).append(value)
    return entries


def resolve_credentials(
    block=None,
    project_dir=".",
    credential_file=None,
    runtime=None,
    bindings=None,
    local_texts=None,
    denied=False,
    mode=None,
):
    if denied:
        raise QueryError("ACCESS_OR_SESSION")
    runtime = os.environ if runtime is None else runtime
    bindings = {} if bindings is None else bindings
    parsed = None

    def present(value):
        return (
            isinstance(value, str)
            and value.strip()
            and not re.fullmatch(r"<[^>]+>|\{\{.*\}\}|REPLACE_.*|YOUR_.*", value.strip())
        )

    def local(key):
        nonlocal parsed
        if parsed is None:
            texts = local_texts
            if texts is None:
                selected = credential_file or runtime.get("POSPAL_CREDENTIALS_FILE")
                paths = [Path(project_dir) / selected] if selected else []
                texts = []
                for file in paths:
                    try:
                        texts.append(file.read_text(encoding="utf-8-sig"))
                    except FileNotFoundError:
                        pass
                    except OSError:
                        raise QueryError("ACCESS_SOURCE") from None
            parsed = [parse_credentials(text) for text in texts]
        values = []
        for entries in parsed:
            candidates = entries.get(key, [])
            if len(candidates) > 1:
                raise QueryError("CREDENTIAL_CONFLICT")
            values.extend(value for value in candidates if present(value))
        if len(set(values)) > 1:
            raise QueryError("CREDENTIAL_CONFLICT")
        return values[0] if values else None

    def get(key):
        names = [key]
        match = re.fullmatch(r"(master)_(account|password)", key) or re.fullmatch(
            r"([a-z][a-z0-9_-]*)\.(account|password|staff_id|staff_password)", key
        )
        numbered = re.fullmatch(r"(account[0-9]+)(_password)?", key)
        if match:
            names.append(f"pospal_{match[1]}_{match[2]}")
            if match[2] == "account":
                names.append(f"pospal_{match[1]}_username")
        elif numbered:
            names.append("pospal_" + numbered[1] + ("_password" if numbered[2] else "_username"))
        names = set(names) | {name.upper() for name in names if name.startswith("pospal_")}
        for source, entries in (("runtime", runtime), ("binding", bindings)):
            try:
                values = [entries.get(name) for name in names if present(entries.get(name))]
            except Exception:  # noqa: BLE001 - never echo a host secret provider's exception
                raise QueryError("ACCESS_SOURCE") from None
            if len(set(values)) > 1:
                raise QueryError("CREDENTIAL_CONFLICT")
            if values:
                return values[0], source
        return local(key), "local"

    block = block or get("POSPAL_STORE")[0]
    if not block and get("account")[0]:
        block = "default"
    if not block:
        raise QueryError("QUERY_SETUP_REQUIRED")
    if block == "default":
        local("account")
        keys = {canonical(key) or key for key in (*runtime, *bindings)} | {
            key for entries in parsed for key in entries
        }
        if any(
            re.fullmatch(r"master_account|account[0-9]+|.+\.account", key) and get(key)[0]
            for key in keys
        ):
            raise QueryError("CREDENTIAL_CONFLICT")
    key = (
        "account"
        if block == "default"
        else "master_account"
        if block == "master"
        else block
        if re.fullmatch(r"account[0-9]+", block)
        else block + ".account"
    )
    password_key = (
        "password"
        if block == "default"
        else "master_password"
        if block == "master"
        else block + "_password"
        if re.fullmatch(r"account[0-9]+", block)
        else block + ".password"
    )
    account, account_source = get(key)
    if not account:
        raise QueryError("QUERY_SETUP_REQUIRED")
    if ":" in account:
        raise QueryError("ACCOUNT_FORMAT")
    mode = mode or get(f"POSPAL_{block.upper()}_LOGIN_MODE")[0] or get("POSPAL_LOGIN_MODE")[0]
    if mode not in (None, "owner", "staff"):
        raise QueryError("LOGIN_MODE")
    staff_prefix = "" if block == "default" else block + "."
    # An explicitly selected login only resolves its own password.
    if mode != "staff":
        password, password_source = get(password_key)
    if mode != "owner":
        staff_id, staff_source = get(staff_prefix + "staff_id")
        staff_password, staff_password_source = get(staff_prefix + "staff_password")
    if mode is None:
        # Never borrow a global employee identity for a named store.
        if staff_prefix and (get("staff_id")[0] or get("staff_password")[0]):
            raise QueryError("LOGIN_MODE_REQUIRED")
        if password and not (staff_id or staff_password):
            mode = "owner"
        elif not password and staff_id and staff_password:
            mode = "staff"
        elif password and (staff_id or staff_password):
            raise QueryError("LOGIN_MODE_REQUIRED")
        else:
            raise QueryError("QUERY_SETUP_REQUIRED")
    if mode == "staff":
        if not (staff_id and staff_password):
            raise QueryError("STAFF_SETUP_REQUIRED")
        if ":" in staff_id or staff_id != staff_id.strip():
            raise QueryError("STAFF_ID_FORMAT")
        if (
            staff_password_source == "local"
            and staff_source != "local"
            and local(staff_prefix + "staff_id") not in (None, staff_id)
        ):
            raise QueryError("CREDENTIAL_CONFLICT")
        if (
            account_source != "local"
            and "local" in (staff_source, staff_password_source)
            and local(key) not in (None, account)
        ):
            raise QueryError("CREDENTIAL_CONFLICT")
        return {"mode": "staff", "account": account, "staff_id": staff_id, "password": staff_password}
    if not password:
        raise QueryError("QUERY_SETUP_REQUIRED")
    if password_source == "local" and account_source != "local" and local(key) not in (None, account):
        raise QueryError("CREDENTIAL_CONFLICT")
    return {"mode": "owner", "account": account, "password": password}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _HomeIdentity(HTMLParser):
    """Identity markers used by the P9 Staff web client. Never run page scripts."""

    def __init__(self):
        super().__init__()
        self.ids = []
        self.accounts = []
        self._depth = 0
        self._parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("id") == "_pospal_track_sdk":
            self.ids.append(attrs.get("userid"))
        if tag == "div":
            if self._depth:
                self._depth += 1
            elif {"yb-menu-storeAccount_header_title", "store"}.issubset(
                (attrs.get("class") or "").split()
            ):
                self._depth = 1
                self._parts = []

    def handle_data(self, data):
        if self._depth:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if tag == "div" and self._depth:
            self._depth -= 1
            if self._depth == 0:
                self.accounts.append("".join(self._parts).strip())


class ProfileHTTPS(urllib.request.HTTPSHandler):
    """Reuse one TLS connection per login. Keep urllib cookie and proxy handling."""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.connection = None
        self.last_request = 0

    def https_open(self, req):
        if req.host != self.host or req.has_proxy() or getattr(req, "_tunnel_host", None):
            return super().https_open(req)
        if time.monotonic() - self.last_request > 20:
            self.close()
        self.last_request = time.monotonic()
        if self.connection is None:
            self.connection = http.client.HTTPSConnection(req.host, timeout=req.timeout)
        else:
            # A reused connection retains the previous request's socket timeout.
            self.connection.timeout = req.timeout
            if self.connection.sock is not None:
                self.connection.sock.settimeout(req.timeout)
        try:
            self.connection.request(
                req.get_method(), req.selector, body=req.data, headers=dict(req.header_items())
            )
            response = self.connection.getresponse()
            response.url = req.full_url
            response.msg = response.reason
            return response
        except Exception:
            self.close()
            raise  # No implicit retries, including sign-in.

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None


def read_bytes(response):
    limit = 8 * 1024 * 1024
    body = response.read(limit + 1)
    if len(body) > limit:
        raise QueryError("RESPONSE_TOO_LARGE")
    if getattr(response, "headers", {}).get("Content-Encoding", "").lower() == "gzip":
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as compressed:
            body = compressed.read(limit + 1)
        if len(body) > limit:
            raise QueryError("RESPONSE_TOO_LARGE")
    return body


class Session:
    LANDING = frozenset({"/Home", "/Dashboard", "/Dashboard/Retail"})
    GET = LANDING | {"/account/signin", "/Setting/Info"}
    POST = READS | frozenset(
        {
            "/account/SignIn",
            "/Product/FindProduct",
            "/Product/LoadProductSummary",
            "/Product/LoadProductsByPage",
        }
    )

    def __init__(self, origin, expected_user_id, opener=None):
        parsed = urllib.parse.urlsplit(origin)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise QueryError("ORIGIN")
        self.origin = "https://" + parsed.netloc
        self.user_id = exact_id(expected_user_id)
        self.login_id = self.user_id
        if isinstance(opener, urllib.request.OpenerDirector) and not any(
            isinstance(handler, NoRedirect) for handler in opener.handlers
        ):
            raise QueryError("REQUEST_CONTEXT_REQUIRED")
        self.jar = None if opener is not None else http.cookiejar.CookieJar()
        self.transport = ProfileHTTPS(parsed.netloc) if opener is None else None
        self.opener = (
            opener
            if opener is not None
            else urllib.request.build_opener(
                NoRedirect(), self.transport, urllib.request.HTTPCookieProcessor(self.jar)
            )
        )

    def close(self):
        if self.transport is not None:
            self.transport.close()
        if self.jar is not None:
            self.jar.clear()

    def scoped_reader(self, target):
        """Fork an in-memory read context after the parent has verified visibility."""
        if self.jar is None:
            # Synthetic transport has no cookie state.
            child = Session(self.origin, target, self.opener)
        else:
            child = Session(self.origin, target)
            for cookie in self.jar:
                child.jar.set_cookie(copy(cookie))
        child.login_id = self.login_id
        return child

    def request(self, relative, form=None, landing_hops=0):
        url = urllib.parse.urljoin(self.origin, relative)
        parsed = urllib.parse.urlsplit(url)
        method = "POST" if form is not None else "GET"
        if (
            "https://" + parsed.netloc != self.origin
            or parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.path not in (self.POST if form is not None else self.GET)
        ):
            raise QueryError("READ_ONLY_ROUTE")
        headers = {
            "Accept": "application/json,text/html;q=0.9",
            "Accept-Encoding": "gzip",
            "Referer": self.origin
            + ("/account/signin" if parsed.path.lower() == "/account/signin" else "/Product/Manage"),
        }
        data = None
        if form is not None:
            pairs = form.items() if isinstance(form, dict) else form
            encoded = []
            for key, value in pairs:
                for item in value if isinstance(value, list) else [value]:
                    if not isinstance(item, (str, int, float, bool)):
                        raise QueryError("FORM_VALUE")
                    encoded.append((key, str(item).lower() if isinstance(item, bool) else item))
            data = urllib.parse.urlencode(encoded).encode()
            headers.update(
                {
                    "Origin": self.origin,
                    "X-Requested-With": "XMLHttpRequest",
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                }
            )
        stage = {
            "/account/signin": "login_page",
            "/account/SignIn": "sign_in",
            "/Setting/Info": "identity",
            SELECTOR: "store_selector",
            "/Product/LoadProductSummary": "product_summary",
            "/Product/LoadProductsByPage": "product_page",
            "/Product/FindProduct": "product_detail",
        }.get(parsed.path, "login_landing" if parsed.path in self.LANDING else "report")
        timeout = 60 if stage == "identity" else 25
        try:
            try:
                response = self.opener.open(
                    urllib.request.Request(url, data=data, headers=headers, method=method),
                    timeout=timeout,
                )
            except urllib.error.HTTPError as error:
                response = error
            with response:
                if urllib.parse.urlsplit(
                    response.geturl()
                ).netloc != parsed.netloc or not response.geturl().startswith(self.origin + "/"):
                    raise QueryError("ORIGIN")
                status = response.status
                if status in (301, 302, 303, 307, 308) and method == "GET" and landing_hops:
                    location = response.headers.get("Location")
                    destination = urllib.parse.urljoin(url, location or "")
                    target = urllib.parse.urlsplit(destination)
                    if (
                        not location
                        or "https://" + target.netloc != self.origin
                        or target.scheme != "https"
                        or target.username
                        or target.password
                        or target.fragment
                        or target.path not in self.LANDING
                    ):
                        raise QueryError("LOGIN_DESTINATION")
                    read_bytes(response)
                    return self.request(destination, landing_hops=landing_hops - 1)
                if status in (401, 403) or 300 <= status < 400:
                    raise QueryError("ACCESS_OR_SESSION")
                if not 200 <= status < 300:
                    raise QueryError("HTTP_OUTCOME")
                body = read_bytes(response)
                text = body.decode("utf-8-sig").strip()
        except QueryError:
            raise
        except Exception as error:  # noqa: BLE001 - redact transport details
            raise QueryError(transport_code(error), stage) from None
        if text.startswith("<"):
            return text
        try:
            value = json.loads(text)
        except (ValueError, TypeError):
            raise QueryError("RESPONSE_CONTRACT", stage) from None
        if not isinstance(value, (dict, list)):
            raise QueryError("RESPONSE_CONTRACT", stage)
        if isinstance(value, dict) and (
            value.get("successed") is False or value.get("success") is False
        ):
            raise QueryError("BUSINESS_REJECTED")
        return value

    def login(self, credentials):
        if credentials.get("mode") not in ("owner", "staff"):
            raise QueryError("LOGIN_MODE")
        staff = credentials["mode"] == "staff"
        login_name = credentials["account"]
        if not login_name or ":" in login_name or not credentials.get("password"):
            raise QueryError("QUERY_SETUP_REQUIRED")
        if staff:
            staff_id = credentials.get("staff_id")
            if not staff_id or ":" in staff_id:
                raise QueryError("STAFF_SETUP_REQUIRED")
            login_name += ":" + staff_id
        self.request("/account/signin")
        answer = self.request(
            "/account/SignIn?noLog=",
            {
                "userName": login_name,
                "password": credentials["password"],
                "returnUrl": "",
                "screenSize": "1920x1080" if staff else "1920*1080",
                **({"employeeSignin": "true"} if staff else {}),
            },
        )
        if (
            not isinstance(answer, dict)
            or answer.get("successed") is not True
            or not isinstance(answer.get("msg"), str)
        ):
            raise QueryError("LOGIN_NOT_COMPLETED")
        next_url = urllib.parse.urlsplit(urllib.parse.urljoin(self.origin, answer["msg"]))
        if (
            next_url.scheme != "https"
            or "https://" + next_url.netloc != self.origin
            or next_url.username
            or next_url.password
            or next_url.fragment
            or next_url.path not in self.LANDING
        ):
            raise QueryError("LOGIN_DESTINATION")
        home = self.request(urllib.parse.urlunsplit(next_url), landing_hops=3)
        if staff:
            marker = _HomeIdentity()
            marker.feed(home if isinstance(home, str) else "")
            marker.close()
            if marker.accounts != [login_name] or marker.ids != [self.user_id]:
                raise QueryError("STAFF_IDENTITY_MISMATCH")

    def confirm_store(self):
        html = self.request("/Setting/Info")
        if isinstance(html, dict):
            parts = [
                html[key]
                for key in ("contentView", "view", "mainTableView", "historySummaryView", "summaryView")
                if isinstance(html.get(key), str)
            ]
            html = parts[0] if len(parts) == 1 else ""
        matches = re.findall(
            r"""\bvar\s+userId\s*=\s*['"]([0-9]+)['"]""", html if isinstance(html, str) else ""
        )
        if matches != [self.login_id]:
            raise QueryError("STORE_MISMATCH")
        zones = re.findall(
            r'<input\b[^>]*name="timeZoneId"\s+value="([a-zA-Z0-9.+/_() -]{1,80})"', html
        )
        return zones[0] if len(zones) == 1 else None

    def read_product(self, product_id):
        return self.read_product_detail(product_id)["product"]

    def read_product_detail(self, product_id):
        self.confirm_store()
        result = self.request("/Product/FindProduct", {"productId": product_id})
        product = (
            result.get("product")
            if isinstance(result, dict) and result.get("successed") is True
            else None
        )
        if not isinstance(product, dict):
            raise QueryError("PRODUCT_CONTRACT")
        if exact_id(product.get("userId")) != self.user_id:
            raise QueryError("PRODUCT_STORE_MISMATCH")
        if exact_id(product.get("id")) != product_id:
            raise QueryError("PRODUCT_ID_MISMATCH")
        return result

    def search(self, keyword, enable, page_size, max_pages):
        self.confirm_store()
        form = {
            "userId": self.user_id,
            "groupBySpu": False,
            "categorysJson": "[]",
            "enable": enable,
            "supplierUid": "",
            "productTagUidsJson": "[]",
            "keyword": keyword.strip(),
        }

        def summary():
            result = self.request("/Product/LoadProductSummary", form)
            count = result.get("totalRecord") if isinstance(result, dict) else None
            if (
                not isinstance(result, dict)
                or result.get("successed") is not True
                or type(count) is not int
                or not 0 <= count <= 9007199254740991
            ):
                raise QueryError("PRODUCT_SUMMARY_CONTRACT")
            return count

        total = summary()
        pages = min(max_pages, (total + page_size - 1) // page_size)
        records, seen = [], set()
        for page in range(1, pages + 1):
            result = self.request(
                "/Product/LoadProductsByPage",
                {**form, "pageIndex": page, "pageSize": page_size, "orderColumn": "", "asc": False},
            )
            if (
                not isinstance(result, dict)
                or result.get("successed") is not True
                or not isinstance(result.get("contentView"), str)
            ):
                raise QueryError("PRODUCT_PAGE_CONTRACT")
            rows = []
            for tag in re.findall(
                r"""<tr\b(?:[^"'<>]|"[^"]*"|'[^']*')*>""", result["contentView"], re.IGNORECASE
            ):
                product_id = re.search(r"""\sdata\s*=\s*["']([0-9]+)["']""", tag, re.IGNORECASE)
                if not product_id:
                    continue
                uid = re.search(r"""\sdata-uid\s*=\s*["']([0-9]+)["']""", tag, re.IGNORECASE)
                if not uid:
                    raise QueryError("PRODUCT_ROW_UID_MISSING")
                if product_id[1] in seen:
                    raise QueryError("PRODUCT_DUPLICATE_ID")
                seen.add(product_id[1])
                rows.append({"id": product_id[1], "uid": uid[1]})
            if len(rows) != min(page_size, total - (page - 1) * page_size):
                raise QueryError("PRODUCT_PAGE_COUNT")
            records.extend(rows)
        self.confirm_store()
        if summary() != total:
            raise QueryError("PRODUCT_TOTAL_CHANGED")
        return {
            "records": records,
            "totalRecord": total,
            "pages": pages,
            "complete": len(records) == total,
        }


def search_barcode(session, barcode, page_size, max_pages):
    # A disabled SKU can also appear in the enabled index. Read its detail once.
    records = {}
    pages = 0
    complete = True
    for status in ("1", "0"):
        part = session.search(barcode, status, page_size, max_pages)
        pages += part["pages"]
        complete = complete and part["complete"]
        for row in part["records"]:
            if records.setdefault(row["id"], row)["uid"] != row["uid"]:
                raise QueryError("PRODUCT_UID_MISMATCH")
    return {
        "records": list(records.values()),
        "totalRecord": len(records) if complete else None,
        "pages": pages,
        "complete": complete,
    }


def query_products(
    origin,
    expected_user_id,
    product_ids=(),
    keyword=None,
    barcode=None,
    enable="1",
    page_size=50,
    max_pages=20,
    credentials=None,
    opener=None,
    session=None,
    include_stock=False,
):
    if (
        not isinstance(product_ids, (list, tuple))
        or sum((bool(product_ids), keyword is not None, barcode is not None)) != 1
        or any(
            value is not None and (not isinstance(value, str) or not value.strip())
            for value in (keyword, barcode)
        )
    ):
        raise QueryError("PRODUCT_INPUT")
    ids = list(dict.fromkeys(exact_id(value) for value in product_ids))
    if (
        enable not in ("0", "1")
        and not (enable == "all" and barcode is not None)
        or type(page_size) is not int
        or page_size not in (10, 20, 50, 100)
        or type(max_pages) is not int
        or not 1 <= max_pages <= 100
    ):
        raise QueryError("PRODUCT_SEARCH_INPUT")
    if session is None and credentials is None and opener is None:
        raise QueryError("QUERY_SETUP_REQUIRED")
    owned = session is None
    if owned:
        session = Session(origin, expected_user_id, opener)
    elif (
        session.user_id != expected_user_id
        or session.origin != origin
        or credentials is not None
        or opener is not None
    ):
        raise QueryError("STORE_MISMATCH")
    try:
        if credentials is not None:
            session.login(credentials)
        session.confirm_store()
        if ids:
            search = {"records": [{"id": value} for value in ids], "complete": True}
        elif enable == "all":
            search = search_barcode(session, barcode, page_size, max_pages)
        else:
            search = session.search(
                keyword if keyword is not None else barcode, enable, page_size, max_pages
            )
        products = []
        other_status = None
        excluded = 0
        for record in search["records"]:
            detail = session.read_product_detail(record["id"])
            product = detail["product"]
            if record.get("uid") and exact_id(product.get("uid")) != record["uid"]:
                raise QueryError("PRODUCT_UID_MISMATCH")
            if any(
                product.get(field) is not None and not isinstance(product[field], str)
                for field in ("name", "barcode")
            ) or str(product.get("enable")) not in ("0", "1"):
                raise QueryError("PRODUCT_CONTRACT")
            if not ids and enable != "all" and str(product["enable"]) != enable:
                # Some native keyword indexes contain both statuses. Exclude a
                # mismatch only if the opposite index confirms the same ID+UID.
                # Keep strict single-status barcode checks for price operations.
                if keyword is None and enable != "0":
                    raise QueryError("PRODUCT_ENABLE_MISMATCH")
                if other_status is None:
                    other = session.search(
                        keyword or barcode, str(product["enable"]), page_size, max_pages
                    )
                    other_status = {r["id"]: r["uid"] for r in other["records"]}
                if record["id"] not in other_status:
                    raise QueryError("PRODUCT_ENABLE_MISMATCH")
                if other_status[record["id"]] != record["uid"]:
                    raise QueryError("PRODUCT_UID_MISMATCH")
                excluded += 1
                continue
            price = product.get("sellPrice")
            if price is not None and not (
                type(price) is int
                or type(price) is float
                and math.isfinite(price)
                or isinstance(price, str)
                and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", price)
            ):
                raise QueryError("PRODUCT_CONTRACT")
            aliases = product.get("productExtBarcodes")
            if aliases is not None and (
                not isinstance(aliases, list)
                or any(
                    not isinstance(item, dict) or not isinstance(item.get("extBarcode"), str)
                    for item in aliases
                )
            ):
                raise QueryError("PRODUCT_BARCODE_CONTRACT")
            if (
                barcode is not None
                and product.get("barcode") != barcode.strip()
                and not any(item["extBarcode"] == barcode.strip() for item in (aliases or []))
            ):
                continue
            row = {
                key: product.get(key)
                for key in ("id", "uid", "userId", "name", "barcode", "sellPrice", "enable")
            }
            if include_stock:
                from ..units import unit_details

                row["unitDetails"] = unit_details(detail)
                stock = product.get("stock")
                if stock is not None and not (
                    type(stock) in (int, float)
                    and math.isfinite(stock)
                    or isinstance(stock, str)
                    and re.fullmatch(r"-?\d+(?:\.\d+)?", stock)
                ):
                    raise QueryError("STOCK_CONTRACT")
                for key in ("stock", "baseUnitName", "noStock", "ignoreStock", "isEnableVirtualStock"):
                    value = product.get(key)
                    if value is not None and not isinstance(value, (str, bool, int, float)):
                        raise QueryError("STOCK_CONTRACT")
                    row[key] = value
            for key in ("id", "uid", "userId"):
                if row[key] is not None:
                    row[key] = exact_id(row[key])
            row["productExtBarcodes"] = (
                [{"extBarcode": item.get("extBarcode")} for item in aliases]
                if isinstance(aliases, list)
                else None
            )
            products.append(row)
        result = {
            "verified": True,
            "complete": search["complete"],
            "queriedAt": datetime.now(timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "products": products,
        }
        if not ids:
            result["search"] = {
                "keyword": keyword if keyword is not None else barcode,
                "enable": enable,
                "totalRecord": search["totalRecord"],
                "pages": search["pages"],
            }
            if excluded:
                result["search"]["excludedByStatus"] = excluded
        return result
    finally:
        if owned:
            session.close()
