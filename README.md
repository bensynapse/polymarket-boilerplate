# polymarket-boilerplate

A minimal, battle-tested starting point for building trading bots on
[Polymarket](https://polymarket.com)'s CLOB v2 — paper trading and real
trading, with the safety plumbing you will otherwise learn the hard way.

**You bring your own keys.** Nothing in this repo contains or generates
credentials; everything is read from a local `.env` you create (see
[Setup](#setup)). Never commit your `.env`.

## What's here

```
src/
  client.py     venue adapter: auth, orders (post-only), books, balance,
                rewards/earnings, server heartbeat dead-man switch
  paper.py      PaperClient — same interface, no real orders; simulates
                resting quotes against the live book
  deadman.py    the three-layer kill-switch pattern (server heartbeat,
                watchdog, in-process cleanup)
  strategy_example.py
                a two-sided reward-band quoter for ONE market, dry-run by
                default — the "hello world" of Polymarket market making
.env.example    template for your secrets
SECURITY.md     read this before running with real funds
```

## Why the safety plumbing matters (lessons priced in)

This boilerplate encodes lessons from running real money on CLOB v2:

- **Post-only + never-cross rails**: your bot should be physically unable
  to take liquidity by accident.
- **Three dead-man layers**: if your process dies, hangs, or the box
  loses power, resting orders must not outlive you. Polymarket's v2
  server heartbeat (`POST /v1/heartbeats`) cancels everything ~15s after
  your beats stop — use it (`deadman.py`).
- **The open-orders view lies**: it lags posts and cancels by seconds and
  can retain "phantom" rows for orders the exchange itself reports
  already-cancelled. Verify liveness via `are_orders_scoring`, not the
  order list.
- **Trade attribution**: on maker fills the trade's `size` is the
  *taker's* total across all makers — read your own `maker_orders` slice.
- **Reward rates are risk-priced**: markets tend to pay the most exactly
  when they are event-adjacent (data releases, elections, launches).
  A high `rewardsDailyRate` is danger pay, not free money.
- **Your quote creates the market**: historical tapes understate the fill
  rate you'll experience, because counterparties appear only once someone
  is standing there. Paper-trade accordingly (see `paper.py` caveats).

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# edit .env with YOUR credentials — see below
```

Your `.env` needs:

| Variable | What it is |
|---|---|
| `POLYMARKET_PRIVATE_KEY` | the EVM private key that OWNS your Polymarket wallet (exportable from polymarket.com Settings, or your external wallet). Controls funds — guard it. |
| `POLYMARKET_RELAYER_API_KEY` / `POLYMARKET_RELAYER_ADDRESS` | a Relayer API key from polymarket.com → Settings → API Keys, used for gasless wallet workflows |
| `POLYMARKET_TRADING_WALLET` | (optional) your wallet address; if omitted the SDK derives your deposit/proxy wallet from the key |

## Quick start (paper)

```bash
.venv/bin/python -m src.strategy_example --paper --market <condition_id>
```

## Quick start (real — read SECURITY.md first)

```bash
.venv/bin/python -m src.strategy_example --live --market <condition_id> --size 20
```

Starts a two-sided quote at the CLOB midpoint ± the reward band offset,
maintains it with the server heartbeat armed, and cancels everything on
exit or death.

## Not included, by design

Strategy alpha. This is plumbing. What you quote, where, and when you
stand aside is the whole game — and the repo's most important lesson is
that admission decisions (which markets to touch) deserve human-grade
judgment, not just filters.

## License

MIT. No warranty. Prediction-market trading involves real financial risk
and may be restricted in your jurisdiction — verify your own eligibility.
