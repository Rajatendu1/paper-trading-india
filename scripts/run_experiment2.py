#!/usr/bin/env python3
"""Run EXP-002 locally: three strategy arms on NIFTY 50 stocks.

Rules frozen in docs/experiment2.md BEFORE the first run. Arm A is the
EXP-001 SMA crossover with the pre-registered sizing fix (0.24 fraction);
arms B and C are RSI mean reversion and Donchian breakout. Same universe,
period, data, execution, costs and benchmark as EXP-001.

Data is cached to data/ (gitignored - downloaded for local computation,
never redistributed). Prints honest summaries and appends every result to
experiments/log.md (append-only).

Usage: python3 scripts/run_experiment2.py
"""
from __future__ import annotations

import csv
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from papertrading.config import Config
from papertrading.data import Bar
from papertrading.engine import PaperEngine
from papertrading.ledger import Decision, DecisionLog
from papertrading.report import summarize
from papertrading.strategy import (
    RULE_NAME_DONCHIAN,
    RULE_NAME_RSI,
    generate_signals,
    generate_signals_donchian,
    generate_signals_rsi,
)

# Universe: current NIFTY 50 constituents, official NSE Indices CSV
# downloaded 2026-11-14 (survivorship bias documented in docs/experiment.md).
UNIVERSE = """ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BSE BAJAJ-AUTO
BAJFINANCE BAJAJFINSV BEL BHARTIARTL CIPLA COALINDIA DRREDDY EICHERMOT
ETERNAL GRASIM HCLTECH HDFCBANK HDFCLIFE HINDALCO HINDUNILVR ICICIBANK ITC
INFY INDIGO JSWSTEEL JIOFIN KOTAKBANK LT M&M MARUTI MAXHEALTH NTPC NESTLEIND
ONGC POWERGRID RELIANCE SBILIFE SHRIRAMFIN SBIN SUNPHARMA TCS TATACONSUM
TMPV TATASTEEL TECHM TITAN TRENT ULTRACEMCO""".split()

START, END = "2023-11-14", "2026-11-14"  # yfinance end is exclusive
MAX_POSITIONS = 4
POSITION_FRACTION = 0.24  # EXP-002: reserves ~4% of equity for costs
DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "yf"

ARMS = {
    "sma-cross-20-60-v2": generate_signals,
    RULE_NAME_RSI: generate_signals_rsi,
    RULE_NAME_DONCHIAN: generate_signals_donchian,
}


def load_bars(symbol: str) -> list[Bar]:
    cache = DATA_DIR / f"{symbol}.csv"
    if not cache.exists():
        raise RuntimeError(f"missing cache {cache}; run the EXP-001 fetch first")
    with cache.open() as f:
        rows = list(csv.DictReader(f))
    return [Bar(r["date"], float(r["open"]), float(r["high"]),
                float(r["low"]), float(r["close"]), int(float(r["volume"])))
            for r in rows]


def run_arm(arm: str, signal_fn, prices: dict[str, list[Bar]],
            config: Config, run_date: str) -> dict:
    signals = {s: dict(signal_fn(bars)) for s, bars in prices.items()}
    counters = {"n": 0}
    decision_log = DecisionLog(Path(__file__).resolve().parents[1]
                               / "decisions" / "log.csv")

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
                qty = int(POSITION_FRACTION * equity // close)
                if qty <= 0:
                    continue
                counters["n"] += 1
                d = Decision(day, f"exp002-{arm}-{run_date}-{counters['n']:04d}",
                             sym, "buy", qty, arm, "24% sizing (EXP-002)")
                decision_log.append(d)
                out.append(d)
            else:
                if sym not in open_syms:
                    continue
                counters["n"] += 1
                d = Decision(day, f"exp002-{arm}-{run_date}-{counters['n']:04d}",
                             sym, "sell", eng.ledger.positions[sym].qty,
                             arm, "rule exit (EXP-002)")
                decision_log.append(d)
                out.append(d)
        return out

    eng = PaperEngine(config, prices)
    result = eng.run(strategy=strategy)
    summary = summarize(config, result)
    summary["trades_executed"] = len(eng.ledger.fills)
    summary["open_positions_at_end"] = {
        s: p.qty for s, p in eng.ledger.positions.items() if p.qty > 0}
    return summary


def main() -> None:
    config = Config()
    run_date = date.today().isoformat()
    prices, failed = {}, []
    for sym in UNIVERSE:
        try:
            prices[sym] = load_bars(sym)
        except Exception as e:  # record and continue; report every failure
            failed.append((sym, str(e)))

    bench = load_bars("^NSEI")
    bench_ret = None
    if bench:
        first_day = min(b.date for bars in prices.values() for b in bars[:1])
        b0 = next((b.close for b in bench if b.date >= first_day), bench[0].close)
        bench_ret = round((bench[-1].close / b0 - 1) * 100, 2)

    log = Path(__file__).resolve().parents[1] / "experiments" / "log.md"
    with log.open("a") as lf:
        for arm, fn in ARMS.items():
            summary = run_arm(arm, fn, prices, config, run_date)
            summary["symbols_failed_download"] = failed
            summary["benchmark_nifty50_return_pct"] = bench_ret
            print(f"\n== {arm} ==")
            for k, v in summary.items():
                print(f"{k}: {v}")
            entry = (f"\n## EXP-002 run {run_date} - {arm}, NIFTY 50 universe "
                     f"(2026-11-14 snapshot), {START}..{END}\n")
            for k, v in summary.items():
                entry += f"- {k}: {v}\n"
            entry += ("- notes: rules frozen in docs/experiment2.md before "
                      "the run; same conventions as EXP-001 with position "
                      "fraction 0.24; adjusted Yahoo daily data "
                      "(re-downloaded 2026-11-27, EXP-001 numbers reproduce "
                      "exactly on it); survivorship-biased universe; "
                      "benchmark is price return (unmatched-treatments "
                      "caveat as recorded for EXP-001). Historical "
                      "simulation only - no future-performance claim.\n")
            lf.write(entry)
    print(f"\nappended to {log}")


if __name__ == "__main__":
    main()
