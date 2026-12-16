#!/usr/bin/env python3
"""Free Solana Hourly Bars Sprint bot (bars-replay/v1, Python, stdlib only).

Strategy: cross-sectional momentum with a trend gate and hard exits.
- Track every symbol's closes; score = 24h return blended with 6h return.
- Only hold symbols whose fast EMA (6) is above slow EMA (24) and whose
  blended score is positive; keep at most the top 4.
- Equal-weight target slices, capped by weight room and a 25% cash reserve;
  skip buys whose modelled price impact exceeds 60 bps.
- Exit a holding at once on a -6% move from its average cost, or when it
  falls out of the target set. Deterministic: no clock, no randomness.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HIST = {}
TOP_N = 4
RESERVE_BPS = 2500
MAX_IMPACT_BPS = 60
STOP_BPS = 600
SLIPPAGE_BPS = 150


def ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def on_batch(state, batch):
    for bar in batch.get("bars", []):
        HIST.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    scored = []
    for symbol, closes in HIST.items():
        if len(closes) < 25 or state.close(symbol) is None:
            continue
        r24 = closes[-1] / closes[-25] - 1
        r6 = closes[-1] / closes[-7] - 1
        score = 0.6 * r24 + 0.4 * r6
        if score > 0 and ema(closes[-24:], 6) > ema(closes[-24:], 24):
            scored.append((score, symbol))
    scored.sort(reverse=True)
    targets = [s for _, s in scored[:TOP_N]]
    orders = []
    # exits first: stop-loss or dropped from targets
    for symbol, held in list(state.positions.items()):
        value = state.value(symbol, held.qty)
        stopped = held.cost > 0 and value * 10000 < held.cost * (10000 - STOP_BPS)
        if stopped or symbol not in targets:
            orders.append({"side": "sell", "symbol": symbol, "qty": held.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
    if targets:
        budget = state.cash * (10000 - RESERVE_BPS) // 10000
        slice_ = budget // len(targets)
        for symbol in targets:
            if symbol in state.positions:
                continue
            amount = min(slice_, state.weight_room(symbol))
            if amount <= 0:
                continue
            impact = state.impact_bps(symbol, amount)
            if impact is not None and impact > MAX_IMPACT_BPS:
                continue
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": amount,
                           "max_slippage_bps": SLIPPAGE_BPS})
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)

# Revision 2026-12-16: reviewed momentum/EMA gate, reserve and stop rules; logic unchanged.
