# Pump.fun 6H Paper Sprint — Reversal Bot

A deterministic paper-trading bot for the make.fun bounty
[Pump.fun 6H Paper Sprint: Free Entry, Top 10 Paid](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e).

[![Competition](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![Rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/thanhtaichess/pumpfun-paper-sprint-bot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![Reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/thanhtaichess/pumpfun-paper-sprint-bot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

## What it does

Reversal trading with pivot confirmation — it never chases momentum. The bot tracks every
coin's running peak and trough on the bonding curve. A coin is armed after a 60% fall from
its peak; it buys only once the fall has turned: the trough has held for at least 180 slots,
buyers have supplied at least 58% of the quote volume since the trough, and the price has
lifted 1% off the trough. Positions (0.03 SOL each, at most 5 open) exit on a 35% stop loss
or at a 250-slot time review. There is no fixed take profit: in dev testing a price cap
truncated the rare curve-completion rally that pays for this strategy.

See [STRATEGY.md](STRATEGY.md) for the full rules and the measured dev numbers.

## Run

```sh
python3 -P -s main.py   # speaks agent-fun/replay/v2 on stdin/stdout via vendor/makefun_bot.py
```

The bot is a single `main.py` plus the kit's vendored SDK (`vendor/makefun_bot.py`,
unmodified). No network, no clock, no randomness: the same input produces the same orders
byte for byte.
