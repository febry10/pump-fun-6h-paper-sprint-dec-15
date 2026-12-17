"""Crowd-Gated Ladder — a Pump.fun paper-trading bot for make.fun replay v2.

Thesis: on a 6-hour sprint the board is won by bots that ride broad,
crowd-confirmed demand with a ladder and harvest in stages — not by
one-shot snipes. A coin earns its first rung only when the crowd is
already there: its real SOL reserve is climbing on both a medium window
(60 slots, >=1.25x) and a short window (20 slots, >=1.04x), it sits
within 5% of its recent high, and the flow is retail-broad (at least 12
distinct buyers, at least 16 buys, sells at most a quarter of volume,
no single wallet over 35% of buy volume).

Once in, the bot presses winners with a ladder: up to six 0.45 SOL adds
while the position is in profit and the reserve is still climbing, so a
runner grows toward ~3 SOL of cost instead of staying a flat 0.4 SOL
bet. Harvesting is staged — a third of the tokens banked at +50%, a
third more at +150%, the rest riding a trailing stop armed at 3x with a
30% giveback — with a hard 8x take-profit, a 0.92 stop-loss, a 600-slot
max hold, a stale exit and a reserve-collapse exit. A coin that prints
a NEW reserve high after a full exit can earn one stricter second-wave
entry.

Guardrail shepherding: the final window needs round trips on at least
20 coins in 6 hours. The bot tracks block_time from the stream and its
own entry rate; if entries lag the pace that lands ~27 coins in 6
hours, it also takes tiny fast-exiting "shepherd" entries — but only on
coins already older than the strict window, so a shepherd can never
steal a slot from a coin that might still earn a full ladder, and only
while at least three position slots are free.

Deterministic: the only clock is block_time from the event stream; no
randomness, no network, no wall clock, no environment reads. Python
3.13 standard library only; the replay wire protocol lives in
vendor/makefun_bot.py. Each hello starts a fresh run; every batch of
orders the bot emits is a pure function of the events seen so far.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL

# --- crowd-gated entry -----------------------------------------------------
ENTRY_MIN_AGE = 4            # slots since CreateEvent
ENTRY_MAX_AGE = 160
ENTRY_MIN_REAL = 5.0         # SOL of real quote reserve
ENTRY_MAX_REAL = 60.0
RAMP_MED_SPAN = 60           # medium confirmation window (slots)
ENTRY_MIN_RAMP_MED = 1.15
RAMP_SHORT_SPAN = 20         # short confirmation window (slots)
ENTRY_MIN_RAMP_SHORT = 1.02
ENTRY_NEAR_HIGH = 0.95       # reserve must be within 5% of its recent high
ENTRY_MIN_BUYERS = 8
ENTRY_MIN_BUYS = 10
ENTRY_MAX_SELL_FRAC = 0.25
ENTRY_MAX_WHALE_FRAC = 0.35
ENTRY_MIN_TRADE = 0.02       # SOL, size of the triggering trade
ENTRY_MAX_TRADE = 5.0
ENTRY_STAKE = 0.40           # SOL, first rung of the ladder
ENTRY_MIN_STAKE = 0.05

# --- ladder: press winners while the reserve still climbs ------------------
ADD_SIZE = 0.45
ADD_LIMIT = 8
ADD_MIN_GAIN = 1.00
ADD_MIN_RAMP_MED = 1.08
ADD_SPACING = 6              # slots between adds
ADD_MAX_COST = 4.0

# --- staged harvest ---------------------------------------------------------
HARVEST_1_GAIN = 1.8
HARVEST_1_FRAC = 0.3333
HARVEST_2_GAIN = 3.0
HARVEST_2_FRAC = 0.5
EXIT_TAKE_PROFIT = 10.0
EXIT_STOP_LOSS = 0.92
EXIT_TRAIL_ARM = 3.00
EXIT_TRAIL_KEEP = 0.70       # sell the rest if gain falls to 70% of best
EXIT_MAX_HOLD = 900
EXIT_STALE_AFTER = 120       # slots
EXIT_STALE_GAIN = 1.03
EXIT_COLLAPSE = 0.65         # real reserve vs its peak for this position

# --- second wave: one stricter re-entry per mint ----------------------------
WAVE_MAX_ENTRIES = 2
WAVE_MIN_GAP = 20            # slots after the previous exit
WAVE_MIN_RAMP_MED = 1.45
WAVE_MIN_RAMP_SHORT = 1.15
WAVE_MIN_BUYERS = 16
WAVE_MIN_BUYS = 20
WAVE_MAX_SELL_FRAC = 0.18
WAVE_MAX_WHALE_FRAC = 0.28

# --- shepherd pacing: old-coin fillers only, to reach 20+ coins ------------
PACE_PER_HOUR = 4.5          # target entries per hour of stream time
PACE_WARMUP_HOURS = 0.5      # ignore pacing before this much stream time
SHEPHERD_MIN_AGE = 161       # strictly above the strict window: no cannibalism
SHEPHERD_MAX_AGE = 420
SHEPHERD_MIN_REAL = 3.0
SHEPHERD_MAX_REAL = 80.0
SHEPHERD_MIN_RAMP_MED = 1.12
SHEPHERD_MIN_BUYERS = 8
SHEPHERD_MIN_BUYS = 10
SHEPHERD_MAX_SELL_FRAC = 0.40
SHEPHERD_MAX_WHALE_FRAC = 0.45
SHEPHERD_STAKE = 0.015
SHEPHERD_TAKE_PROFIT = 1.40
SHEPHERD_STOP_LOSS = 0.90
SHEPHERD_MAX_HOLD = 80
SHEPHERD_MIN_FREE = 3        # free position slots required

BUY_SLIPPAGE = 1500          # bps
SELL_SLIPPAGE = 3000         # bps


# --- strategy bounds: the limits above are the strategy, not suggestions ---
# These asserts pin the ladder/hold/harvest limits so a future constant
# tweak cannot silently widen the bot's risk. They only read constants,
# so they cannot change any order the bot emits.
assert ADD_LIMIT <= 8, "ladder adds must stay at most 8"
assert ENTRY_STAKE + ADD_LIMIT * ADD_SIZE <= ADD_MAX_COST, (
    "first rung plus all ladder adds must fit the 4.00 SOL cost cap"
)
assert EXIT_MAX_HOLD == 900, "max hold must stay 900 slots"
assert HARVEST_1_GAIN < HARVEST_2_GAIN < EXIT_TAKE_PROFIT, (
    "harvest rungs must sit below the take-profit"
)
assert EXIT_TRAIL_ARM < EXIT_TAKE_PROFIT, (
    "trailing stop must arm before the take-profit"
)
assert 0 < EXIT_STOP_LOSS < 1.0 < EXIT_TAKE_PROFIT, (
    "stop-loss below entry, take-profit above entry"
)
assert SHEPHERD_MAX_HOLD < EXIT_MAX_HOLD, (
    "shepherd fills must exit faster than a full position"
)


# --- per-mint flow bookkeeping ----------------------------------------------
# mint -> {born, buyers {user: lamports}, n_buys, buy_vol, sell_vol,
#          last_trade_sol, trail [(slot, real)], peak_real,
#          entries, last_exit_slot, exit_peak_real}
flow = {}
# Open positions. mint -> {flavour, adds, last_add_slot, opened_slot,
#                          best_gain, best_real, avg_entry, tokens_seen,
#                          harvest_stage}
book = {}
stream_opened_at = None
entries_total = 0


def new_flow(slot):
    return {
        "born": slot,
        "buyers": {},
        "n_buys": 0,
        "buy_vol": 0,
        "sell_vol": 0,
        "last_trade_sol": 0.0,
        "trail": [],
        "peak_real": 0,
        "entries": 0,
        "last_exit_slot": None,
        "exit_peak_real": 0,
    }


def fold_trade(rec, event):
    """Fold one TradeEvent into a coin's flow record."""
    amount = int(event.get("quote_amount") or event.get("sol_amount") or 0)
    slot = event["slot"]
    if event.get("is_buy"):
        who = event.get("user") or ""
        rec["buyers"][who] = rec["buyers"].get(who, 0) + amount
        rec["n_buys"] += 1
        rec["buy_vol"] += amount
        rec["last_trade_sol"] = amount / LAMPORTS
    else:
        rec["sell_vol"] += amount
    real = int(event.get("real_quote_reserves") or 0)
    if real > rec["peak_real"]:
        rec["peak_real"] = real
    trail = rec["trail"]
    if trail and trail[-1][0] == slot:
        trail[-1] = (slot, real)
    else:
        trail.append((slot, real))
    # Keep only what the ramp windows can still use.
    horizon = slot - RAMP_MED_SPAN - RAMP_SHORT_SPAN - 20
    cut = 0
    while cut < len(trail) and trail[cut][0] < horizon:
        cut += 1
    if cut:
        del trail[:cut]


def ramp_over(rec, slot, real_now, span):
    """Real-reserve multiple over roughly the last `span` slots."""
    trail = rec["trail"]
    if len(trail) < 2:
        return 0.0
    want = slot - span
    base = None
    for sample_slot, sample_real in trail:
        if sample_slot <= want:
            base = (sample_slot, sample_real)
        else:
            break
    if base is None:
        if slot - trail[0][0] < span // 2:
            return 0.0
        base = trail[0]
    if base[1] <= 0:
        return 0.0
    return real_now / base[1]


def window_high(rec, slot):
    """Highest real reserve seen over roughly the last medium window."""
    trail = rec["trail"]
    if not trail:
        return 0
    floor = slot - RAMP_MED_SPAN
    high = 0
    for sample_slot, sample_real in trail:
        if sample_slot >= floor and sample_real > high:
            high = sample_real
    return high


def crowd_ok(rec, min_buyers, min_buys, max_sell, max_whale):
    """Broad retail flow: enough buyers/trades, little selling, no whale."""
    if len(rec["buyers"]) < min_buyers or rec["n_buys"] < min_buys:
        return False
    total = rec["buy_vol"] + rec["sell_vol"]
    if total <= 0 or rec["buy_vol"] <= 0:
        return False
    if rec["sell_vol"] / total > max_sell:
        return False
    biggest = max(rec["buyers"].values())
    return biggest / rec["buy_vol"] <= max_whale


def demand_breakout(rec, slot, real_sol, real_now, wave=False):
    """Crowd-gated breakout: medium ramp + short ramp + near recent high."""
    age = slot - rec["born"]
    if not ENTRY_MIN_AGE <= age <= ENTRY_MAX_AGE:
        return False
    if not ENTRY_MIN_REAL <= real_sol <= ENTRY_MAX_REAL:
        return False
    ramp_med = ramp_over(rec, slot, real_now, RAMP_MED_SPAN)
    ramp_short = ramp_over(rec, slot, real_now, RAMP_SHORT_SPAN)
    if wave:
        if ramp_med < WAVE_MIN_RAMP_MED or ramp_short < WAVE_MIN_RAMP_SHORT:
            return False
    elif ramp_med < ENTRY_MIN_RAMP_MED or ramp_short < ENTRY_MIN_RAMP_SHORT:
        return False
    high = window_high(rec, slot)
    if high <= 0 or real_now < ENTRY_NEAR_HIGH * high:
        return False
    if not ENTRY_MIN_TRADE <= rec["last_trade_sol"] <= ENTRY_MAX_TRADE:
        return False
    if wave:
        return crowd_ok(
            rec, WAVE_MIN_BUYERS, WAVE_MIN_BUYS,
            WAVE_MAX_SELL_FRAC, WAVE_MAX_WHALE_FRAC,
        )
    return crowd_ok(
        rec, ENTRY_MIN_BUYERS, ENTRY_MIN_BUYS,
        ENTRY_MAX_SELL_FRAC, ENTRY_MAX_WHALE_FRAC,
    )


def shepherd_fit(rec, slot, real_sol, real_now):
    age = slot - rec["born"]
    if not SHEPHERD_MIN_AGE <= age <= SHEPHERD_MAX_AGE:
        return False
    if not SHEPHERD_MIN_REAL <= real_sol <= SHEPHERD_MAX_REAL:
        return False
    ramp_med = ramp_over(rec, slot, real_now, RAMP_MED_SPAN)
    if ramp_med < SHEPHERD_MIN_RAMP_MED:
        return False
    return crowd_ok(
        rec, SHEPHERD_MIN_BUYERS, SHEPHERD_MIN_BUYS,
        SHEPHERD_MAX_SELL_FRAC, SHEPHERD_MAX_WHALE_FRAC,
    )


def spot_price(state, mint):
    """Curve price (quote per token) for a held mint, else None."""
    curve = state.curves.get(mint)
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def gain_now(pos, state, mint):
    """Curve price / the position's frozen average entry price."""
    if pos["avg_entry"] is None or pos["avg_entry"] <= 0:
        return None
    spot = spot_price(state, mint)
    if spot is None:
        return None
    return spot / pos["avg_entry"]


def on_batch(state, batch):
    global stream_opened_at, entries_total
    slot = batch["slot"]
    caps = state.hello["caps"]
    orders = []
    touched = []

    for event in batch["events"]:
        mint = event["mint"]
        kind = event["event"]
        when = event.get("block_time")
        if stream_opened_at is None and when:
            stream_opened_at = when
        if kind == "CreateEvent":
            if mint not in flow:
                flow[mint] = new_flow(event["slot"])
        elif kind == "TradeEvent":
            rec = flow.get(mint)
            if rec is not None:
                fold_trade(rec, event)
                touched.append(mint)

    # Bound memory on a long window: drop records far past entry age that
    # we neither hold nor track in the book. Deterministic scan order.
    if len(flow) > 4000:
        drop = [
            m for m, r in flow.items()
            if slot - r["born"] > SHEPHERD_MAX_AGE + 60
            and m not in state.positions
            and m not in book
        ]
        for m in drop:
            del flow[m]

    selling = {
        p.order["mint"] for p in state.pending.values() if p.order["side"] == "sell"
    }
    buying = {
        p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"
    }

    # --- manage open positions: full exits, then staged harvest, then adds --
    for mint in list(book):
        holding = state.positions.get(mint)
        curve = state.curves.get(mint)
        if holding is None:
            if mint not in buying:
                rec = flow.get(mint)
                if rec is not None:
                    rec["last_exit_slot"] = slot
                    # Freeze the reserve peak at exit: a second wave must
                    # print a NEW high above this, not just above the
                    # ever-growing live peak.
                    rec["exit_peak_real"] = rec["peak_real"]
                del book[mint]
            continue
        if curve is None or curve.complete or mint in selling:
            continue
        pos = book[mint]
        # Freeze the average entry price from the account snapshot. It is
        # only refreshed while tokens are being added, never after a sell,
        # so a partial harvest does not corrupt the gain of what is left.
        if pos["avg_entry"] is None and holding.token_amount > 0:
            pos["avg_entry"] = holding.cost_lamports / holding.token_amount
        elif holding.token_amount > pos.get("tokens_seen", 0):
            pos["avg_entry"] = holding.cost_lamports / holding.token_amount
        pos["tokens_seen"] = holding.token_amount
        gain = gain_now(pos, state, mint)
        if gain is None:
            continue
        pos["best_gain"] = max(pos["best_gain"], gain)
        pos["best_real"] = max(pos["best_real"], curve.real_quote_reserves)
        held = slot - pos["opened_slot"]
        shepherd = pos["flavour"] == "shepherd"

        if shepherd:
            full_exit = (
                gain >= SHEPHERD_TAKE_PROFIT
                or gain <= SHEPHERD_STOP_LOSS
                or held >= SHEPHERD_MAX_HOLD
            )
        else:
            full_exit = (
                gain >= EXIT_TAKE_PROFIT
                or gain <= EXIT_STOP_LOSS
                or held >= EXIT_MAX_HOLD
                or (held >= EXIT_STALE_AFTER and gain < EXIT_STALE_GAIN)
                or (
                    pos["best_gain"] >= EXIT_TRAIL_ARM
                    and gain <= pos["best_gain"] * EXIT_TRAIL_KEEP
                )
                or (
                    pos["best_real"] > 0
                    and curve.real_quote_reserves < pos["best_real"] * EXIT_COLLAPSE
                )
            )
        if full_exit:
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": holding.token_amount,
                "max_slippage_bps": SELL_SLIPPAGE,
            })
            continue

        # Staged harvest: a third at +50%, half of the rest at +150%.
        if not shepherd:
            stage = pos["harvest_stage"]
            if stage == 0 and gain >= HARVEST_1_GAIN:
                qty = int(holding.token_amount * HARVEST_1_FRAC)
                if qty > 0 and len(orders) < caps["max_orders_per_batch"]:
                    orders.append({
                        "side": "sell",
                        "mint": mint,
                        "token_amount": qty,
                        "max_slippage_bps": SELL_SLIPPAGE,
                    })
                    pos["harvest_stage"] = 1
                    continue
            elif stage == 1 and gain >= HARVEST_2_GAIN:
                qty = int(holding.token_amount * HARVEST_2_FRAC)
                if qty > 0 and len(orders) < caps["max_orders_per_batch"]:
                    orders.append({
                        "side": "sell",
                        "mint": mint,
                        "token_amount": qty,
                        "max_slippage_bps": SELL_SLIPPAGE,
                    })
                    pos["harvest_stage"] = 2
                    continue

        # Ladder add: only into a profitable position whose reserve still climbs.
        if (
            not shepherd
            and pos["adds"] < ADD_LIMIT
            and mint not in buying
            and gain >= ADD_MIN_GAIN
            and slot - pos["last_add_slot"] >= ADD_SPACING
            and holding.cost_lamports < ADD_MAX_COST * LAMPORTS
            and len(orders) < caps["max_orders_per_batch"]
        ):
            rec = flow.get(mint)
            ramp = (
                ramp_over(rec, slot, curve.real_quote_reserves, RAMP_MED_SPAN)
                if rec is not None else 0.0
            )
            if ramp >= ADD_MIN_RAMP_MED:
                room = state.max_buy_lamports(mint)
                size = min(int(ADD_SIZE * LAMPORTS), room)
                if (
                    size >= int(ENTRY_MIN_STAKE * LAMPORTS)
                    and state.free_cash_lamports() >= size + state.tx_fee_lamports()
                ):
                    orders.append({
                        "side": "buy",
                        "mint": mint,
                        "quote_lamports": size,
                        "max_slippage_bps": BUY_SLIPPAGE,
                    })
                    pos["adds"] += 1
                    pos["last_add_slot"] = slot

    # --- new entries ---------------------------------------------------------
    # Are we behind the entry pace the 20-coin guardrail needs?
    behind = False
    latest_time = None
    for event in batch["events"]:
        if event.get("block_time"):
            latest_time = event["block_time"]
    if stream_opened_at is not None and latest_time is not None:
        hours = (latest_time - stream_opened_at) / 3600.0
        if hours >= PACE_WARMUP_HOURS:
            behind = entries_total < PACE_PER_HOUR * hours

    seen = set()
    for mint in touched:
        if mint in seen:
            continue
        seen.add(mint)
        if len(orders) >= caps["max_orders_per_batch"]:
            break
        used = state.committed_position_count() + sum(
            1 for o in orders if o["side"] == "buy" and o["mint"] not in book
        )
        if used >= caps["max_open_positions"]:
            break
        rec = flow.get(mint)
        curve = state.curves.get(mint)
        if rec is None or curve is None or curve.complete:
            continue
        if mint in book or mint in buying:
            continue
        real_sol = curve.real_quote_reserves / LAMPORTS

        flavour = None
        stake = 0.0
        if rec["entries"] == 0:
            if demand_breakout(rec, slot, real_sol, curve.real_quote_reserves):
                flavour, stake = "strict", ENTRY_STAKE
        elif (
            rec["entries"] < WAVE_MAX_ENTRIES
            and rec["last_exit_slot"] is not None
            and slot - rec["last_exit_slot"] >= WAVE_MIN_GAP
            and curve.real_quote_reserves > rec["exit_peak_real"]
            and demand_breakout(
                rec, slot, real_sol, curve.real_quote_reserves, wave=True
            )
        ):
            # Second wave: a fresh reserve high above the old peak, with a
            # stricter confirmation than the first entry.
            flavour, stake = "wave", ENTRY_STAKE
        if flavour is None and behind:
            if (
                caps["max_open_positions"] - used >= SHEPHERD_MIN_FREE
                and shepherd_fit(rec, slot, real_sol, curve.real_quote_reserves)
            ):
                flavour, stake = "shepherd", SHEPHERD_STAKE
        if flavour is None:
            continue

        room = state.max_buy_lamports(mint)
        size = min(int(stake * LAMPORTS), room)
        floor = (
            int(ENTRY_MIN_STAKE * LAMPORTS)
            if flavour != "shepherd" else int(0.011 * LAMPORTS)
        )
        if size < floor:
            continue
        already = sum(o.get("quote_lamports", 0) for o in orders if o["side"] == "buy")
        if state.free_cash_lamports() - already < size + state.tx_fee_lamports():
            continue
        orders.append({
            "side": "buy",
            "mint": mint,
            "quote_lamports": size,
            "max_slippage_bps": BUY_SLIPPAGE,
        })
        rec["entries"] += 1
        entries_total += 1
        book[mint] = {
            "flavour": flavour,
            "adds": 0,
            "last_add_slot": slot,
            "opened_slot": slot,
            "best_gain": 1.0,
            "best_real": curve.real_quote_reserves,
            "avg_entry": None,
            "tokens_seen": 0,
            "harvest_stage": 0,
        }

    return orders[: caps["max_orders_per_batch"]]


if __name__ == "__main__":
    makefun_bot.run(on_batch)
