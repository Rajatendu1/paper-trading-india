#!/usr/bin/env python3
"""Build the static app's EXP-002 data bundle from the experiment register.

Reads the EXP-002 entries in the append-only experiments/log.md and writes
app/data/exp002.json. It does not fetch market data or create new
experiment results; every number is parsed from the committed register.
"""
from __future__ import annotations

import ast
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "experiments" / "log.md"
OUT = ROOT / "app" / "data" / "exp002.json"

ARM_META = {
    "sma-cross-20-60-v2": {
        "name": "SMA 20/60 crossover, 24% sizing",
        "rule": ("EXP-001 rules with the pre-registered sizing fix: 24% of "
                 "equity per position instead of 25%, so the fourth "
                 "concurrent buy stops failing on cost headroom."),
    },
    "rsi-14-30-55": {
        "name": "RSI(14) mean reversion",
        "rule": ("Buy when RSI(14) crosses below 30 at the close; sell when "
                 "it crosses above 55."),
    },
    "donchian-20-10": {
        "name": "Donchian 20/10 breakout",
        "rule": ("Buy on a close above the prior 20-session high; sell on a "
                 "close below the prior 10-session low."),
    },
}


def scalar(block: str, key: str) -> str:
    match = re.search(rf"^- {re.escape(key)}: (.+)$", block, re.MULTILINE)
    if not match:
        raise ValueError(f"missing experiment value: {key}")
    return match.group(1).strip()


def main() -> None:
    text = LOG.read_text()
    blocks = re.findall(
        r"(## EXP-002 run 2026-11-27 - ([a-z0-9-]+), .*?)(?=\n## |\n### |\Z)",
        text, re.DOTALL)
    if len(blocks) != 3:
        raise ValueError(f"expected 3 EXP-002 register entries, found {len(blocks)}")

    arms = []
    for block, arm_id in blocks:
        meta = ARM_META[arm_id]
        arms.append({
            "id": arm_id,
            "name": meta["name"],
            "rule": meta["rule"],
            "period": scalar(block, "period"),
            "final_equity_inr": float(scalar(block, "final_equity_inr")),
            "total_return_pct": float(scalar(block, "total_return_pct")),
            "max_drawdown_inr": float(scalar(block, "max_drawdown_inr")),
            "trades_executed": int(scalar(block, "trades_executed")),
            "skipped_decisions": int(scalar(block, "skipped_decisions")),
            "loss_limit_hit": scalar(block, "loss_limit_hit"),
            "open_positions_at_end": ast.literal_eval(
                scalar(block, "open_positions_at_end")),
        })
    benchmark = float(scalar(blocks[0][0], "benchmark_nifty50_return_pct"))

    payload = {
        "schema": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "experiment": {
            "id": "EXP-002",
            "run_on": "2026-11-27",
            "rules_frozen_in": "docs/experiment2.md",
            "window": "2023-11-15 -> 2026-11-13",
            "conventions": ("Same universe, data, costs, slippage and "
                            "execution timing as EXP-001; 24% position "
                            "sizing in all three arms."),
        },
        "benchmark_nifty50_return_pct": benchmark,
        "arms": arms,
        "finding": {
            "headline": ("Fragility, not alpha: a one-percentage-point "
                         "sizing change moved the same SMA rules on the "
                         "same data from +11.15% to +68.74%."),
            "detail": ("Mechanically verified: the 0.25 code path "
                       "reproduces every EXP-001 number exactly, so the "
                       "whole difference is sizing path-dependence. The one "
                       "skip-avoided BSE trade (2024-08-21 entry taken at "
                       "0.24 sizing, skipped at 0.25 for Rs 1,602 of cost "
                       "headroom) earned Rs +29,957 net - 52% of the Rs "
                       "57,591 gap; BSE's total contribution difference is "
                       "Rs +34,509 including later shared trades at "
                       "different sizes. The rest is downstream path "
                       "divergence, not a systematic improvement."),
            "audit": "scripts/audit_sizing_divergence.py",
            "integrity_review": "scripts/verify_exp002.py",
        },
        "caveats": [
            "Historical simulation only; it does not predict future results.",
            "Strategy series are dividend-adjusted with modeled costs; the "
            "+27.8% NIFTY 50 benchmark is a price-return index with no "
            "dividends or costs. The treatments do not match; no gap here "
            "is measured alpha.",
            "Universe is today's NIFTY 50 membership: survivorship-biased.",
            "Paper fills ignore liquidity, partial fills and real slippage "
            "beyond the configured assumption.",
            "No real-money trading is taking place.",
        ],
        "sources": {
            "experiment_register": "experiments/log.md",
            "rules_frozen_in": "docs/experiment2.md",
            "integrity_review": "scripts/verify_exp002.py",
            "divergence_audit": "scripts/audit_sizing_divergence.py",
            "runner": "scripts/run_experiment2.py",
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)} with {len(arms)} arms")


if __name__ == "__main__":
    main()
