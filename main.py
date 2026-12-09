"""Pump.fun 6H paper sprint: reversal bot with pivot confirmation.

Strategy in one paragraph: never chase momentum. For every coin on the curve we track the
running peak price and the trough under it. A coin becomes "armed" when its price has fallen
at least DROP (60%) off that peak. We buy only when the fall has genuinely turned -- the
pivot confirmation: the trough has stopped falling for at least TROUGH_AGE_MIN slots, the
buy flow since the trough outweighs the sell flow (at least FLOW_MIN_SHARE of the quote
volume since the trough), and the price has lifted BOUNCE off the trough. Positions exit on
a 35% stop loss or at the 250-slot time review, whichever comes first; there is deliberately
no fixed take profit, because in testing a price cap truncated the rare completion rally
that pays for the many small losses. Everything is decided from the batch's own events and
marks, so the bot is deterministic: the same hello and the same batches give the same
orders, byte for byte.

Prices are virtual_quote_reserves / virtual_token_reserves of the coin's curve. Orders fill
two slots after the batch they were decided on (see hello's latency_slots), so every
threshold below is set with that latency, and the curve + tx fees, in mind.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL

PARAMS = {
    "drop": 0.60,            # arm a coin once price is this far under its running peak
    "bounce": 0.01,          # pivot confirmation: price this far above the trough
    "arm_ttl_slots": 6000,   # an armed setup expires after this many slots
    "trough_age_min": 180,   # trough must be at least this old (no new low since)
    "last_trade_buy": 0,     # the coin's latest trade must be a buy (off: hurt in testing)
    "flow_confirm": 1,       # buy quote since the trough must dominate sell quote
    "flow_min_share": 0.58,
    "rq_growth": 0,          # real reserves must not have drained since the dip armed (off)
    "peak_age_max": 0,       # peak must be at most this many slots old (0 = off)
    "min_recent_trades": 0,  # trades within the last RECENT_WINDOW slots (0 = off)
    "min_global_recent": 0,  # market-wide trades in the last RECENT_WINDOW slots (0 = off)
    "min_trades": 30,        # coin needs at least this many trades seen before we buy
    "min_rq_lamports": 3 * LAMPORTS // 2,   # 1.5 SOL real quote reserves floor at decision
    "stake_lamports": 30_000_000,      # 0.03 SOL per entry
    "min_stake_lamports": 12_000_000,  # never open a round trip under this size
    "tp": 0.0,               # fixed take profit (0 = off: a fixed cap truncated the rare
                             # completion rally that pays for this strategy, so it stays off)
    "sl": 0.35,              # stop loss versus entry price
    "trail_trigger": 99.0,   # trailing stop (off: it cut the bounce harvest short in testing)
    "trail_pct": 0.08,
    "max_hold_slots": 250,   # time stop: positions are reviewed this many slots after entry
                             # (the bounce harvest peaks early; longer holds bled it back
                             # in every robustness cut of the dev window)
    "extend_if_profit": 0,   # at a time-stop review, hold on while in profit (off: winners
                             # gave their bounce back when held past the first review)
    "cooldown_slots": 1000,  # per-coin rest after a position closes
    "buy_slippage_bps": 2000,
    "sell_slippage_bps": 10_000,
}


RECENT_WINDOW = 2000  # slots; activity filter counts trades inside this window


class Coin:
    __slots__ = ("peak", "peak_slot", "trough", "trough_slot", "trades", "armed", "dip_slot",
                 "complete", "last_px", "last_buy", "buy_q", "sell_q", "rq_now", "rq_at_arm",
                 "recent")

    def __init__(self, px, slot=-1):
        self.peak = px
        self.peak_slot = slot
        self.trough = px
        self.trough_slot = -1
        self.trades = 0
        self.recent = []
        self.armed = False
        self.dip_slot = -1
        self.complete = False
        self.last_px = px
        self.last_buy = False
        self.buy_q = 0
        self.sell_q = 0
        self.rq_now = 0
        self.rq_at_arm = 0


coins = {}        # mint -> Coin, in first-seen order
held = {}         # mint -> [entry_px, entry_slot, peak_px] for positions we manage
cooldown = {}     # mint -> slot until which re-entry is blocked

from collections import deque  # noqa: E402

recent_global = deque()  # slots of every trade in the universe, for the activity gate


def _price(curve):
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def _pending_mints(state, side):
    out = set()
    for p in state.pending.values():
        if p.order["side"] == side:
            out.add(p.order["mint"])
    return out


def on_batch(state, batch):
    p = PARAMS
    slot = state.slot
    orders = []

    # ---- fold this batch's events into the per-coin trackers -----------------
    for e in batch["events"]:
        mint = e["mint"]
        kind = e["event"]
        if kind == "CreateEvent":
            if mint not in coins:
                coins[mint] = Coin(int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"]), slot)
        elif kind == "TradeEvent":
            recent_global.append(slot)
            while recent_global and recent_global[0] < slot - RECENT_WINDOW:
                recent_global.popleft()
            c = coins.get(mint)
            if c is None:
                c = coins[mint] = Coin(int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"]), slot)
            px = int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"])
            q = int(e["quote_amount"])
            c.last_px = px
            c.trades += 1
            c.last_buy = bool(e["is_buy"])
            c.rq_now = int(e["real_quote_reserves"])
            c.recent.append(slot)
            while c.recent and c.recent[0] < slot - RECENT_WINDOW:
                c.recent.pop(0)
            if px > c.peak:
                c.peak = px
                c.peak_slot = slot
                c.trough = px
                c.trough_slot = slot
                c.armed = False
                c.buy_q = 0
                c.sell_q = 0
            else:
                if px < c.trough:
                    c.trough = px
                    c.trough_slot = slot
                    c.buy_q = q if c.last_buy else 0
                    c.sell_q = 0 if c.last_buy else q
                else:
                    if c.last_buy:
                        c.buy_q += q
                    else:
                        c.sell_q += q
                if not c.armed and px <= c.peak * (1.0 - p["drop"]):
                    c.armed = True
                    c.dip_slot = slot
                    c.rq_at_arm = c.rq_now
        elif kind == "CompleteEvent":
            c = coins.get(mint)
            if c is not None:
                c.complete = True
                c.armed = False

    # ---- register positions that just appeared, forget ones that closed -----
    for mint in list(held):
        if mint not in state.positions:
            cooldown[mint] = slot + p["cooldown_slots"]
            del held[mint]
    for mint in state.positions:
        if mint not in held:
            curve = state.curves.get(mint)
            if curve is not None:
                px = _price(curve)
                held[mint] = [px, slot, px, slot + p["max_hold_slots"]]

    caps = state.hello["caps"]
    max_orders = caps["max_orders_per_batch"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    pending_sells = _pending_mints(state, "sell")
    pending_buys = _pending_mints(state, "buy")

    # ---- exits: stop loss, trailing stop, take profit, time stop ------------
    for mint, h in list(held.items()):
        if mint in pending_sells:
            continue
        pos = state.positions.get(mint)
        curve = state.curves.get(mint)
        if pos is None or curve is None:
            continue
        entry_px, entry_slot, peak_px = h[0], h[1], h[2]
        px = _price(curve)
        if px > peak_px:
            h[2] = peak_px = px
        exit_now = False
        if px <= entry_px * (1.0 - p["sl"]):
            exit_now = True
        elif peak_px >= entry_px * (1.0 + p["trail_trigger"]) and px <= peak_px * (1.0 - p["trail_pct"]):
            exit_now = True
        elif p["tp"] > 0 and px >= entry_px * (1.0 + p["tp"]):
            exit_now = True
        elif slot >= h[3]:
            if p["extend_if_profit"] and px >= entry_px:
                h[3] = slot + p["max_hold_slots"]
            else:
                exit_now = True
        if exit_now:
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": pos.token_amount,
                "max_slippage_bps": p["sell_slippage_bps"],
            })
            free -= tx

    # ---- entries: armed coins whose pivot has genuinely confirmed -----------
    slots_free = caps["max_open_positions"] - state.committed_position_count()
    if p["min_global_recent"] and len(recent_global) < p["min_global_recent"]:
        slots_free = 0
    if slots_free > 0 and len(orders) < max_orders:
        candidates = []
        for mint, c in coins.items():
            if not c.armed or c.complete:
                continue
            if slot - c.dip_slot > p["arm_ttl_slots"]:
                c.armed = False
                c.peak = c.last_px
                c.trough = c.last_px
                continue
            if c.trades < p["min_trades"]:
                continue
            if p["peak_age_max"] and slot - c.peak_slot > p["peak_age_max"]:
                continue
            if p["min_recent_trades"] and len(c.recent) < p["min_recent_trades"]:
                continue
            if mint in state.positions or mint in pending_buys or mint in held:
                continue
            if cooldown.get(mint, -1) > slot:
                continue
            if slot - c.trough_slot < p["trough_age_min"]:
                continue
            if p["last_trade_buy"] and not c.last_buy:
                continue
            if p["flow_confirm"]:
                total_q = c.buy_q + c.sell_q
                if total_q <= 0 or c.buy_q < total_q * p["flow_min_share"]:
                    continue
            if p["rq_growth"] and c.rq_now < c.rq_at_arm:
                continue
            if c.last_px < c.trough * (1.0 + p["bounce"]):
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if curve.real_quote_reserves < p["min_rq_lamports"]:
                continue
            depth = c.peak / c.last_px if c.last_px > 0 else 0.0
            candidates.append((depth, mint))
        candidates.sort(key=lambda t: (-t[0], t[1]))
        for _depth, mint in candidates:
            if slots_free <= 0 or len(orders) >= max_orders:
                break
            cap = state.max_buy_lamports(mint)
            stake = min(p["stake_lamports"], cap)
            if stake < p["min_stake_lamports"]:
                continue
            if free < stake + tx:
                continue
            orders.append({
                "side": "buy",
                "mint": mint,
                "quote_lamports": stake,
                "max_slippage_bps": p["buy_slippage_bps"],
            })
            free -= stake + tx
            slots_free -= 1
            c = coins[mint]
            c.armed = False
            c.peak = c.last_px
            c.trough = c.last_px

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
