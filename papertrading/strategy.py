"""Strategy rules specified before any run.

Rules are fixed in docs/experiment.md BEFORE any run that reports them.
Changing a rule after seeing results and presenting the change as the
original plan is exactly the dishonesty the append-only experiment log
(experiments/log.md) exists to prevent: every run and every rule change is
recorded there with its result, good or bad.

EXP-001 rule (swing SMA crossover):
- Compute SMA(fast) and SMA(slow) of daily closes for one symbol.
- When SMA(fast) crosses ABOVE SMA(slow) at day D's close -> buy decision
  recorded on D (executes at D+1's open per engine rules).
- When SMA(fast) crosses BELOW SMA(slow) at day D's close -> sell decision
  for the full position, recorded on D.
- No pyramiding: at most one open buy per symbol at a time.
"""
from __future__ import annotations

from .data import Bar

RULE_NAME = "sma-cross-20-60"


def sma(closes: list[float], n: int) -> list[float | None]:
    """Simple moving average; None until n samples exist."""
    out: list[float | None] = []
    run = 0.0
    for i, c in enumerate(closes):
        run += c
        if i >= n:
            run -= closes[i - n]
        out.append(run / n if i >= n - 1 else None)
    return out


def generate_signals(bars: list[Bar], fast: int = 20, slow: int = 60
                     ) -> list[tuple[str, str]]:
    """Crossover signals from one symbol's bars.

    Returns [(date, "buy"|"sell"), ...] ordered by date. The decision is
    recorded on the signal date; the engine executes it at the next open.
    """
    if fast >= slow:
        raise ValueError("fast window must be shorter than slow window")
    bars = sorted(bars, key=lambda b: b.date)
    closes = [b.close for b in bars]
    f, s = sma(closes, fast), sma(closes, slow)

    signals: list[tuple[str, str]] = []
    prev_diff: float | None = None
    for b, fv, sv in zip(bars, f, s):
        if fv is None or sv is None:
            continue
        diff = fv - sv
        if prev_diff is not None:
            if prev_diff <= 0 < diff:
                signals.append((b.date, "buy"))
            elif prev_diff >= 0 > diff:
                signals.append((b.date, "sell"))
        prev_diff = diff
    # flatten alternating duplicates defensively (crossovers already
    # alternate, but never emit buy,buy in a row)
    out: list[tuple[str, str]] = []
    for d, side in signals:
        if out and out[-1][1] == side:
            continue
        out.append((d, side))
    return out


RULE_NAME_RSI = "rsi-14-30-55"
RULE_NAME_DONCHIAN = "donchian-20-10"


def rsi(closes: list[float], n: int = 14) -> list[float | None]:
    """RSI with Wilder's smoothing; None until n price changes exist."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains, losses = 0.0, 0.0
    for i in range(1, n + 1):
        ch = closes[i] - closes[i - 1]
        if ch > 0:
            gains += ch
        else:
            losses -= ch
    avg_gain, avg_loss = gains / n, losses / n

    def value(ag: float, al: float) -> float:
        if al == 0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + ag / al)

    out[n] = value(avg_gain, avg_loss)
    for i in range(n + 1, len(closes)):
        ch = closes[i] - closes[i - 1]
        g, l = (ch, 0.0) if ch > 0 else (0.0, -ch)
        avg_gain = (avg_gain * (n - 1) + g) / n
        avg_loss = (avg_loss * (n - 1) + l) / n
        out[i] = value(avg_gain, avg_loss)
    return out


def _flatten(signals: list[tuple[str, str]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for d, side in signals:
        if out and out[-1][1] == side:
            continue
        out.append((d, side))
    return out


def generate_signals_rsi(bars: list[Bar], period: int = 14,
                         oversold: float = 30.0, exit_level: float = 55.0
                         ) -> list[tuple[str, str]]:
    """Mean-reversion signals: buy on RSI cross below `oversold`, sell on
    cross above `exit_level`. Decision recorded on the signal date."""
    if oversold >= exit_level:
        raise ValueError("oversold must be below exit level")
    bars = sorted(bars, key=lambda b: b.date)
    vals = rsi([b.close for b in bars], period)
    signals: list[tuple[str, str]] = []
    for i in range(1, len(bars)):
        cur, prev = vals[i], vals[i - 1]
        if cur is None or prev is None:
            continue
        if prev >= oversold > cur:
            signals.append((bars[i].date, "buy"))
        elif prev <= exit_level < cur:
            signals.append((bars[i].date, "sell"))
    return _flatten(signals)


def generate_signals_donchian(bars: list[Bar], entry: int = 20,
                              exit_: int = 10) -> list[tuple[str, str]]:
    """Breakout signals: buy on close above the prior `entry`-session high,
    sell on close below the prior `exit_`-session low (both excluding the
    signal day)."""
    if exit_ >= entry:
        raise ValueError("exit window must be shorter than entry window")
    bars = sorted(bars, key=lambda b: b.date)
    closes = [b.close for b in bars]
    signals: list[tuple[str, str]] = []
    for i in range(entry, len(bars)):
        if closes[i] > max(closes[i - entry:i]):
            signals.append((bars[i].date, "buy"))
        elif i >= exit_ and closes[i] < min(closes[i - exit_:i]):
            signals.append((bars[i].date, "sell"))
    return _flatten(signals)
