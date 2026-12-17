[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/febry10/pump-fun-6h-paper-sprint-dec-15/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/febry10/pump-fun-6h-paper-sprint-dec-15/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)

# Pump.fun 6H Paper Trading Sprint (Dec 15)

A [make.fun](https://make.fun) bounty entry:
**"Pump.fun 6H Paper Trading Sprint (Dec 15): Free Entry, Top 10 Paid"**
([bounty page](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)).

## Strategy — "Crowd-Gated Ladder"

A crowd-gated breakout paper-trading bot for the pumpfun-replay/v2 harness:

- crowd-gated breakout entry, first rung 0.40 SOL, up to 8 ladder adds of 0.45 SOL (fee cap 4.00 SOL);
- staged harvest: ⅓ at +80%, half of the rest at +200%;
- trailing armed at 3.0x with 30% giveback, take-profit 10x, stop-loss 0.92, max hold 900 slots;
- one tighter second-wave re-entry, shepherd pacing for the 20-coin guardrail.

Local dev grade: **+11.06 SOL net PnL** (95 coins, 357 fills, 108 round trips).

## Run

```sh
python3 -P -s main.py
```

`main.py` (Python 3, standard library only, no network, no randomness)
drives the replay through `vendor/makefun_bot.py` (kit SDK).

---

Entry for the [make.fun](https://make.fun/r/xttqesbf) bounty — play with referral code `xttqesbf`.
