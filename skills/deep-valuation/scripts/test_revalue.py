"""复核情景只改变指定环节，未覆盖的公司不得混入配对统计。"""
from datetime import date
import json
import unittest

from initial import business, distribution
from revalue import ROOT, RATES, holding_review, multiple, price, run, summarize_holds


class HoldingReviewTest(unittest.TestCase):
    def test_archived_inputs_do_not_enter_current_prices_or_positions(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'valuation').mkdir()
            path = root / 'valuation' / 'reassessment.json'
            for paused in (False, True):
                path.write_text(json.dumps({'strategy': 'retired', 'pricing_paused': paused}))
                for compute in (run, holding_review):
                    with self.assertRaisesRegex(ValueError, '长期价值'):
                        compute(root)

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


class InitialValuationTest(unittest.TestCase):
    def test_drivers_and_no_recovery(self):
        # 同为 100 万吨，矿端按税前毛利，钢构按税后单吨贡献，不能再扣一次税。
        mine = dict(driver="mine", claim=.75, loss=1.)
        self.assertEqual(business(mine, [100, 600, 400, 1]), (6., .75))
        self.assertEqual(business(mine, [100, 600, 400, 1], tonne_cost=150), (6., -.5))
        self.assertEqual(business(dict(driver="tonne"), [100, 4000, 150, .1]), (40., 1.6))
        gross = dict(driver="gross", claim=.75, loss=1.)
        self.assertEqual(business(gross, [[8, .5], [4, .25], 3]), (12., 1.5))
        data = dict(end='2029-12-14', days=365.25, buy=.0003, sell=.0008, tax=0)
        cfg = dict(as_of='2026-12-14', cost=.08)
        empty = dict(pay={}, terminal=0.)
        self.assertEqual(price(data, cfg, empty, levels_only=True), [0.] * 4)

    def test_initial_cash_and_prices(self):
        for src in (ROOT/'reports').glob('??????-*/valuation/reassessment.json'):
            cfg = json.loads(src.read_text())
            if 'initial' not in cfg:
                continue
            d = src.parents[1]
            with self.subTest(company=d.name):
                m = cfg['initial']
                v = run(d)
                if cfg.get('pricing_paused'):
                    self.assertNotIn('prices', v)
                    self.assertTrue(v['pricing_paused'])
                    self.assertEqual(holding_review(d)['trials'], {})
                    v = v['diagnostic']
                # 先给每条路径单独计价，转股及库存股会让期末分母不同。
                self.assertAlmostEqual(v['terminal'],
                    sum(p['w'] * p['equity']/p['shares'] for p in v['paths']))
                for case, path in zip(m['cases'], v['paths'], strict=True):
                    n = m['shares'] + m.get('grant', 0.)
                    for year in path['ledger']:
                        n += year['issued']
                        self.assertAlmostEqual(year['shares'], n)
                        self.assertAlmostEqual(year['available'], year['profit']
                            - m.get('perpetual', 0.) - year['fixed'] - year['working'])
                        self.assertAlmostEqual(year['balance'], year['opening']
                            + year['available'] + year['financing'] - year['paid'])
                    self.assertAlmostEqual(path['shares'], n)
                    if 'convertible' in m:
                        last = path['ledger'][-1]
                        self.assertEqual(last['issued'] > 0, case['convert'])
                        self.assertEqual(last['financing'] > 0, case['convert'])
                # 从原始时点及费率手算三条线，验证不随当前报价移动。
                fees = m['fees']
                start = date.fromisoformat(m['date'])
                def pv(dt, rate):
                    years = (date.fromisoformat(dt) - start).days/m['days']
                    return (1+rate)**(-years)
                for i, rate in enumerate(RATES):
                    receipts = sum(x*pv(dt, rate) for dt,x in v['pay'].items())*(1-fees['tax'])
                    receipts += v['terminal']*pv(m['end'], rate)*(1-fees['sell'])
                    factor = (1+fees['buy']) if not i else (1-fees['sell'])
                    self.assertAlmostEqual(receipts, v['prices'][i]*factor)
                for ratio in (.99, 1.01):
                    scenario = dict(cfg, quote=v['prices'][0]*ratio)
                    out = price(v['inputs'], scenario, distribution(m))
                    self.assertEqual(out['prices'], v['prices'])
                    self.assertEqual(out['irr'] > .18, ratio < 1)

    def test_paused_outside_trigger_counts(self):
        item = dict(as_of='2026-12-14', quote_time='收盘')
        paused = dict(item, pricing_paused=True, trials={})
        active = dict(item, trials=dict(current=dict(at_4=True, at_2=True)))
        self.assertEqual(summarize_holds({'a':paused})['summary'], {})
        grouped = summarize_holds({'a':paused, 'b':active})
        self.assertEqual(grouped['summary']['current']['n'], 1)
        self.assertEqual(grouped['summary']['current']['at_2']['current'], 1)


if __name__ == '__main__':
    unittest.main()
