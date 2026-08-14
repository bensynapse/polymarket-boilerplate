# Security notes — read before trading real funds

## Your key is your money
`POLYMARKET_PRIVATE_KEY` controls the wallet. Keep `.env` out of git
(the `.gitignore` here already excludes it), out of screenshots, out of
pastes. If it ever leaks: move funds first, then rotate.

## Dead-man switches are not optional
A market-making bot that dies while quotes rest leaves free options on
the book for whoever notices first. This repo arms three layers
(`src/deadman.py`):
1. Polymarket's server-side heartbeat contract — the exchange cancels
   ALL your orders ~15s after your beats stop. Survives power loss.
2. A cron watchdog on a local heartbeat file (cancel-all via API).
3. `try/finally` cancel-all in-process.
Run the drill before leaving a bot unattended: `kill -9` it and watch
your orders vanish from the book.

## Rails belong in the venue adapter, not the strategy
`client.py` enforces: post-only, never-cross, per-order and total
notional caps, and an allow-list of markets. Keep them there — a bug in
strategy code then cannot exceed them.

## Paper first, and distrust your paper results
Paper fills based on historical/observed tapes UNDERSTATE live fill
rates: real counterparties appear only once your order is visible.
Treat paper P&L as an upper bound, and start live with the minimum size
the reward program scores.

## Jurisdiction
Polymarket restricts several jurisdictions and reward programs may have
their own eligibility terms. Verifying your own compliance is on you.
