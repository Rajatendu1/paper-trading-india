# EXP-002: three strategy arms on NIFTY 50 stocks (rules specified before the run)

Written BEFORE the first run, on 2026-11-27. Any rule change after seeing
results is a new experiment entry in `experiments/log.md`, never an edit of
this one.

## Purpose

EXP-001 tested one mechanical trend rule and it underperformed the benchmark
(+11.15% net vs +27.8% NIFTY 50 price return, with the unmatched-treatments
caveat recorded in experiments/log.md). The project's stated goal is to test
different algorithms and see which performs better. EXP-002 runs three arms
under identical conventions so the comparison isolates the strategy rules.

## Universe, data, execution, costs, capital (unchanged from EXP-001)

- Universe: the 50 current NIFTY 50 constituents, snapshot of 2026-11-14
  (survivorship bias as recorded for EXP-001).
- Data: daily OHLCV from Yahoo Finance via yfinance 1.8.0,
  `auto_adjust=True`. Period 2023-11-14 to 2026-11-13 (last close). The
  EXP-001 cache was re-downloaded on 2026-11-27 and
  `scripts/verify_exp001.py` reproduced every recorded EXP-001 number
  exactly (449 checks), so the re-downloaded data is equivalent for
  comparison.
- Execution: next trading day's open, 10 bps slippage per side.
- Costs: `papertrading/costs.py` delivery model (assumption of 2026-11-14,
  applied uniformly; not necessarily the owner's broker).
- Capital: Rs 1,00,000 virtual; loss limit Rs 40,000, liquidates at the next
  open after a breach (NOT a hard cap; gaps can overshoot and will be
  reported).
- Benchmark: ^NSEI buy-and-hold price return over the same days. The
  EXP-001 unmatched-treatments caveat (adjusted strategy series vs
  price-return benchmark) applies unchanged and is not re-quantified here.

## Arm A: sma-cross-20-60-v2 (isolated sizing fix)

The EXP-001 follow-up recorded that all 86 skipped decisions were buys
rejected for insufficient cash: 25% sizing x 4 positions leaves no room for
costs, so effective concurrency was ~3. The register's candidate fix,
pre-registered here:

- Rules: IDENTICAL to EXP-001 (SMA(20) vs SMA(60) crossovers, one open buy
  per symbol, max 4 concurrent positions).
- Single change: position fraction 0.25 -> 0.24 of equity at the signal
  close, reserving ~4% of equity for transaction costs.
- Everything else unchanged, so any result difference vs EXP-001 is
  attributable to the sizing change plus data re-download (verified
  equivalent above).

## Arm B: rsi-14-30-55 (mean reversion)

- Indicator: RSI(14) of daily closes, Wilder's smoothing. First RSI value
  after 14 price changes; no signals before it exists.
- Buy: RSI crosses from >= 30 to < 30 at day D's close (decision on D).
- Sell: RSI crosses from <= 55 to > 55 at day D's close, full position.
- One open buy per symbol; no pyramiding; at most 4 concurrent positions;
  position fraction 0.24.

## Arm C: donchian-20-10 (breakout)

- Buy: day D's close exceeds the highest close of the prior 20 sessions
  (excluding D). Decision on D.
- Sell: day D's close falls below the lowest close of the prior 10 sessions
  (excluding D), full position.
- One open buy per symbol; no pyramiding; at most 4 concurrent positions;
  position fraction 0.24.

## What will be reported regardless of outcome

Per arm: total return net of itemized costs, max drawdown, trades executed,
skipped decisions, open positions at end, loss-limit status, benchmark
return. Every run, good or bad, is appended to `experiments/log.md`.
Historical simulation only - no future-performance claim, no investment
advice.
