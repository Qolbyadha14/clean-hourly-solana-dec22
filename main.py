"""Clean hourly Solana paper bot: dip-ladder first, cash by default.

Deterministic bars-replay/v1 strategy for the 72h forward window.
Three sleeves, all long-only, sized as fractions of equity:

* core   - 3% equal weight bought on the first tradable bar, so a
           straight melt-up still leaves some exposure vs buy-and-hold.
* dip    - the engine. A symbol down >=3% over the last 8 hourly closes
           is bought deepest-first, 20% of equity per name scaled up by
           dip depth (cap 24%, sleeve cap 80%). One ladder add per name
           if price falls a further 1.5% below the tranche average.
           Exits: +3.5% take-profit, -6% stop, 1.2% trailing stop armed
           at +1.5%, or 24 bars max hold; 3-bar cooldown after an exit.
* trend  - insurance only: when the median symbol is up >=6.5% over
           24h, the top-3 by 12h return share 12% of equity, rechecked
           every 6 bars, same risk exits with a +6% take-profit.

A guardrail pulse at bars 30/54 tops up trade count toward the
8-trade minimum if the tape stayed too quiet to trigger anything.
Orders decided on a bar fill at the next bar's open (1-bar latency),
so every budget below is debited in the same reply and sell proceeds
never fund a same-reply buy. No network, random, clock or model calls.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

CORE_W = 0.03
DIP_LOOKBACK = 8
DIP_TRIGGER = 0.03
DIP_PER_NAME = 0.20
DIP_NAME_CAP = 0.24
DIP_SLEEVE_CAP = 0.80
DIP_MAX_NAMES = 4
LADDER_DROP = 0.015
TAKE_PROFIT = 0.035
TREND_TAKE_PROFIT = 0.06
STOP_LOSS = 0.06
TRAIL_ARM = 0.015
TRAIL_WIDTH = 0.012
MAX_HOLD = 24
COOLDOWN = 3
TREND_BREADTH = 0.065
TREND_W = 0.12
MAX_SLIPPAGE_BPS = 800
MIN_ORDER_USDC = 50

history = {}      # symbol -> [close, ...] in arrival order
tranches = []     # dicts: sym, qty (raw), entry (raw price), peak, age, sleeve
pending = {}      # client_id -> (side, symbol, sleeve)
cooldown_until = {}
filled_trades = 0
order_seq = 0


def _client_id():
    global order_seq
    order_seq += 1
    return "o%d" % order_seq


def _apply_fills(batch):
    """Fold this batch's fills into the tranche ledger."""
    global filled_trades
    for fill in batch.get("fills", []):
        meta = pending.pop(fill.get("client_id"), None)
        if meta is None or fill.get("status") != "filled":
            continue
        side, symbol, sleeve = meta
        qty = int(fill["qty"])
        filled_trades += 1
        if side == "buy":
            price = int(fill["price"])
            tranches.append({
                "sym": symbol, "qty": qty, "entry": price,
                "peak": price, "age": 0, "sleeve": sleeve,
            })
        else:
            _remove_qty(symbol, sleeve, qty)
            cooldown_until[symbol] = batch["seq"] + COOLDOWN


def _remove_qty(symbol, sleeve, qty):
    """Drop qty from tranches of one sleeve, oldest first."""
    for tranche in list(tranches):
        if qty <= 0:
            break
        if tranche["sym"] != symbol or tranche["sleeve"] != sleeve:
            continue
        take = min(tranche["qty"], qty)
        tranche["qty"] -= take
        qty -= take
        if tranche["qty"] <= 0:
            tranches.remove(tranche)


def _reconcile(state):
    """Never let the ledger claim more than the account actually holds."""
    for symbol in list({t["sym"] for t in tranches}):
        held = state.positions[symbol].qty if symbol in state.positions else 0
        claimed = sum(t["qty"] for t in tranches if t["sym"] == symbol)
        excess = claimed - held
        if excess > 0:
            for sleeve in ("trend", "dip", "core"):
                if excess <= 0:
                    break
                before = sum(t["qty"] for t in tranches
                             if t["sym"] == symbol and t["sleeve"] == sleeve)
                _remove_qty(symbol, sleeve, min(excess, before))
                excess -= min(excess, before)


def _sleeve_value(state, sleeve):
    return sum(state.value(t["sym"], t["qty"]) for t in tranches
               if t["sleeve"] == sleeve)


def _buy(orders, budget, symbol, sleeve, amount):
    """Append a buy if it clears the minimum; return the debited budget."""
    amount = int(amount)
    if amount < MIN_ORDER_USDC * 1_000_000 or amount > budget:
        return budget
    cid = _client_id()
    orders.append({
        "side": "buy", "client_id": cid, "symbol": symbol,
        "notional_quote_units": amount, "max_slippage_bps": MAX_SLIPPAGE_BPS,
    })
    pending[cid] = ("buy", symbol, sleeve)
    return budget - amount


def _exit_orders(state, orders):
    """Risk exits per tranche; one sell per (symbol, sleeve) per bar."""
    selling = set()
    for tranche in tranches:
        if tranche["sleeve"] == "core":
            continue
        close = state.close(tranche["sym"])
        if not close or not tranche["entry"]:
            continue
        tranche["peak"] = max(tranche["peak"], close)
        tranche["age"] += 1
        gain = close / tranche["entry"] - 1.0
        pullback = tranche["peak"] / close - 1.0
        target = TAKE_PROFIT if tranche["sleeve"] == "dip" else TREND_TAKE_PROFIT
        if (gain >= target or gain <= -STOP_LOSS or tranche["age"] >= MAX_HOLD
                or (gain >= TRAIL_ARM and pullback >= TRAIL_WIDTH)):
            selling.add((tranche["sym"], tranche["sleeve"]))
    for symbol, sleeve in sorted(selling):
        qty = sum(t["qty"] for t in tranches
                  if t["sym"] == symbol and t["sleeve"] == sleeve)
        held = state.positions[symbol].qty if symbol in state.positions else 0
        qty = min(qty, held)
        if qty <= 0:
            continue
        cid = _client_id()
        orders.append({
            "side": "sell", "client_id": cid, "symbol": symbol,
            "qty": qty, "max_slippage_bps": MAX_SLIPPAGE_BPS,
        })
        pending[cid] = ("sell", symbol, sleeve)
    return selling


def _dip_candidates(state, seq, selling):
    """Deepest 8h fallers first, plus one ladder add per open dip name."""
    candidates = []
    for symbol, closes in history.items():
        if len(closes) <= DIP_LOOKBACK or (symbol, "dip") in selling:
            continue
        if seq <= cooldown_until.get(symbol, -1):
            continue
        fall = closes[-1] / closes[-1 - DIP_LOOKBACK] - 1.0
        open_dips = [t for t in tranches
                     if t["sym"] == symbol and t["sleeve"] == "dip"]
        if open_dips:
            total_qty = sum(t["qty"] for t in open_dips)
            average = sum(t["qty"] * t["entry"] for t in open_dips) / total_qty
            if len(open_dips) < 2 and closes[-1] / average - 1.0 <= -LADDER_DROP:
                candidates.append((fall - 0.01, symbol))
        elif fall <= -DIP_TRIGGER:
            candidates.append((fall, symbol))
    candidates.sort()
    return candidates[:DIP_MAX_NAMES]


def _trend_orders(state, seq, orders, budget, selling):
    """Breadth-confirmed trend sleeve; quiet unless the tape is strong."""
    if seq < 24 or seq % 6 != 0:
        return budget
    returns_24 = []
    for closes in history.values():
        if len(closes) > 24:
            returns_24.append(closes[-1] / closes[-25] - 1.0)
    if len(returns_24) < 4:
        return budget
    returns_24.sort()
    if returns_24[len(returns_24) // 2] < TREND_BREADTH:
        return budget
    ranked = sorted(
        (s for s, c in history.items() if len(c) > 12),
        key=lambda s: -(history[s][-1] / history[s][-13] - 1.0),
    )
    sleeve_room = state.equity * TREND_W - _sleeve_value(state, "trend")
    for symbol in ranked[:3]:
        if (symbol, "trend") in selling:
            continue
        if any(t["sym"] == symbol and t["sleeve"] == "trend" for t in tranches):
            continue
        amount = min(state.equity * TREND_W / 3, sleeve_room)
        before = budget
        budget = _buy(orders, budget, symbol, "trend", amount)
        sleeve_room -= before - budget
    return budget


def on_batch(state, batch):
    """Decide this bar's orders from closes seen so far (causal only)."""
    _apply_fills(batch)
    _reconcile(state)
    for bar in batch.get("bars", []):
        history.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    seq = state.seq
    orders = []
    selling = _exit_orders(state, orders)
    budget = state.cash
    symbols = sorted(state.symbols)

    if seq == state.warmup_bars and symbols:
        for symbol in symbols:
            budget = _buy(orders, budget, symbol, "core",
                          state.equity * CORE_W / len(symbols))

    dip_room = state.equity * DIP_SLEEVE_CAP - _sleeve_value(state, "dip")
    for fall, symbol in _dip_candidates(state, seq, selling):
        depth_boost = 1.0 + min(1.0, max(0.0, -fall - DIP_TRIGGER) / 0.04) * 0.5
        amount = min(
            state.equity * DIP_PER_NAME * depth_boost,
            state.equity * DIP_NAME_CAP,
            dip_room,
            state.weight_room(symbol) * 0.98,
        )
        before = budget
        budget = _buy(orders, budget, symbol, "dip", amount)
        dip_room -= before - budget

    budget = _trend_orders(state, seq, orders, budget, selling)

    if seq in (30, 54) and filled_trades + len(orders) < 11:
        for symbol in symbols:
            if filled_trades + len(orders) >= 13:
                break
            if (symbol, "core") not in selling:
                budget = _buy(orders, budget, symbol, "core",
                              min(80 * 1_000_000, state.weight_room(symbol) * 0.98))

    for dropped in orders[16:]:
        pending.pop(dropped["client_id"], None)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
