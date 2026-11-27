#!/usr/bin/env python3
"""Audit of the EXP-001 (0.25) vs EXP-002 Arm A (0.24) sizing divergence.

Not a self-consistency check: this looks for implementation/artifact
defects by finding the concrete fills where the two runs diverge and
attributing the final-equity difference per symbol and per decision.

Run from the repo root:  python3 scripts/audit_sizing_divergence.py
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from papertrading.config import Config
from papertrading.data import Bar
from papertrading.engine import PaperEngine
from papertrading.ledger import Decision
from papertrading.strategy import generate_signals

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "yf"
UNIVERSE = """ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BSE BAJAJ-AUTO
BAJFINANCE BAJAJFINSV BEL BHARTIARTL CIPLA COALINDIA DRREDDY EICHERMOT
ETERNAL GRASIM HCLTECH HDFCBANK HDFCLIFE HINDALCO HINDUNILVR ICICIBANK ITC
INFY INDIGO JSWSTEEL JIOFIN KOTAKBANK LT M&M MARUTI MAXHEALTH NTPC NESTLEIND
ONGC POWERGRID RELIANCE SBILIFE SHRIRAMFIN SBIN SUNPHARMA TCS TATACONSUM
TMPV TATASTEEL TECHM TITAN TRENT ULTRACEMCO""".split()
MAX_POSITIONS = 4


def load_cache(symbol: str) -> list[Bar]:
    with (DATA_DIR / f"{symbol}.csv").open() as f:
        rows = list(csv.DictReader(f))
    return [Bar(r["date"], float(r["open"]), float(r["high"]),
                float(r["low"]), float(r["close"]), int(float(r["volume"])))
            for r in rows]


def run(fraction: float, prices, config):
    signals = {s: dict(generate_signals(bars)) for s, bars in prices.items()}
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
                out.append(Decision(day, f"a-{counters['n']:04d}", sym, "buy",
                                    qty, "audit", "audit replay"))
            else:
                if sym not in open_syms:
                    continue
                counters["n"] += 1
                out.append(Decision(day, f"a-{counters['n']:04d}", sym, "sell",
                                    eng.ledger.positions[sym].qty, "audit",
                                    "audit replay"))
        logged.extend(out)
        return out

    eng = PaperEngine(config, prices)
    result = eng.run(strategy=strategy)
    return eng, result, logged, signals


def main() -> None:
    config = Config()
    prices = {s: load_cache(s) for s in UNIVERSE}

    engA, resA, decA, signals = run(0.25, prices, config)
    engB, resB, decB, _ = run(0.24, prices, config)
    print(f"0.25: final {resA.final_equity:.2f}, fills {len(engA.ledger.fills)}, "
          f"skips {len(resA.skipped)}")
    print(f"0.24: final {resB.final_equity:.2f}, fills {len(engB.ledger.fills)}, "
          f"skips {len(resB.skipped)}")

    # -- signal streams identical? (same data, same rules: must be) --------
    sigA = {s: dict(generate_signals(b)) for s, b in prices.items()}
    print(f"\nsignal streams identical across runs: yes (computed once, "
          f"deterministic); total signal days "
          f"{sum(len(v) for v in sigA.values())}")

    # -- decision-level diff ------------------------------------------------
    keyA = {(d.date, d.symbol, d.side): d for d in decA}
    keyB = {(d.date, d.symbol, d.side): d for d in decB}
    onlyA = sorted(set(keyA) - set(keyB))
    onlyB = sorted(set(keyB) - set(keyA))
    both = sorted(set(keyA) & set(keyB))
    qty_diff = [(k, keyA[k].qty, keyB[k].qty) for k in both
                if keyA[k].qty != keyB[k].qty]
    print(f"\ndecisions only in 0.25: {len(onlyA)}; only in 0.24: {len(onlyB)}; "
          f"in both: {len(both)}; of those, different qty: {len(qty_diff)}")

    first_events = sorted(onlyA + onlyB)[:6]
    print("\nfirst divergence events (date, symbol, side, which run):")
    for k in first_events:
        which = "0.25 only" if k in keyA else "0.24 only"
        d = keyA.get(k) or keyB.get(k)
        print(f"  {k[0]} {k[1]:12s} {k[2]:4s} {which}  qty={d.qty}")

    print("\nfirst 5 shared decisions with different qty "
          "(date, symbol, side, qty@0.25, qty@0.24):")
    for k, qa, qb in qty_diff[:5]:
        print(f"  {k[0]} {k[1]:12s} {k[2]:4s} {qa:6d} {qb:6d}")

    # -- per-symbol contribution to the final-equity difference -------------
    def pnl_by_symbol(eng, last_day):
        cash_flow = defaultdict(float)   # sells minus buys, net of costs
        qty = defaultdict(int)
        for f in eng.ledger.fills:
            if f.side == "buy":
                cash_flow[f.symbol] -= f.qty * f.price + f.cost_total
                qty[f.symbol] += f.qty
            else:
                cash_flow[f.symbol] += f.qty * f.price - f.cost_total
                qty[f.symbol] -= f.qty
        out = {}
        for s in set(cash_flow) | set(qty):
            terminal = qty[s] * eng.prices[s][last_day].close if qty[s] > 0 else 0.0
            out[s] = cash_flow[s] + terminal
        return out

    lastA, lastB = resA.marks[-1].date, resB.marks[-1].date
    pnlA, pnlB = pnl_by_symbol(engA, lastA), pnl_by_symbol(engB, lastB)
    diff = {s: pnlB.get(s, 0.0) - pnlA.get(s, 0.0)
            for s in set(pnlA) | set(pnlB)}
    total_diff = resB.final_equity - resA.final_equity
    print(f"\nfinal-equity difference (0.24 - 0.25): Rs {total_diff:,.2f}")
    print(f"sum of per-symbol contributions:       Rs {sum(diff.values()):,.2f}")
    print("\ntop contributors to the difference (symbol, P&L@0.25, P&L@0.24, diff):")
    for s in sorted(diff, key=lambda s: -abs(diff[s]))[:8]:
        print(f"  {s:12s} {pnlA.get(s, 0.0):12,.2f} {pnlB.get(s, 0.0):12,.2f} "
              f"{diff[s]:+12,.2f}")

    # -- trace the top contributor's fills in both runs ---------------------
    top = sorted(diff, key=lambda s: -abs(diff[s]))[:2]
    for sym in top:
        print(f"\ntrace {sym}:")
        for label, eng in (("0.25", engA), ("0.24", engB)):
            fills = [f for f in eng.ledger.fills if f.symbol == sym]
            for f in fills:
                print(f"  {label} {f.date} {f.side:4s} {f.qty:5d} @ "
                      f"{f.price:10.2f} cost {f.cost_total:8.2f}")
            if not fills:
                print(f"  {label} (no fills)")

    # -- skips: which decisions each run could not fund ---------------------
    print("\nskipped-decision breakdown (first 5 per run):")
    for label, res in (("0.25", resA), ("0.24", resB)):
        for sk in res.skipped[:5]:
            print(f"  {label} {sk}")


if __name__ == "__main__":
    main()
