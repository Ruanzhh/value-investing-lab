"""复核情景只改变指定环节，未覆盖的公司不得混入配对统计。"""
import unittest

from revalue import multiple, price, summarize_holds


class HoldingReviewTest(unittest.TestCase):
    def test_same_day_different_prices(self):
        item = dict(as_of="2026-12-14", trials={"current":{"at_4":True, "at_2":False}})
        result = summarize_holds({"a":dict(item,quote_time="11:30"),
                                  "b":dict(item,quote_time="收盘"), "c":item})
        self.assertEqual(set(result["by_time"]), {"11:30","收盘","未标注"})
        for row in result["by_time"].values():
            self.assertEqual(row["summary"]["current"]["n"],1)

    def test_mature_return_only(self):
        spec = [11, 12, 24, 2.5, 6]
        income = 1
        for growth in (.12, .101, .082, .063, .044, .025):
            income *= 1 + growth
        discounted = income * 1.025 / 1.11**6
        expected = discounted * ((1 - .025/.24) / (.11-.025) - 1/.11)
        for fc in (.2, .95):
            self.assertAlmostEqual(multiple(spec, fc) - multiple(spec, fc, mature_at_cost=True),
                                   expected)
        # 成熟期没有增长投资时，变更其回报不应改变价格。
        spec[3] = 0
        self.assertEqual(multiple(spec, .5), multiple(spec, .5, mature_at_cost=True))

    def test_dates(self):
        data = dict(n=1, end='2027-12-14', days=365, buy=0, sell=0, tax=0)
        cash = dict(pay={}, terminal=118)
        cfg = dict(as_of='2026-12-14', quote=100, cost=.1)
        self.assertAlmostEqual(price(data,cfg,cash)['hold'], .18)
        self.assertLess(price(data,cfg,cash,'2026-12-13')['hold'], .18)
        trigger = dict(current=dict(at_4=True, at_2=False))
        rows = {'A':dict(trials=trigger), 'B':dict(trials=trigger,as_of=cfg['as_of'])}
        results = summarize_holds(rows)
        self.assertIsNone(results['as_of'])
        self.assertEqual(list(results['by_date']['2026-12-14']['companies']), ['B'])
        self.assertEqual(results['by_date']['2026-12-13']['summary']['current']['n'],1)

    def test_paired_crossings(self):
        both = dict(at_4=True, at_2=True)
        ref = dict(at_4=True, at_2=False)
        none = dict(at_4=False, at_2=False)
        rows = {'A': dict(trials=dict(current=both, independent=ref)),
                'B': dict(trials=dict(current=none, independent=both)),
                'C': dict(trials=dict(current=both))}
        stats = summarize_holds(rows)['summary']
        self.assertEqual(stats['current']['n'], 3)
        paired = stats['independent']
        self.assertEqual(paired['n'], 2)
        self.assertEqual(paired['at_2'], dict(current=1, trial=1,
                                              current_only=['A'], trial_only=['B']))
        self.assertEqual(paired['at_4']['current_only'], [])
        self.assertEqual(paired['at_4']['trial_only'], ['B'])


if __name__ == '__main__':
    unittest.main()
