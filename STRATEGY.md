# Strategy — deep-dip reversal with pivot confirmation (short harvest)

This bot never chases momentum. A coin becomes a candidate only after it has
fallen at least 60% from a peak tracked on the bonding curve. The entry then
waits for a *pivot*: the trough must hold for at least 180 slots, buy-side
quote flow since the trough must be at least 58% of the total, and the price
must have lifted 1% off the trough. Positions are small and fixed
(0.03 SOL, capped at 1% of the coin's real reserve), at most 5 open at once.

Exits are deliberately short: a 35% stop loss, or a time review 250 slots
after entry. There is no take-profit — in the dev window the entire profit
came from a fat right tail (rare coins that ran to curve completion), and
capping or trailing exits destroyed exactly that tail. The short time stop
was the single biggest robustness improvement found: the bounce harvest
peaks early, and longer holds bled it back in every sub-window.

## Dev-window results (kit grade-local, driver process)

- Net PnL **+0.185955082 SOL** on 10 SOL paper capital (90% interval
  −0.182 .. +0.817 SOL), 153 fills, 77 counted round trips over 63 coins,
  win rate 19.5%, max drawdown 0.0140, guardrails met.
- Fees: 0.0565 SOL curve + 0.0165 SOL tx; net at 2× fees **+0.1112 SOL**.
- Two executions produced identical action logs (deterministic).

## Honest caveats

- The profit is tail-driven: the top 3 coins made 94% of the gains, and one
  curve completion contributed +0.3226 SOL. Without the top 3 the dev net is
  **−0.157 SOL**; ordinary round trips bled about −0.002 SOL each on average.
- Standalone quarters (own offline engine port, exact against grade-local):
  Q1 −0.028, Q2 −0.037, Q3 −0.052, Q4 +0.296 SOL — three of four quarters
  lose a little; the strategy only pays when its rare tail events show up.
- The kit's block-surrogate stress test is the hardest check: on 8 rebuilt
  windows the strategy lost money 8 times out of 8 (median −0.12 SOL,
  p10 −0.22, p90 −0.06). Rebuilt windows remove the specific coins this
  window's profit came from, so expectations on a fresh window should be
  modest: the dev-window profit depends on rare tail events showing up.
