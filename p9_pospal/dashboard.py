"""Retail home page read adapters. Preserve the native dashboard's metric definitions."""

from html.parser import HTMLParser

from . import routes
from .reports import number, request, single
from .skill.pricing import require
from .tables import Table


class Block:
    def __init__(self, tag, attrs):
        self.tag = tag
        self.classes = (attrs.get("class") or "").split()
        self.parts = []
        self.children = []

    def find(self, name):
        for block in self.children:
            if name in block.classes:
                yield block
            yield from block.find(name)

    def one(self, name):
        return single(list(self.find(name)))

    @property
    def text(self):
        return " ".join(self.parts)


class Blocks(HTMLParser):
    """Use the display classes of the reviewed widgets, never arbitrary page text."""

    def __init__(self, text):
        super().__init__()
        self.root = Block("", {})
        self.stack = [self.root]
        require(isinstance(text, str) and text.strip(), "DASHBOARD_CONTRACT")
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in ("img", "input", "br", "hr", "wbr", "link", "meta"):
            return
        block = Block(tag, dict(attrs))
        self.stack[-1].children.append(block)
        self.stack.append(block)

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].parts.append(data.strip())

    def handle_endtag(self, tag):
        if tag == self.stack[-1].tag:
            self.stack.pop()


ALERTS = (
    "门店过期通知",
    "商品预警",
    "货流未结算金额",
    "本周新增数据",
    "门店商品售罄",
    "网店商品售罄",
    "赊账会员",
    "临近消费周期",
)


def alerts(root):
    result = {}
    for block in root.find("message__order-item"):
        title = single(
            [x for x in block.children if "title" in x.classes or "title_two_line" in x.classes]
        )
        label = title.text
        if label in ALERTS:
            require(label not in result, "DASHBOARD_CONTRACT")
            values = [number(x.text) for x in block.find("msgQuantity")]
            if label == "本周新增数据":
                require(len(values) == 2, "DASHBOARD_ALERTS")
                result[label] = {"products": values[0], "promotions": values[1]}
            else:
                result[label] = single(values)
    require(set(result) == set(ALERTS), "DASHBOARD_ALERTS")
    return {"metrics": result}


def top(root):
    result = {}
    for name, key in (("itemNum", "quantity"), ("itemAmount", "amount")):
        ranking = []
        for block in root.one(name).find("percentBar__top"):
            product = block.one("percentBar__top-left").text
            cells = list(block.find("percentBar__tipItem"))
            require(cells and product, "DASHBOARD_RANKING")
            value = number(cells[0].one("blue").text)
            ranking.append({"rank": len(ranking) + 1, "name": product, key: value})
        result[key] = ranking
    require(len(result["quantity"]) == len(result["amount"]), "DASHBOARD_RANKING")
    return {"rankings": result}


def special(data):
    events = {}
    for row in Table(data.get("view")).records():
        label = row.cells[0].text
        require(label not in events, "DASHBOARD_CONTRACT")
        events[label] = {
            "tickets": number(row.one("单数")),
            "quantity": number(row.one("商品数量")),
            "amount": number(row.one("金额")),
        }
    require(set(events) == {"反结账", "退货", "免单", "赠送"}, "DASHBOARD_SPECIAL")
    return {"metrics": events}


def overview(root, online):
    totals = {}
    for block in root.find("bussinessItem-left"):
        label = block.one("subtitle").text
        if label in ("营业实收(元)", "订单总数(笔)"):
            require(label not in totals, "DASHBOARD_CONTRACT")
            totals[label] = number(block.one("blue").text)
    require(len(totals) == 2, "DASHBOARD_TOTALS")
    return {
        "metrics": {
            "actualReceipts": totals["营业实收(元)"],
            "orders": totals["订单总数(笔)"],
            "onlineReceipts": number(online.get("eshopTicketAmount")),
            "onlineOrders": number(online.get("eshopTicketNum")),
        }
    }


def dashboard(client, kind, form):
    data = request(client, routes.DASHBOARD[kind], form)
    if kind == "targets":
        keys = (
            "yesterdayTotalAmount",
            "thisMonthTotalAmount",
            "thisMonthTargetAmount",
            "thisMonthTargetComplete",
        )
        return {"metrics": {key: number(data.get(key)) for key in keys}}
    if kind == "special":
        return special(data)
    root = Blocks(data.get("view")).root
    if kind == "alerts":
        return alerts(root)
    if kind == "top":
        return top(root)
    return overview(root, request(client, routes.DASHBOARD["online"], form))
