"""跨公司检验收益时点、现金勾稽与反向定价。"""
from copy import deepcopy
import json
import unittest

from renewal import bridge, cost_curve, franchise
from revalue import ROOT, run, price


class RenewalTest(unittest.TestCase):
    def test_zero_excess_return(self):
        for k in (.06,.09,.13):
            for g in (0.,.01,.035):
                for n in (1,4,9):
                    spec = [k*.75,k,g,n,None]
                    # 所有新增资本都只赚 k，首笔投入前每元原盈利只值 1/k。
                    self.assertAlmostEqual(franchise(spec,k),1/k)
                    self.assertAlmostEqual(franchise(spec,k,extend=3),1/k)

    def test_invest_before_cash(self):
        k,h,r,g = .08,.065,.18,.023
        # 第一年投入先付，次年仅赚资本成本，之后所有扩张的净现值都为零。
        expected = -h/r + (1+h)/k
        self.assertAlmostEqual(franchise([h,r,g,1,None],k),expected)
        self.assertAlmostEqual(franchise([h,r,g,1,.23],k,mature=True),expected)
        self.assertGreater(franchise([h,r,g,1,.23],k),expected)
        self.assertAlmostEqual(franchise([h,r,g,1,None],k,delay=1)*(1+k), expected)

    def test_paired_inputs(self):
        for src in (ROOT/'reports').glob('??????-*/valuation/reassessment.json'):
            cfg = json.loads(src.read_text())
            if 'revision' not in cfg:
                continue
            with self.subTest(name=src.parents[1].name):
                v = run(src.parents[1])
                model = cfg['revision']
                near,far = cost_curve(model['risk'])
                self.assertAlmostEqual(near,cfg['cost'])
                old = v['prior']
                for x in (old,v):
                    for row in bridge(x,x):
                        self.assertAlmostEqual(row['terminal'],x['terminal'])
                data = v['inputs']
                self.assertAlmostEqual(sum(p['w']*p['price'] for p in data['paths']),v['terminal'])
                for p in data['paths']:
                    self.assertAlmostEqual(p['k'],far)
                    self.assertAlmostEqual(p['equity'],p['pe']*p['profit']+p['assets'])
                    self.assertAlmostEqual(p['equity'],p['price']*p['ledger'][-1]['shares'])
                    for year in p['ledger']:
                        self.assertAlmostEqual(year['opening']+year['available']-year['paid']+
                            (0 if model['kind']=='parent' else year['interest']),year['balance'])
                        if model['kind']=='parent':
                            self.assertGreaterEqual(year['capital']+1e-7,year['minimum']*model['buffer'])
                            self.assertGreaterEqual(year['mid_cash'],0)
                for i, cut in enumerate(v['prices']):
                    for dp in (-.01,.01):
                        result = price(data,dict(cfg,quote=cut+dp),v)
                        self.assertEqual(result['prices'],v['prices'])
                        rate = result['hold'] if i else result['irr']
                        self.assertEqual(rate > (.18,.04,.02)[i],dp < 0)
                self.assertLess(v['higher_cost']['terminal'],v['terminal'])
                self.assertGreater(v['lower_cost']['terminal'],v['terminal'])
                self.assertEqual(v['higher_cost']['pay'],v['pay'])
                self.assertEqual(v['slower']['pay'],v['pay'])
                if 'impairment' in model:
                    stressed = v['failure']
                    self.assertAlmostEqual(stressed['shortfall'],
                                           stressed['issue_price']*stressed['extra_shares'])
                    self.assertLess(stressed['terminal'],v['terminal'])
                    self.assertEqual(stressed['pay'],model.get('fixed',{}))
                    amounts = model['impairment']
                    self.assertAlmostEqual(stressed['terminal'] *
                                           (stressed['old_shares']+stressed['extra_shares']),
                                           stressed['excess']+amounts['annual_free']/amounts['cost'])
                    if 'buyback' in model:
                        self.assertAlmostEqual(year['shares'],stressed['old_shares'])
                risk = deepcopy(model['risk'])
                risk['separated'] = 0
                self.assertLessEqual(cost_curve(risk)[1],far)
