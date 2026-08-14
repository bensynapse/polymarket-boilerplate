"""PaperVenue — the Venue interface with no real orders.

Simulates resting quotes against the LIVE book: your simulated order
"fills" when the observed tape/book trades through its price. Useful for
logic testing; NOT a faithful economics simulator.

BIG CAVEAT (learned with real money): paper fill rates UNDERSTATE live
ones, because in reality your visible quote attracts counterparties that
never appear in the observed tape. Treat paper P&L as an upper bound.
"""
import itertools
import time
import urllib.request
import json as _json

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
_UA = {"User-Agent": "curl/8.7.1"}   # Polymarket blocks python's default UA


def _get(url):
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        return _json.loads(r.read())


class PaperVenue:
    """Mirror of Venue for dry runs. No credentials needed."""

    def __init__(self, allowed_tokens=(), starting_cash=500.0, **_):
        self.allowed = set(allowed_tokens)
        self.cash = starting_cash
        self.orders = {}          # id -> dict
        self.fills = []
        self._ids = itertools.count(1)

    # ---------- data (live, unauthenticated) ----------

    def balance(self):
        return self.cash

    def book(self, token_id):
        b = _get(f"{CLOB}/book?token_id={token_id}")
        bids = sorted(((float(x["price"]), float(x["size"]))
                       for x in b.get("bids", [])), reverse=True)
        asks = sorted((float(x["price"]), float(x["size"]))
                      for x in b.get("asks", []))
        mid = (bids[0][0] + asks[0][0]) / 2 if bids and asks else None
        return {"bids": bids, "asks": asks, "mid": mid,
                "tick": 0.01, "neg_risk": False, "min_order_size": 5.0}

    def midpoint(self, token_id):
        m = _get(f"{CLOB}/midpoint?token_id={token_id}")
        return float(m.get("mid"))

    def open_orders(self, verified=True):
        return list(self.orders.values())

    def my_fills(self, since_iso=None):
        return list(self.fills)

    def earnings(self, date=None):
        return 0.0   # reward accrual can't be simulated honestly; don't try

    # ---------- orders ----------

    def post(self, token_id, side, price, size):
        if token_id not in self.allowed:
            raise ValueError("RAIL: token not allow-listed")
        oid = f"paper-{next(self._ids)}"
        self.orders[oid] = {"id": oid, "token_id": token_id, "side": side,
                            "price": round(price, 4), "size": float(size)}
        return oid

    def cancel(self, order_id):
        self.orders.pop(order_id, None)

    def cancel_all(self, tries=1):
        self.orders.clear()
        return True

    def heartbeat(self, prev_id=""):
        return "paper"

    # ---------- simulation tick ----------

    def step(self):
        """Call periodically: fills any order the live book has crossed."""
        for oid, o in list(self.orders.items()):
            b = self.book(o["token_id"])
            if o["side"] == "BUY" and b["asks"] and \
                    b["asks"][0][0] <= o["price"]:
                self._fill(oid, o, b["asks"][0][0])
            elif o["side"] == "SELL" and b["bids"] and \
                    b["bids"][0][0] >= o["price"]:
                self._fill(oid, o, b["bids"][0][0])

    def _fill(self, oid, o, px):
        self.orders.pop(oid, None)
        cost = px * o["size"]
        self.cash += -cost if o["side"] == "BUY" else cost
        self.fills.append({**o, "price": px,
                           "at": time.strftime("%FT%TZ", time.gmtime())})
        print(f"[paper] FILL {o['side']} {o['size']} @ {px}")
