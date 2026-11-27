import unittest

from papertrading.data import Bar
from papertrading.strategy import (generate_signals, generate_signals_donchian,
                                 generate_signals_rsi, rsi, sma)


def series(closes):
    return [Bar(f"2026-01-{i+1:02d}", c, c, c, c, 100)
            for i, c in enumerate(closes)]


class TestSMA(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(sma([1.0, 2.0, 3.0], 2), [None, 1.5, 2.5])

    def test_short_series_all_none(self):
        self.assertEqual(sma([1.0], 3), [None])


class TestSignals(unittest.TestCase):
    def test_cross_up_then_down(self):
        # fast crosses above slow, then back below
        closes = [10.0] * 6 + [10.0, 20.0, 20.0, 10.0, 10.0, 10.0]
        sigs = generate_signals(series(closes), fast=2, slow=3)
        sides = [s for _, s in sigs]
        self.assertEqual(sides, ["buy", "sell"])
        # buy recorded on the spike day (close 20), sell on the drop back
        self.assertEqual(closes[int(sigs[0][0][-2:]) - 1], 20.0)
        self.assertEqual(closes[int(sigs[1][0][-2:]) - 1], 10.0)

    def test_flat_series_no_signals(self):
        self.assertEqual(generate_signals(series([5.0] * 10), 2, 3), [])

    def test_no_duplicate_sides_in_a_row(self):
        closes = [10.0, 10.0, 10.0, 30.0, 10.0, 30.0, 10.0, 10.0]
        sigs = generate_signals(series(closes), fast=2, slow=3)
        sides = [s for _, s in sigs]
        self.assertEqual(sides, sorted(sides, reverse=True) if sides == [] else sides)
        for a, b in zip(sides, sides[1:]):
            self.assertNotEqual(a, b)

    def test_fast_must_be_shorter(self):
        with self.assertRaises(ValueError):
            generate_signals(series([1.0] * 5), fast=3, slow=2)


if __name__ == "__main__":
    unittest.main()


class RsiTests(unittest.TestCase):
    def test_all_gains_is_100(self):
        vals = rsi([float(i) for i in range(1, 40)], 14)
        self.assertEqual(vals[14], 100.0)
        self.assertEqual(vals[-1], 100.0)

    def test_all_losses_is_0(self):
        vals = rsi([float(100 - i) for i in range(40)], 14)
        self.assertEqual(vals[14], 0.0)
        self.assertEqual(vals[-1], 0.0)

    def test_equal_alternating_moves_stay_near_50(self):
        # Wilder smoothing of alternating +1/-1 moves does NOT converge to
        # exactly 50: it oscillates between the two fixed points ~48.15 and
        # ~51.85. Assert the bounded symmetric band instead.
        closes = [100.0]
        for i in range(60):
            closes.append(closes[-1] + (1.0 if i % 2 == 0 else -1.0))
        vals = rsi(closes, 14)
        self.assertTrue(47.0 < vals[-1] < 53.0)
        self.assertTrue(47.0 < vals[-2] < 53.0)
        self.assertNotEqual(vals[-1], vals[-2])

    def test_none_before_warmup(self):
        vals = rsi([float(i) for i in range(1, 20)], 14)
        self.assertTrue(all(v is None for v in vals[:14]))
        self.assertIsNotNone(vals[14])

    def test_rsi_signals_buy_then_sell(self):
        # strong run-up, sharp drop through 30, recovery through 55
        closes = [100.0] * 20
        closes += [c + 2.0 for c in range(20)]        # uptrend
        closes += [closes[-1] - 3.0 * i for i in range(1, 8)]   # crash
        closes += [closes[-1] + 3.0 * i for i in range(1, 12)]  # recovery
        import datetime
        bars = [Bar((datetime.date(2026, 1, 1) + datetime.timedelta(days=i)).isoformat(),
                    c, c, c, c, 1) for i, c in enumerate(closes)]
        sigs = generate_signals_rsi(bars)
        sides = [s for _, s in sigs]
        self.assertEqual(sides, ["buy", "sell"])


class DonchianTests(unittest.TestCase):
    def test_breakout_then_breakdown(self):
        closes = [100.0] * 20          # baseline fills entry window
        closes += [101.0]              # close above prior-20 high -> buy
        closes += [100.5] * 5
        closes += [90.0]               # below prior-10 low -> sell
        bars = [Bar(f"2026-02-{i + 1:02d}", c, c, c, c, 1)
                for i, c in enumerate(closes)]
        sigs = generate_signals_donchian(bars)
        self.assertEqual(sigs, [("2026-02-21", "buy"), ("2026-02-27", "sell")])

    def test_no_signal_inside_range(self):
        bars = [Bar(f"2026-03-{i + 1:02d}", 100.0, 100.0, 100.0, 100.0, 1)
                for i in range(30)]
        self.assertEqual(generate_signals_donchian(bars), [])

    def test_exit_window_must_be_shorter(self):
        with self.assertRaises(ValueError):
            generate_signals_donchian([], entry=10, exit_=20)


if __name__ == "__main__":
    unittest.main()
