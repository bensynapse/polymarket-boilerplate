"""Polymarket CLOB v2 venue adapter.

The only module that touches the exchange. Hard safety rails live HERE so
strategy bugs cannot exceed them:
  - BUY/SELL are post-only with a local never-cross pre-check
  - orders only on allow-listed token ids
  - per-order and total notional caps
  - liveness verified via are_orders_scoring (the open-orders view lags
    and can retain phantom rows for already-cancelled orders)

Uses the unified `polymarket` SDK for orders/data and py-clob-client-v2
solely for the server heartbeat endpoint (the SDK doesn't expose it).
All credentials come from the environment / a local .env — see
.env.example. Nothing here embeds keys or addresses.
"""
import os
import re
import time

from polymarket import RelayerApiKey, SecureClient

CLOB = os.environ.get("POLYMARKET_CLOB_HOST", "https://clob.polymarket.com")

DEFAULTS = {
    "max_order_notional": 60.0,   # $ per order
    "max_total_notional": 120.0,  # $ across all resting orders
    "max_open_buys": 8,
    "price_sanity": 0.06,         # buy may not exceed ref mid + this
}


def _load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


class Venue:
    """Authenticated adapter bound to YOUR wallet, with rails.

    allowed_tokens: iterable of token ids the adapter may trade. Empty =
    refuse everything (fail closed).
    """

    def __init__(self, allowed_tokens=(), limits=None, env_path=".env"):
        _load_env(env_path)
        self.limits = {**DEFAULTS, **(limits or {})}
        self.allowed = set(allowed_tokens)
        wallet = os.environ.get("POLYMARKET_TRADING_WALLET") or None
        self.c = SecureClient.create(
            private_key=os.environ["POLYMARKET_PRIVATE_KEY"],
            wallet=wallet,
            api_key=RelayerApiKey(
                key=os.environ["POLYMARKET_RELAYER_API_KEY"],
                address=os.environ["POLYMARKET_RELAYER_ADDRESS"]),
        )
        self._hb = None

    # ---------- data ----------

    def balance(self):
        """USDC collateral, in dollars (never query raw RPC for this)."""
        return self.c.get_balance_allowance(asset_type="COLLATERAL").balance / 1e6

    def book(self, token_id):
        ob = self.c.get_order_book(token_id=token_id)
        bids = sorted(((float(l.price), float(l.size)) for l in ob.bids),
                      reverse=True)
        asks = sorted((float(l.price), float(l.size)) for l in ob.asks)
        mid = (bids[0][0] + asks[0][0]) / 2 if bids and asks else None
        return {"bids": bids, "asks": asks, "mid": mid,
                "tick": float(ob.tick_size), "neg_risk": ob.neg_risk,
                "min_order_size": float(ob.min_order_size)}

    def midpoint(self, token_id):
        """The CLOB's own midpoint — the reference reward scoring uses.
        Anchor on this, not client-side book math, in thin markets."""
        return float(self.c.get_midpoint(token_id=token_id))

    def open_orders(self, verified=True):
        rows = [{"id": o.id, "price": float(o.price),
                 "size": float(o.original_size) - float(o.size_matched),
                 "token_id": o.token_id, "side": str(o.side)}
                for o in self.c.list_open_orders().iter_items()]
        if verified and rows:
            try:
                sc = self.c.get_orders_scoring(
                    order_ids=[r["id"] for r in rows])
                rows = [r for r in rows if sc.get(r["id"])]
            except Exception:
                pass  # fall back to the raw view
        return rows

    def my_fills(self, since_iso=None):
        """Your fills with YOUR size attributed (a maker trade's `size` is
        the taker's total across all makers)."""
        me = self.c.wallet.lower()
        out = []
        for t in self.c.list_account_trades().first_page().items:
            if t.trader_side == "MAKER":
                ours = sum(float(m.matched_amount) for m in t.maker_orders
                           if m.maker_address.lower() == me)
                side = next((str(m.side) for m in t.maker_orders
                             if m.maker_address.lower() == me), None)
            else:
                ours, side = float(t.size), str(t.side)
            if ours <= 0:
                continue
            out.append({"id": t.id, "side": side, "size": ours,
                        "price": float(t.price), "token_id": t.token_id,
                        "at": t.matched_at.isoformat()})
        return out

    def earnings(self, date=None):
        """Liquidity-reward earnings for a UTC day (YYYY-MM-DD)."""
        date = date or time.strftime("%Y-%m-%d", time.gmtime())
        total = self.c.get_total_earnings_for_user_for_day(date=date)
        return sum(float(t.earnings) for t in total)

    # ---------- orders (rails enforced) ----------

    def _rails(self, token_id, price, size, side):
        if token_id not in self.allowed:
            raise ValueError("RAIL: token not allow-listed")
        notional = price * size
        if notional > self.limits["max_order_notional"]:
            raise ValueError("RAIL: order notional cap")
        oo = self.open_orders()
        buys = [o for o in oo if o["side"] == "BUY"]
        if side == "BUY" and len(buys) >= self.limits["max_open_buys"]:
            raise ValueError("RAIL: open-buys cap")
        committed = sum(o["price"] * o["size"] for o in buys)
        if side == "BUY" and committed + notional > self.limits["max_total_notional"]:
            raise ValueError("RAIL: total notional cap")
        b = self.book(token_id)
        tick = b["tick"]
        if side == "BUY":
            if b["asks"] and price > b["asks"][0][0] - tick + 1e-9:
                raise ValueError("RAIL: buy would cross")
            if b["mid"] and price > b["mid"] + self.limits["price_sanity"]:
                raise ValueError("RAIL: buy above mid + sanity")
        else:
            if b["bids"] and price < b["bids"][0][0] + tick - 1e-9:
                raise ValueError("RAIL: sell would cross")
        return b

    def post(self, token_id, side, price, size):
        """Post-only limit order. Returns order id or raises."""
        b = self._rails(token_id, price, size, side)
        res = self.c.place_limit_order(
            token_id=token_id, price=round(price, 4), size=float(size),
            side=side, post_only=True)
        if not getattr(res, "ok", False):
            raise RuntimeError(f"rejected: {getattr(res, 'code', '?')}")
        return res.order_id

    def cancel(self, order_id):
        return self.c.cancel_order(order_id=order_id)

    def cancel_all(self, tries=3):
        """Cancel everything, VERIFIED (the view lags ~2s)."""
        for _ in range(tries):
            self.c.cancel_all()
            time.sleep(2.5)
            if not self.open_orders(verified=False):
                return True
        return False

    # ---------- server heartbeat (dead-man layer 1) ----------

    def heartbeat(self, prev_id=""):
        """One beat of the v2 heartbeat contract. First call ("") opts in;
        thereafter beats every <=5s or the SERVER cancels all your orders
        (~10s timeout + 5s sweep). Returns the next id to send."""
        if self._hb is None:
            from py_clob_client_v2.client import ClobClient
            self._hb = ClobClient(
                host=CLOB, chain_id=137,
                key=os.environ["POLYMARKET_PRIVATE_KEY"],
                signature_type=1,
                funder=os.environ.get("POLYMARKET_TRADING_WALLET") or None)
            self._hb.set_api_creds(self._hb.create_or_derive_api_key())
        try:
            res = self._hb.post_heartbeat(prev_id)
            return (res or {}).get("heartbeat_id", "")
        except Exception as e:
            m = re.search(r'heartbeat_id["\':\s]+([0-9a-fA-F-]{8,})', str(e))
            if m:
                res = self._hb.post_heartbeat(m.group(1))
                return (res or {}).get("heartbeat_id", "")
            raise
