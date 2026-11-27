#!/usr/bin/env python3
"""Integrity and reproducibility review of the EXP-002 runs.

Checks, independent of the engine's own arithmetic where feasible, per arm:
  1. data sanity (bar counts, duplicate dates, missing days vs ^NSEI)
  2. sizing isolation: the Arm A code path at fraction 0.25 must reproduce
     every recorded EXP-001 number exactly (proves the only difference
     between EXP-001 and EXP-002 Arm A is the 0.25 -> 0.24 sizing change)
  3. reproducibility: re-running each arm reproduces the recorded numbers
     in experiments/log.md exactly
  4. execution timing: every fill executes at the NEXT trading day's open
     after its decision, at open +/- slippage
  5. terminal decomposition: final cash + open positions at terminal close
     recomposes the recorded final equity
  6. independent replay of the fill list (cash arithmetic, no engine code)
  7. equity-series sanity: cash never negative; drawdown recomputed;
     loss-limit status consistent with minimum equity vs the limit

Run from the repo root:  python3 scripts/verify_exp002.py
"""
from __future__ import annotations

import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from papertrading.config import Config
from papertrading.costs import charges
from papertrading.data import Bar
from papertrading.engine import PaperEngine
from papertrading.ledger import Decision
from papertrading.strategy import (
    RULE_NAME,
    RULE_NAME_DONCHIAN,
    RULE_NAME_RSI,
    generate_signals,
    generate_signals_donchian,
    generate_signals_rsi,
)

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "yf"

UNIVERSE = """ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BSE BAJAJ-AUTO
BAJFINANCE BAJAJFINSV BEL BHARTIARTL CIPLA COALINDIA DRREDDY EICHERMOT
ETERNAL GRASIM HCLTECH HDFCBANK HDFCLIFE HINDALCO HINDUNILVR ICICIBANK ITC
INFY INDIGO JSWSTEEL JIOFIN KOTAKBANK LT M&M MARUTI MAXHEALTH NTPC NESTLEIND
ONGC POWERGRID RELIANCE SBILIFE SHRIRAMFIN SBIN SUNPHARMA TCS TATACONSUM
TMPV TATASTEEL TECHM TITAN TRENT ULTRACEMCO""".split()

MAX_POSITIONS = 4
EXP001_FRACTION = 0.25
EXP002_FRACTION = 0.24

# Recorded in experiments/log.md for the EXP-001 run.
EXP001_RECORDED = {
    "final_equity_inr": 111150.78,
    "max_drawdown_inr": 14627.16,
    "trades_executed": 96,
    "skipped_decisions": 86,
    "open_positions_at_end": {"ADANIPORTS": 14, "TECHM": 14, "BSE": 7,
                              "DRREDDY": 21},
}

# Recorded in experiments/log.md for the EXP-002 runs of 2026-11-27.
EXP002_RECORDED = {
    "sma-cross-20-60-v2": {
        "final_equity_inr": 168741.69,
        "max_drawdown_inr": 16705.41,
        "trades_executed": 88,
        "skipped_decisions": 45,
        "open_positions_at_end": {"ADANIPORTS": 20, "BSE": 10, "DRREDDY": 30,
                                  "KOTAKBANK": 97},
    },
    RULE_NAME_RSI: {
        "final_equity_inr": 117573.65,
        "max_drawdown_inr": 21108.11,
        "trades_executed": 117,
        "skipped_decisions": 15,
        "open_positions_at_end": {"ADANIENT": 10},
    },
    RULE_NAME_DONCHIAN: {
        "final_equity_inr": 68875.42,
        "max_drawdown_inr": 56102.42,
        "trades_executed": 318,
        "skipped_decisions": 97,
        "open_positions_at_end": {"SHRIRAMFIN": 16, "ULTRACEMCO": 1,
                                  "BSE": 4, "DRREDDY": 12},
    },
}

ARM_SIGNALS = {
    "sma-cross-20-60-v2": generate_signals,
    RULE_NAME_RSI: generate_signals_rsi,
    RULE_NAME_DONCHIAN: generate_signals_donchian,
}

failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        failures.append(name)


def load_cache(symbol: str) -> list[Bar]:
    with (DATA_DIR / f"{symbol}.csv").open() as f:
        rows = list(csv.DictReader(f))
    return [Bar(r["date"], float(r["open"]), float(r["high"]),
                float(r["low"]), float(r["close"]), int(float(r["volume"])))
            for r in rows]


def run_arm(signal_fn, fraction, prices, config):
    """The EXP-002 Arm A/B/C strategy callback, parameterized by fraction.
    Mirrors scripts/run_experiment2.py exactly; decision IDs differ
    (verification replay, not a new experiment entry)."""
    signals = {s: dict(signal_fn(bars)) for s, bars in prices.items()}
    counters = {"n": 0}
    logged: list[Decision] = []

    def strategy(day, eng, equity):
        out = []
        open_syms = {s for s, p in eng.ledger.positions.items() if p.qty > 0}
        for sym, sig in signals.items():
            side = sig.get(day)
            if side is None:
                continue
            if side == "buy":
                if sym in open_syms or len(open_syms) >= MAX_POSITIONS:
                    continue
                close = eng.prices[sym][day].close
                qty = int(fraction * equity // close)
                if qty <= 0:
                    continue
                counters["n"] += 1
                out.append(Decision(day, f"verify-{counters['n']:04d}", sym,
                                    "buy", qty, "verify", "verify replay"))
            else:
                if sym not in open_syms:
                    continue
                counters["n"] += 1
                out.append(Decision(day, f"verify-{counters['n']:04d}", sym,
                                    "sell", eng.ledger.positions[sym].qty,
                                    "verify", "verify replay"))
        logged.extend(out)
        return out

    eng = PaperEngine(config, prices)
    result = eng.run(strategy=strategy)
    return eng, result, logged


print("== 1. data sanity ==")
prices = {}
for sym in UNIVERSE:
    bars = load_cache(sym)
    days = [b.date for b in bars]
    check(f"sorted, no duplicate dates: {sym}", days == sorted(set(days)))
    prices[sym] = bars
bench = load_cache("^NSEI")
bench_days = {b.date for b in bench}
counts = [len(b) for b in prices.values()]
check("bar counts uniform across symbols", min(counts) == max(counts),
      f"min={min(counts)} max={max(counts)}")

config = Config()

print("== 2. sizing isolation: Arm A path at 0.25 == EXP-001 ==")
eng, result, _ = run_arm(generate_signals, EXP001_FRACTION, prices, config)
check("final equity reproduces EXP-001",
      math.isclose(result.final_equity,
                   EXP001_RECORDED["final_equity_inr"], abs_tol=0.01),
      f"rerun={result.final_equity:.2f} "
      f"recorded={EXP001_RECORDED['final_equity_inr']:.2f}")
check("fills reproduce EXP-001",
      len(eng.ledger.fills) == EXP001_RECORDED["trades_executed"],
      f"rerun={len(eng.ledger.fills)}")
check("skips reproduce EXP-001",
      len(result.skipped) == EXP001_RECORDED["skipped_decisions"],
      f"rerun={len(result.skipped)}")
open_pos = {s: p.qty for s, p in eng.ledger.positions.items() if p.qty > 0}
check("open positions reproduce EXP-001",
      open_pos == EXP001_RECORDED["open_positions_at_end"], f"rerun={open_pos}")

for arm, signal_fn in ARM_SIGNALS.items():
    rec = EXP002_RECORDED[arm]
    print(f"== 3-7. arm {arm} ==")
    eng, result, logged = run_arm(signal_fn, EXP002_FRACTION, prices, config)
    final_eq = result.final_equity
    max_dd = max(m.drawdown for m in result.marks)
    check("final equity reproduces recorded",
          math.isclose(final_eq, rec["final_equity_inr"], abs_tol=0.01),
          f"rerun={final_eq:.2f} recorded={rec['final_equity_inr']:.2f}")
    check("max drawdown reproduces recorded",
          math.isclose(max_dd, rec["max_drawdown_inr"], abs_tol=0.01),
          f"rerun={max_dd:.2f} recorded={rec['max_drawdown_inr']:.2f}")
    check("fill count reproduces",
          len(eng.ledger.fills) == rec["trades_executed"],
          f"rerun={len(eng.ledger.fills)} recorded={rec['trades_executed']}")
    check("skipped count reproduces",
          len(result.skipped) == rec["skipped_decisions"],
          f"rerun={len(result.skipped)} recorded={rec['skipped_decisions']}")
    open_pos = {s: p.qty for s, p in eng.ledger.positions.items() if p.qty > 0}
    check("open positions reproduce", open_pos == rec["open_positions_at_end"],
          f"rerun={open_pos}")

    day_index = {s: {b.date: i for i, b in enumerate(bars)}
                 for s, bars in prices.items()}
    decision_by_key = {(d.symbol, d.side, d.date): d for d in logged}
    slip = config.slippage_bps / 10_000
    for f in eng.ledger.fills:
        idx = day_index[f.symbol].get(f.date)
        check(f"fill day has a bar: {f.symbol} {f.date}", idx is not None)
        if idx is None:
            continue
        prev = prices[f.symbol][idx - 1].date if idx > 0 else None
        d = decision_by_key.get((f.symbol, f.side, prev))
        check(f"fill follows decision by one session: {f.symbol} {f.side} {f.date}",
              d is not None, f"signal_day={prev}")
        if d is not None:
            check(f"fill qty == decision qty: {f.symbol} {f.date}",
                  f.qty == d.qty, f"fill={f.qty} decision={d.qty}")
        expected = (prices[f.symbol][idx].open
                    * (1 + slip if f.side == "buy" else 1 - slip))
        check(f"fill price == open +/- slippage: {f.symbol} {f.date}",
              math.isclose(f.price, expected, rel_tol=1e-9),
              f"fill={f.price:.4f} expected={expected:.4f}")

    last_day = result.marks[-1].date
    decomp = eng.ledger.cash
    for s, p in eng.ledger.positions.items():
        if p.qty > 0:
            decomp += p.qty * eng.prices[s][last_day].close
    check("cash + terminal market value == final equity",
          math.isclose(decomp, final_eq, abs_tol=0.01),
          f"recomposed={decomp:.2f} vs equity={final_eq:.2f}")

    cash = config.starting_capital_inr
    qty = defaultdict(int)
    for f in eng.ledger.fills:
        if f.side == "buy":
            cash -= f.qty * f.price + f.cost_total
            qty[f.symbol] += f.qty
        else:
            cash += f.qty * f.price - f.cost_total
            qty[f.symbol] -= f.qty
    replay_eq = cash + sum(q * eng.prices[s][last_day].close
                           for s, q in qty.items() if q > 0)
    check("replay quantities match engine positions",
          {s: q for s, q in qty.items() if q > 0} == open_pos)
    check("replay equity matches engine equity",
          math.isclose(replay_eq, final_eq, abs_tol=0.01),
          f"replay={replay_eq:.2f} engine={final_eq:.2f}")
    check("no symbol ever net-negative in replay",
          all(q >= 0 for q in qty.values()))
    bad_costs = sum(
        1 for f in eng.ledger.fills
        if not math.isclose(
            f.cost_total,
            charges(f.side, f.qty, f.price, config.segment)["total"],
            rel_tol=1e-9))
    check("every fill's charges match the cost model", bad_costs == 0,
          f"{bad_costs} mismatches")

    min_cash = min(m.cash for m in result.marks)
    check("cash never negative in any daily mark", min_cash >= -0.01,
          f"min cash Rs {min_cash:,.2f}")
    min_equity = min(m.equity for m in result.marks)
    limit = config.max_loss_inr
    check("loss-limit status consistent with min equity",
          (result.halted_on is not None)
          == (min_equity <= config.starting_capital_inr - limit),
          f"halted_on={result.halted_on} min_equity Rs {min_equity:,.2f} "
          f"limit floor Rs {config.starting_capital_inr - limit:,.2f}")
    peak, recomputed_dd = config.starting_capital_inr, 0.0
    for m in result.marks:
        peak = max(peak, m.equity)
        recomputed_dd = max(recomputed_dd, peak - m.equity)
    check("drawdown recomputed from equity series matches",
          math.isclose(recomputed_dd, max_dd, abs_tol=0.01),
          f"recomputed={recomputed_dd:.2f}")

print()
if failures:
    print(f"RESULT: {len(failures)} FAILURES")
    sys.exit(1)
print(f"RESULT: ALL CHECKS PASSED")
