import unittest
from datetime import date, timedelta
from compare import compare, trigger


def candidate(group, sign):
    weekly = {str(date(2026, 12, 11)-timedelta(weeks=i)): sign*.01*(-1)**i for i in range(104)}
    return dict(groups=[group], price=90, buy=100, valid=True, grade="B", weight=0.,
                irr=.21, factor=1.6, loss={"需求":.2}, weekly=weekly)


def inputs():
    assets = {c: candidate(c, s) for c, s in zip("XYZ", [1, 1, -1])}
    assets["X"]["weight"] = .15
    return dict(as_of="2026-12-12", end="2029-11-07", assets=assets, budget=.1,
                cash_factor=1.03, plans={"同向":{"Y":.1}, "反向":{"Z":.1}})


class Comparison(unittest.TestCase):
    def test_generate(self):
        d = inputs()
        del d["plans"]
        d["assets"]["X"]["valid"] = False
        d["assets"]["Y"]["weight"] = .15
        d["assets"]["Z"]["weight"] = .15
        result = compare(**d)
        self.assertEqual(result["review_first"], ["两家 Y Z"])
        self.assertEqual(len(result["excluded"]), 3)
        d["assets"]["Z"]["grade"] = "D"
        self.assertFalse(compare(**d)["eligible"])

    def test_no_roundtrip(self):
        d = inputs()
        d["sell"] = dict(code="X", hold_factor=1.02, signal=dict(
            price=130, reference=120, strict=130, holding_irr=.02, reviewed=True))
        d["plans"] = {"转回":{"X":.1}}
        self.assertFalse(compare(**d)["eligible"])

    def test_priority(self):
        d = inputs()
        d["assets"]["Z"]["price"] = 100.001
        z = compare(**d)
        self.assertEqual([p["plan"] for p in z["eligible"]], ["同向"])
        self.assertAlmostEqual(z["eligible"][0]["correlation"], 1)
        self.assertIn("反向", z["excluded"])

    def test_risk(self):
        d = inputs()
        first, second = compare(**d)["eligible"]
        self.assertAlmostEqual(first["correlation"], -1)
        self.assertLess(first["risk"]["volatility"], second["risk"]["volatility"])
        d["assets"]["Z"]["loss"]["需求"] = .6
        self.assertEqual(compare(**d)["eligible"][0]["plan"], "同向")

    def test_caps(self):
        d = inputs()
        d["assets"]["W"] = dict(candidate("X", 1), weight=.2)
        d["assets"]["Y"]["groups"] = ["X", "Y"]
        d["plans"]["增持"] = {"X":.1}
        z = compare(**d)
        self.assertIn("公司上限", z["excluded"]["增持"][0])
        self.assertIn("共同风险", z["excluded"]["同向"][0])

    def test_missing_history(self):
        d = inputs()
        del d["assets"]["Y"]["weekly"]
        z = compare(**d)
        self.assertEqual(z["common_weeks"], 0)
        self.assertIsNone(z["eligible"][0]["correlation"])
        self.assertIsNone(z["eligible"][1]["risk"]["volatility"])

    def test_unresolved_continuation(self):
        for alt in (None, .020001, .08):
            self.assertIn("待核实", trigger(131, 120, 130, -.03, True, alt))
        self.assertIn("待核实", trigger(131, 120, 130, .021, True, .01))
        self.assertIn("待核实", trigger(131, 120, 130, .01, False, .02))
        self.assertIn("待核实", trigger(131, 120, 130, None, True, .02))
        self.assertIn("参考线", trigger(129.999, 120, 130, .02, True, .02))
        with self.assertRaises(ValueError):
            trigger(131, 120, 130, -.03, True, False)

    def test_sale(self):
        self.assertIn("参考线", trigger(120,120,130,.04,True))
        self.assertIn("待核实", trigger(130,120,130,.02,False))
        d = inputs()
        d["sell"] = dict(code="X", hold_factor=1.02, signal=dict(price=130, reference=120, strict=130,
                                                       holding_irr=.02, reviewed=True, continuation_irr=.02))
        for a in d["assets"].values():
            a["valid"] = False
        z = compare(**d)
        self.assertFalse(z["eligible"])
        self.assertIn("严格线复核成立", z["trigger"])
        self.assertAlmostEqual(z["cash_vs_hold"], .001)
        self.assertAlmostEqual(z["hold_risk"]["worst"], .05)
        self.assertAlmostEqual(z["cash_risk"]["worst"], .03)

    def test_advantage(self):
        d = inputs()
        d["sell"] = dict(code="X", hold_factor=1.04, signal=dict(price=120, reference=120, strict=130,
                                                       holding_irr=.04, reviewed=True))
        d["assets"]["Z"]["factor"] = 1.04
        self.assertEqual(compare(**d)["review_first"], ["同向"])
        d["sell"]["signal"].update(price=130, holding_irr=.02)
        self.assertEqual(compare(**d)["review_first"], ["同向"])
        d["sell"]["signal"].update(continuation_irr=.02)
        self.assertEqual(compare(**d)["review_first"], ["反向", "同向"])
        d["assets"]["Z"]["factor"] = 1.03
        self.assertEqual(compare(**d)["review_first"], ["同向"])

    def test_split_and_stale(self):
        d = inputs()
        d["plans"] = {"分配":{"Y":.05, "Z":.05}}
        self.assertIsNone(compare(**d)["eligible"][0]["correlation"])
        d.update(as_of="2029-01-01")
        self.assertEqual(compare(**d)["common_weeks"], 0)
        d["assets"]["Y"]["irr"] = .1799
        self.assertFalse(compare(**d)["eligible"])

    def test_missing_stress_and_unequal_budget(self):
        d = inputs()
        d["assets"]["Y"]["loss"] = {}
        with self.assertRaises(ValueError):
            compare(**d)
        d = inputs()
        d["plans"]["两家"] = {"Y":.1, "Z":.1}
        with self.assertRaises(ValueError):
            compare(**d)


if __name__ == "__main__":
    unittest.main()
