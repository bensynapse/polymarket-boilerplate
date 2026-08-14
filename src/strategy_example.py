"""Example: a two-sided reward-band quoter for ONE market.

The "hello world" of Polymarket market making: rest a bid and the
complementary ask (a BUY of the NO token at 1 - ask price) around the
CLOB's midpoint, inside the market's reward band, and keep them there.
Rewards accrue per minute your orders rest in-band; they pay daily at
midnight UTC.

Paper:  python -m src.strategy_example --paper --market <condition_id>
Live:   python -m src.strategy_example --live  --market <condition_id> --size 20

Live mode arms the server dead-man and cancels everything on exit.
Read SECURITY.md first. Start with the minimum size the market scores
(`rewardsMinSize`) — in an empty band a minimum quote earns the same
share as a huge one.
"""
import argparse
import json
import signal
import sys
import time
import urllib.request

GAMMA = "https://gamma-api.polymarket.com"
_UA = {"User-Agent": "curl/8.7.1"}

OFFSET = 0.025          # quote at mid +/- this; must be inside the band
REPRICE_EPS = 0.005     # leave resting orders alone for smaller moves


def market_info(cond):
    req = urllib.request.Request(
        f"{GAMMA}/markets?condition_ids={cond}&limit=2", headers=_UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        rows = json.loads(r.read())
    m = next((x for x in rows if x.get("conditionId") == cond), None)
    if not m:
        sys.exit("market not found on Gamma")
    toks = json.loads(m.get("clobTokenIds") or "[]")
    rewards = m.get("clobRewards") or []
    return {
        "question": m.get("question"),
        "tok_yes": toks[0], "tok_no": toks[1],
        "min_size": float(m.get("rewardsMinSize") or 20),
        "max_spread": float(m.get("rewardsMaxSpread") or 3.5),
        "rate": sum(float(r.get("rewardsDailyRate") or 0) for r in rewards),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", required=True, help="condition id (0x...)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--paper", action="store_true")
    mode.add_argument("--live", action="store_true")
    ap.add_argument("--size", type=float, default=None,
                    help="shares per side (default: rewardsMinSize)")
    a = ap.parse_args()

    info = market_info(a.market)
    size = a.size or info["min_size"]
    if OFFSET * 100 >= info["max_spread"]:
        sys.exit(f"OFFSET {OFFSET} is outside this market's reward band "
                 f"({info['max_spread']}c) — it would score nothing")
    print(f"market: {info['question']}\n"
          f"reward: ${info['rate']:.0f}/day, band {info['max_spread']}c, "
          f"min size {info['min_size']:.0f}; quoting {size:.0f}/side")

    toks = (info["tok_yes"], info["tok_no"])
    if a.paper:
        from .paper import PaperVenue
        venue = PaperVenue(allowed_tokens=toks)
        deadman = None
    else:
        from .client import Venue
        from .deadman import Deadman
        venue = Venue(allowed_tokens=toks)
        print(f"balance: ${venue.balance():.2f}")
        deadman = Deadman(venue)
        deadman.start()

    orders = {"yes": None, "no": None}   # side -> (id, px)
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))

    try:
        while not stop["flag"]:
            mid = venue.midpoint(info["tok_yes"])
            want = {"yes": round(mid - OFFSET, 2),
                    "no": round(1 - (mid + OFFSET), 2)}
            live_ids = {o["id"] for o in venue.open_orders()}
            for side in ("yes", "no"):
                cur = orders[side]
                if cur and cur[0] in live_ids and \
                        abs(cur[1] - want[side]) < REPRICE_EPS:
                    continue                       # keep queue position
                if cur and cur[0] in live_ids:
                    venue.cancel(cur[0])
                try:
                    tok = toks[0] if side == "yes" else toks[1]
                    oid = venue.post(tok, "BUY", want[side], size)
                    orders[side] = (oid, want[side])
                    print(f"quote {side} {size:.0f} @ {want[side]}")
                except ValueError as e:
                    print(f"rail refused {side}: {e}")
            if a.paper:
                venue.step()
            if deadman:
                deadman.beat()
            time.sleep(15)
    finally:
        if deadman:
            deadman.stop()
        print("cancelling all orders...",
              "done" if venue.cancel_all() else "VERIFY MANUALLY")


if __name__ == "__main__":
    main()
