"""虚构经营路径，检验短期定价与批量复算的边界。"""
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from revalue import holding_review, run, summarize_holds
from turnaround import evaluate_turnaround, screen_gap


def sample(**changes):
    defaults = dict(strategy="turnaround", grade="C", event="confirmed", reviewed=True,
                    origin="2026-12-14", as_of="2026-12-14", next_review="2027-04-30",
                    end="2027-12-14", quote=10, shares_yi=10, cost=.09,
                    buy_fee=.0003, sell_fee=.0008, dividend_tax=.10,
                    paths=[
                        dict(state="upside", weight=.2, shares_yi=10, earnings_yi=12, pe=14,
                             extra_yi=2, owner_yi=155, dividends=[["2027-06-30",.3]]),
                        dict(state="normal", weight=.4, shares_yi=10, earnings_yi=10, pe=12,
                             extra_yi=0, owner_yi=125, dividends=[["2027-06-30",.2]]),
                        dict(state="delay", weight=.3, shares_yi=11, exit_yi=88,
                             owner_yi=99, dividends=[]),
                        dict(state="failure", weight=.1, shares_yi=12, exit_yi=24,
                             owner_yi=24, dividends=[])])
    return dict(defaults, **changes)


class TestTurnaround(unittest.TestCase):
    def test_share_first_and_all_cashflow_identities(self):
        out = evaluate_turnaround(sample())
        self.assertAlmostEqual(out["equity"],113.1)
        self.assertAlmostEqual(out["owner_terminal"],11)
        self.assertAlmostEqual(out["terminal"],10.8)
        self.assertAlmostEqual(out["loss_weight"],.4)
        self.assertAlmostEqual(out["pay"]["2027-06-30"],.14)
        h = 365/365.25
        d = (date(2027,6,30)-date(2026,12,14)).days/365.25
        self.assertAlmostEqual(out["value"], .14/1.09**d + 11/1.09**h)
        def pv(r):
            return .126/(1+r)**d + 10.8*.9992/(1+r)**h
        self.assertAlmostEqual(out["net_return"],pv(0)/10.003-1)
        self.assertAlmostEqual(pv(out["irr"]),10.003)
        self.assertAlmostEqual(pv(out["hold"]),9.992)
        for i, rate in enumerate((.18,.04,.02)):
            self.assertAlmostEqual(out["prices"][i]*(1.0003 if i==0 else .9992),pv(rate))
            self.assertAlmostEqual(out["caps"][i],10*out["prices"][i])
        self.assertAlmostEqual(out["need"][1][0],out["terminal"])
        self.assertLess(out["cases"][-1]["net_return"][1],-.7)

    def test_only_market_changes(self):
        orig=evaluate_turnaround(sample())
        cfg=sample()
        cfg["paths"][0]["pe"]=10
        new=evaluate_turnaround(cfg)
        self.assertEqual(orig["value"],new["value"])
        self.assertLess(new["prices"][0], orig["prices"][0])
        self.assertEqual(orig["prices"], evaluate_turnaround(sample(quote=6))["prices"])
        self.assertEqual(orig["prices"], evaluate_turnaround(sample(cost=.12))["prices"])
        self.assertIsNone(evaluate_turnaround(sample(cost=None))["value"])
        del cfg["paths"][1]["owner_yi"]
        self.assertIsNone(evaluate_turnaround(cfg)["value"])
        self.assertLess(evaluate_turnaround(sample(dividend_tax=.20))["prices"][0],orig["prices"][0])

    def test_no_repricing_assumption_for_screen(self):
        cfg=sample()
        for path in cfg["paths"]:
            del path["weight"]
        result=screen_gap(cfg)
        self.assertNotIn("prices",result)
        self.assertNotIn("required_earnings_yi",result["gaps"][2]["target"])
        need=result["gaps"][0]
        self.assertGreater(need["target"]["required_earnings_yi"],need["market"]["required_earnings_yi"])
        self.assertIsNone(screen_gap(dict(cfg,cost=None))["gaps"][0]["market"])
        # 同一条假设的初筛缺口与正式模型中该条权重 100% 时一致。
        for path in cfg["paths"]:
            path["weight"]=int(path["state"]=="upside")
        out=evaluate_turnaround(cfg)
        self.assertAlmostEqual(need["target"]["required_equity_yi"],out["need"][0][0]*10)
        self.assertAlmostEqual(need["market"]["required_earnings_yi"],(out["implied"][0]*10-2)/14)

    def test_screen_can_solve_the_multiple_without_assuming_one(self):
        cfg = sample()
        p = cfg["paths"][0]
        del p["pe"]
        result = screen_gap(cfg)["gaps"]
        gap = result[0]["target"]
        self.assertAlmostEqual(gap["required_pe"], (gap["required_equity_yi"]-2)/12)
        self.assertNotIn("headroom_yi", gap)
        self.assertNotIn("required_earnings_yi", gap)
        self.assertLess(result[0]["market"]["required_pe"], gap["required_pe"])
        self.assertNotIn("required_pe",result[2]["target"])
        with self.assertRaises(ValueError):
            evaluate_turnaround(cfg)
        p["pe"] = gap["required_pe"]
        fixed = screen_gap(cfg)["gaps"][0]["target"]
        self.assertAlmostEqual(fixed["headroom_yi"],0.)
        self.assertAlmostEqual(fixed["required_earnings_yi"],12.)
        self.assertLess(screen_gap(dict(cfg,quote=11))["gaps"][0]["target"]["headroom_yi"],0.)
        p["shares_yi"] *= 1.1
        self.assertGreater(screen_gap(cfg)["gaps"][0]["target"]["required_pe"],p["pe"])

    def test_price_linked_multiple_cancels_the_entry_price(self):
        cfg=sample()
        p=cfg["paths"][0]
        p.update(extra_yi=0,dividends=[])
        growth, required = [], []
        for quote in (8.,16.):
            p["pe"] = quote*cfg["shares_yi"]/10
            gap=screen_gap(dict(cfg,quote=quote))["gaps"][0]["target"]
            growth.append(gap["required_earnings_yi"])
            required.append(gap["required_pe"])
        self.assertAlmostEqual(growth[0],growth[1])
        self.assertAlmostEqual(required[0]*2,required[1])
        for changes in (dict(extra_yi=None), dict(pe=None), dict(earnings_yi=0)):
            with self.assertRaises(ValueError):
                screen_gap(dict(cfg,paths=[dict(p,**changes)]))
        p.update(extra_yi=2000.)
        self.assertEqual(screen_gap(cfg)["gaps"][0]["target"]["required_pe"],0.)

    def test_date_lock_and_failure(self):
        for changes in (dict(as_of="2027-04-30"),dict(as_of="2027-12-14"),
                        dict(grade="D"),dict(pricing_paused=True),
                        dict(event="realized"),dict(event="invalidated")):
            out=evaluate_turnaround(sample(**changes))
            self.assertTrue(out["pricing_paused"])
            self.assertNotIn("prices",out)
        for changes in (dict(end="2027-12-15"),dict(as_of="2026-12-13"),
                        dict(next_review="2028-04-01"),dict(as_of="2027-06-30",next_review="2027-08-01"),
                        dict(reviewed="false"),dict(grade=None),dict(dividend_tax=None),dict(quote=True)):
            with self.assertRaises(ValueError):
                evaluate_turnaround(sample(**changes))
        late=evaluate_turnaround(sample(as_of="2027-04-29"))
        self.assertLess(late["horizon_target"],.12)
        self.assertEqual(late["end"], "2027-12-14")

    def test_ranges_and_zeros(self):
        for changes in (dict(weight=-.2),dict(weight=.21),dict(state="normal"),dict(shares_yi=0),
                        dict(pe=0),dict(exit_yi=10),dict(earnings_yi=-1),dict(dividends=None),
                        dict(owner_yi=float('nan'))):
            cfg=sample()
            cfg["paths"][0].update(changes)
            with self.assertRaises(ValueError):
                evaluate_turnaround(cfg)
        cfg=sample()
        cfg["paths"]=[dict(state=p["state"],shares_yi=10,weight=p["weight"],
                           exit_yi=0,dividends=[]) for p in cfg["paths"]]
        self.assertTrue(evaluate_turnaround(cfg)["pricing_paused"])
        cfg["paths"][0]["exit_yi"]=100
        # 名义平价仍承担双边费用。
        self.assertAlmostEqual(evaluate_turnaround(cfg)["loss_weight"],1.)
        cfg["paths"][0]["exit_yi"]=101
        self.assertAlmostEqual(evaluate_turnaround(cfg)["loss_weight"],.8)

    def test_rate_outside_legacy_range_and_leap_day(self):
        early=sample(quote=4,as_of="2027-11-14",next_review="2027-12-14")
        for p in early["paths"]:
            p["dividends"]=[]
        out=evaluate_turnaround(early)
        self.assertGreater(out["irr"],5)
        self.assertAlmostEqual((1+out["irr"])**(30/365.25),10.8*.9992/(4*1.0003))
        low=evaluate_turnaround(dict(early,quote=22))
        self.assertLess(low["irr"],-.95)
        leap=dict(early,origin="2028-02-29",as_of="2028-02-29",
                  next_review="2028-05-01",end="2029-02-28")
        self.assertIn("prices",evaluate_turnaround(leap))

    def test_break_even_after_fees_and_stale_screen(self):
        cfg=sample(quote=8.64)
        for p in cfg["paths"]:
            for key in ("earnings_yi","pe","extra_yi"):
                p.pop(key,None)
            p.update(exit_yi=80.1,shares_yi=10,dividends=[["2027-06-30",.71]])
        self.assertEqual(evaluate_turnaround(cfg)["loss_weight"],0.)
        self.assertEqual(evaluate_turnaround(dict(cfg,quote=8.6400001))["loss_weight"],1.)
        with self.assertRaises(ValueError):
            screen_gap(dict(cfg,as_of=cfg["next_review"]))

    def test_one_day_extreme_return_does_not_erase_price(self):
        cfg=sample(as_of="2027-12-13",next_review="2027-12-14",quote=10.8)
        for p in cfg["paths"]:
            p["dividends"]=[]
        usual=evaluate_turnaround(cfg)
        with TemporaryDirectory() as temp:
            d=Path(temp)/"000001-样例"
            (d/"valuation").mkdir(parents=True)
            for q in (12, .1):
                (d/"valuation/reassessment.json").write_text(json.dumps(dict(cfg,quote=q)))
                other=run(d)
                self.assertIsNone(other["irr"])
                self.assertIn("annualization_warning",other)
                self.assertEqual(usual["value"],other["value"])
                self.assertEqual(usual["prices"],other["prices"])
                self.assertEqual(holding_review(d)["trials"]["current"]["at_2"],q==12)

    def test_change_of_strategy_does_not_inherit_old_price_or_status(self):
        cfg=sample(event="pending",quote=4)
        for key in ("initial","revision"):
            with self.assertRaises(ValueError):
                evaluate_turnaround({**cfg,key:{}})
        with TemporaryDirectory() as temp:
            d=Path(temp)/"000001-示例"
            folder=d/"valuation"
            folder.mkdir(parents=True)
            (folder/"inputs.json").write_text(json.dumps({"market":{"time":"旧策略行情"}}))
            (folder/"reassessment.json").write_text(json.dumps(cfg))
            result=run(d)
            self.assertGreater(result["prices"][0],cfg["quote"])
            self.assertIn("买点未启用",result["entry_restriction"])
            self.assertIsNone(holding_review(d)["quote_time"])

    def test_distinct_review_scope(self):
        with TemporaryDirectory() as temp:
            d=Path(temp)/"000001-示例"
            folder=d/"valuation"
            folder.mkdir(parents=True)
            path=folder/"reassessment.json"
            path.write_text(json.dumps(sample(reviewed=False)))
            self.assertIn("diagnostic",run(d))
            self.assertNotIn("prices",run(d))
            self.assertFalse(holding_review(d)["trials"])
            path.write_text(json.dumps(sample(quote=20)))
            row=holding_review(d)
            self.assertTrue(row["trials"]["current"]["at_2"])
            legacy=dict(as_of=row["as_of"],trials={})
            group=summarize_holds({"a":row,"b":legacy})["by_strategy"]
            self.assertEqual(group["turnaround"]["summary"]["current"]["n"],1)
            self.assertFalse(group["long_term"]["summary"])


if __name__ == "__main__":
    unittest.main()
