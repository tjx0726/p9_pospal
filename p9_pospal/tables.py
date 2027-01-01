"""Parse named PosPal columns without exporting markup, embedded JSON or hidden records."""

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from .skill.pricing import require
from .skill.web import QueryError

# HTML data attributes cannot collide with this internal capture key.
_TICKET_REMARK = object()


@dataclass
class Cell:
    attrs: dict
    tag: str
    parts: list = field(default_factory=list)

    @property
    def text(self):
        return " ".join(" ".join(self.parts).split())


@dataclass
class Row:
    attrs: dict
    cells: list = field(default_factory=list)
    fields: dict = field(default_factory=dict)

    def one(self, key, optional=False):
        values = self.fields.get(key, [])
        if optional and not values:
            return None
        require(len(values) == 1, "REPORT_FIELD")
        return values[0]


class Table(HTMLParser):
    """Discard nested ticket detail tables. Only accept full, unambiguous columns."""

    def __init__(self, text):
        super().__init__()
        self.rows = []
        self.row = self.cell = None
        self.depth = 0
        self.capture = None
        require(isinstance(text, str), "TABLE_CONTRACT")
        self.feed(text)
        self.close()
        require(not self.depth and self.row is None, "TABLE_TRUNCATED")

    def handle_starttag(self, tag, attrs):
        if tag == "table" and self.row is not None:
            self.depth += 1
        if self.depth:
            return
        attrs = dict(attrs)
        if tag == "tr":
            require(self.row is None, "TABLE_CONTRACT")
            self.row = Row(attrs)
        elif self.row is not None:
            if tag in ("th", "td"):
                self.cell = Cell(attrs, tag)
                self.row.cells.append(self.cell)
            if self.cell and self.capture is None:
                if tag == "span" and "ticketRemark" in attrs.get("class", "").split():
                    self.capture = (tag, _TICKET_REMARK, [])
                elif attrs.get("data"):
                    self.capture = (tag, attrs["data"], [])

    def handle_data(self, data):
        if not self.depth and self.cell and data.strip():
            self.cell.parts.append(data.strip())
            if self.capture:
                self.capture[2].append(data.strip())

    def handle_endtag(self, tag):
        if self.depth:
            if tag == "table":
                self.depth -= 1
            return
        if self.capture and tag == self.capture[0]:
            _, key, parts = self.capture
            self.row.fields.setdefault(key, []).append(" ".join(parts))
            self.capture = None
        if tag in ("td", "th"):
            self.cell = None
            self.capture = None
        if tag == "tr" and self.row:
            self.rows.append(self.row)
            self.row = self.cell = self.capture = None

    def records(self, *, tickets=False):
        headers = [row for row in self.rows if any(c.tag == "th" for c in row.cells)]
        require(len(headers) == 1, "TABLE_HEADERS")
        keys = [c.attrs.get("data") or c.text for c in headers[0].cells]
        out = []
        for row in self.rows:
            if row is headers[0]:
                continue
            classes = row.attrs.get("class", "").split()
            if tickets and "ticketItemRow" in classes:
                if _TICKET_REMARK in row.fields:
                    require(out and "sn_" + out[-1].one("流水号") in classes, "TICKET_REMARK_MISMATCH")
                    note = row.one(_TICKET_REMARK).removeprefix("备注：").strip()
                    out[-1].fields.setdefault("ticketRemark", []).append(note)
                continue
            if len(row.cells) == 1 and row.cells[0].attrs.get("colspan"):
                continue
            require(len(row.cells) == len(keys), "TABLE_COLUMNS")
            row.fields = {}
            for key, cell in zip(keys, row.cells):
                if key:
                    row.fields.setdefault(key, []).append(cell.text)
            out.append(row)
        return out


def number(value):
    """Decimal strings preserve fractional quantities and avoid float monetary arithmetic."""
    text = str(value).strip()
    require(
        re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", text), "REPORT_NUMBER"
    )
    try:
        return format(Decimal(text.replace(",", "")), "f")
    except InvalidOperation:
        raise QueryError("REPORT_NUMBER") from None
