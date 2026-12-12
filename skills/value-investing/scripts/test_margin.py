from unittest import TestCase, main

from margin import calculate


class MarginTests(TestCase):
    def check(self, **changes):
        data = dict(as_of="2024-01-01", end="2028-01-01", dividends=[], terminal=100, quote=60)
        return calculate(**{**data, **changes})

    def test_no_distribution(self):
        result = self.check(equity_cost=.09)
        self.assertAlmostEqual(result["current_value"], 100 / 1.09**4)
        limit = result["buy_limit"]
        self.assertAlmostEqual(limit["price"], 100 / 1.18**4)
        self.assertAlmostEqual(limit["discount_to_value"], 1 - (1.09/1.18)**4)
        self.assertEqual(limit["target"]["tolerable_decline"], 0)
        self.assertAlmostEqual(limit["breakeven"]["tolerable_decline"], 1 - 1/1.18**4)
        self.assertLess(result["quote"]["target"]["tolerable_decline"], 0)

    def test_costs_and_dates(self):
        r = self.check(dividends=[["2025-01-01", 5], ["2028-01-01", 3]],
                       dividend_tax=.2, sell_fee=.01, buy_fee=.003)
        self.assertIsNone(r["current_value"])
        self.assertIsNone(r["quote"]["discount_to_value"])
        self.assertAlmostEqual(r["buy_limit"]["price"],
                               (4/1.18**(366/365.25) + 101.4/1.18**4)/1.003)
        for point in (r["quote"], r["buy_limit"]):
            for name, rate in (("target", .18), ("breakeven", 0)):
                terminal = point[name]["minimum_terminal"]
                self.assertAlmostEqual(point["price"]*1.003,
                    4/(1+rate)**(366/365.25) + (2.4+terminal*.99)/(1+rate)**4)

    def test_target_cannot_move_value(self):
        r = self.check(equity_cost=.2)
        other = self.check(equity_cost=.2, target=.25, quote=15)
        self.assertEqual(r["current_value"], other["current_value"])
        self.assertLess(r["buy_limit"]["discount_to_value"], 0)
        self.assertGreater(r["buy_limit"]["price"], other["buy_limit"]["price"])

    def test_crossing_target_only_changes_quote_judgment(self):
        args = dict(equity_cost=.12, dividends=[["2025-01-01", 2]], buy_fee=.001, sell_fee=.001)
        limit = self.check(**args)["buy_limit"]["price"]
        below = self.check(quote=limit-.01, **args)
        above = self.check(quote=limit+.01, **args)
        self.assertEqual(below["current_value"], above["current_value"])
        self.assertEqual(below["buy_limit"], above["buy_limit"])
        self.assertGreater(below["quote"]["target"]["tolerable_decline"], 0)
        self.assertLess(above["quote"]["target"]["tolerable_decline"], 0)
        for result in (below, above):
            self.assertGreater(result["quote"]["breakeven"]["tolerable_decline"], 0)

    def test_distribution_covers_cost(self):
        r = self.check(dividends=[["2024-12-31", 100]])
        self.assertEqual(r["quote"]["target"]["tolerable_decline"], 1)
        r = self.check(dividends=[["2024-12-31", 100]], terminal=0)
        self.assertIsNone(r["quote"]["target"]["tolerable_decline"])

    def test_invalid_inputs(self):
        for data in (dict(terminal=float("nan")), dict(terminal=0), dict(sell_fee=1),
                     dict(quote=-1), dict(dividends={}), dict(target=-.1), dict(end="2024-01-01"),
                     dict(dividends=[["2024-01-01", 1]]), dict(dividends=[["2029-01-01", 1]])):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.check(**data)


if __name__ == "__main__":
    main()
