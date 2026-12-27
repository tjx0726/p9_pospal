# Adapted from P9 p9_skills@538ad7e, p9-pospal-web.
"""Shared form validation and scoped reads."""

import json
import re
from datetime import datetime
from decimal import Decimal
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from ..prices import _unique_keys
from ..skill.pricing import require
from ..skill.web import exact_id


def positive(value):
    value = exact_id(value)
    require(int(value) > 0, "IDENTITY_INPUT")
    return value


def now():
    return datetime.now(ZoneInfo("Europe/London"))


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def decode(raw, *, parse_float=float):
    return json.loads(raw, object_pairs_hook=_unique_keys, parse_float=parse_float)


def shape(value, required, optional=""):
    keys = set(required.split())
    require(
        isinstance(value, dict) and keys <= value.keys() <= keys | set(optional.split()), "JOB_FIELDS"
    )


def string(value, limit=120, empty=False):
    require(
        isinstance(value, str)
        and len(value) <= limit
        and (empty or value.strip())
        and value == value.strip()
        and not re.search(r"[\x00-\x08\x0b-\x1f]", value),
        "TEXT_INPUT",
    )
    return value


def decimal(value):
    require(re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,8})?", str(value)), "NUMBER_INPUT")
    return Decimal(str(value))


def identity(value):
    require(isinstance(value, str), "STRING_ID_REQUIRED")
    return positive(value)


def single(rows, code):
    require(len(rows) == 1, code)
    return rows[0]


def variable(text, name):
    matches = list(re.finditer(r"\b" + re.escape(name) + r"\s*=\s*(?=[\[{])", text))
    start = single(matches, "FORM_VARIABLE").end()
    return json.JSONDecoder(object_pairs_hook=_unique_keys).raw_decode(text[start:])[0]


class Form(HTMLParser):
    """Parse native input values and row metadata without evaluating any JS."""

    def __init__(self, text):
        super().__init__()
        self.tags, self.rows, self.headings = [], [], []
        self.cell = None
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag in ("input", "tr") or "id" in attr:
            require(len(attrs) == len(attr), "DUPLICATE_ATTRIBUTE")
        self.tags.append(attr)
        if tag == "tr":
            self.rows.append((attr, []))
        if tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            value = " ".join("".join(self.cell).split())
            if tag == "th":
                self.headings.append(value)
            elif self.rows:
                self.rows[-1][1].append(value)
            self.cell = None

    def field(self, name):
        return single([a for a in self.tags if a.get("id") == name], "FORM_FIELD")


def product_reads(parent, tasks, lookup):
    return [lookup(parent, store, arg) for store, arg in tasks]


def independent(ctx, *reads):
    return [read(ctx) for read in reads]
