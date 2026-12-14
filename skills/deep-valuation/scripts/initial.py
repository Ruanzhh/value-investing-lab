"""首估。先从实物经营与资金用途生成分支，再用同一持股者的逐日现金流定价。"""
from datetime import date, timedelta
from math import isclose

from renewal import franchise
from revalue import price, protection


def rates(risk, history=None, erp=None, sector=True):
    """短端使用近三年，期后使用五年。按显式先验收缩历史斜率。"""
    w = risk['weight'] if history is None else history
    premium = risk['erp'] if erp is None else erp

    def premium_for(window):
        r = risk[window]
        assert r['n'] > 2 and 0 < r['xy']**2 < r['xx']*r['yy'] and 0 <= w <= 1
        anchor = risk.get('sector', {}).get(window, 1.) if sector else 1.
        return ((1-w)*anchor+w*r['xy']/r['xx'])*premium

    forward = ((1+risk['long'])**30/(1+risk['near'])**3)**(1/27)-1
    return risk['near']+premium_for('recent'), forward+premium_for('cycle')


def business(m, row, margin=0, tonne_cost=0.):
    """矿业按吨毛差，制造按交付吨净利，其余按分部毛利减税前负担。"""
    if m['driver'] == 'tonne':
        volume, unit_price, unit_net, extra = row
        sales = volume*unit_price/10000
        return sales, volume*unit_net/10000 + extra + sales*margin
    if m['driver'] == 'mine':
        volume, unit_price, unit_cost, burden = row
        sales = volume*unit_price/10000
        pre = volume*(unit_price-unit_cost-tonne_cost)/10000 - burden
    else:
        assert m['driver'] == 'gross'
        *pairs, burden = row
        sales = sum(r for r, _ in pairs)
        pre = sum(r*g for r, g in pairs) - burden
    return sales, pre * (m['claim'] if pre > 0 else m['loss']) + sales*margin


def branch(m, case, end, k, *, margin=0., extra=0., delay=0., flat=False, outage=0.,
           duration=0, funding=None, convert=None, share_grant=None, fixed=True,
           working=0., haircut=0., norm=0., payout=None, cap=0., tonne_cost=0., defer=False, cancel=False,
           project=(0., 0., 0.)):
    n = m['shares']
    year_end = date(end.year, 12, 31)
    stub = (year_end-end).days/m['days']
    priority = m.get('perpetual', 0.)
    cb = m.get('convertible')
    grant = m.get('grant', 0.) if share_grant is None else share_grant
    if cancel:
        grant -= m['cancellation']['shares']
        outage += m['cancellation']['cash']
    policy = case['payout'] if payout is None else payout
    ref = case.get('external')
    earnings26 = m['nine'] + case['q4'] if not ref else ref[0]
    pool = m.get('fixed', {}) if fixed else {}
    special = sum(pool.values())*n
    pay = dict(pool)
    # 2026Q4 的现金桥只计相对三季末的变化。原债务继续计息。
    cash = earnings26-m['nine'] - priority/4 + case['q4_delta'] - special - m.get('repurchase', 0.) - outage
    budget = max(0., (earnings26-priority)*policy-special)
    prev = case['sales26']
    ledger = []
    start_n = n
    for i, row in enumerate(case['revenues'] if ref else case['drivers']):
        year = 2027+i
        if not i:
            n += grant
        opening = cash
        relief = 0. if defer else -m.get('repay', [0.]*3)[i]
        issue = 0.
        if cb and year == cb['year']:
            # 营业净利内已扣原债务成本。转股时按等额负债融资能力释放本金，
            # 或按未转股以新债续本金、补足超出票面的赎回差价。二者互斥。
            if (case['convert'] if convert is None else convert):
                strike = cb['strike'] - cb['adjust']*sum(pay.values())
                assert strike > 0
                issue = cb['face']/strike
                n += issue
                relief = cb['face']
            else:
                relief = -cb['face']*cb['premium']
        costs = m['borrow'] if funding is None else funding
        interest = opening * (m['yield'] if opening > 0 else costs)
        if ref:
            sales = row
            base = ref[i+1] - case.get('strip', [0.]*3)[i] + margin*sales
        else:
            sales, base = business(m, row, margin, tonne_cost)
        profit = base + interest
        common = profit - priority
        capital = case['net'][i] + extra + project[i]
        wc = case['reversal'][i] + max(0.,sales-prev)*(case['intensity']+working)
        prev = sales
        paid = budget
        dt = date(year, *m['dividend'])
        if dt.weekday() >= 5:
            dt -= timedelta(days=dt.weekday()-4)
        assert dt <= end and dt.isoformat() not in pay
        pay[dt.isoformat()] = paid/n
        budget = policy*max(0., common)
        fc = common-capital-wc
        cash += fc + relief - paid
        first_day = date(year, 1, 1)
        ratio = (dt-first_day).days/(date(year+1,1,1)-first_day).days
        low = min(opening, opening+min(relief, 0)+fc*ratio-paid, cash)
        ledger.append(dict(sales=sales, operating=base, profit=profit, common=common,
                           interest=interest, fixed=capital, working=wc, available=fc,
                           opening=opening, paid=paid, balance=cash, issued=issue,
                           financing=relief, low=low, shares=n))
    assert len(ledger) == 3 and all(v >= 0 for v in pay.values()) and n > 0 and (cancel or n >= start_n)
    # 已派分配在余额中扣除。末季余下的现金按年末折回，经营权不含增量账息。
    late = fc*(year_end-end).days/365
    residual = cash-late + late/(1+k)**stub
    annual = base - priority - case['upkeep'] - cap - case.get('one_time',0.)
    if 'life' in m:
        life = m['life']+duration
        # 矿山不开永续。前三年收敛至不再假设超额景气的可维持现金。
        normal = business(m, case['reset'], margin, tonne_cost)[1] - priority - case['upkeep'] - cap + norm
        flows = [annual+(normal-annual)*min(1., j/3) for j in range(1,life+1)]
        op = sum(v/(1+k)**t for t,v in enumerate(flows,1)) - m['net_close']/(1+k)**life
        prefund = 0.
    else:
        normal = annual + norm
        earnings = max(0., normal)
        op = earnings*franchise(case['tail'],k,flat=flat)
        prefund = 0. if flat else earnings*case['tail'][0]/case['tail'][1]
    op /= (1+k)**(stub+delay)
    equity = max(0.,op+residual-haircut)
    return dict(name=case['name'], pay=pay, ledger=ledger, profit26=earnings26,
                k=k, annual=annual, normal=normal, operating=op, prefund=prefund,
                assets=residual, shares=n, equity=equity, price=equity/n,
                eps=base/n, min_cash=min(min(r['low'] for r in ledger), cash-prefund))

def distribution(m, *, dk=0., history=None, erp=None, sector=True, move=0., up=0.,
                 weights=None, only=None, external=None, replace=None, **test):
    k, after = rates(m['risk'], history, erp, sector)
    cases = list(m['cases'])
    w = list(weights) if weights is not None else [s['weight'] for s in cases]
    w[0] += move
    w[1] -= move + up
    w[-1] += up
    if replace is not None:
        cases[1] = m[replace]
    if only is not None:
        cases, w = [cases[only]], [1.]
    if external is not None:
        cases, w = [m[external]], [1.]
    assert min(w) >= 0 and isclose(sum(w), 1.) and after+dk > 0
    end = date.fromisoformat(m['end'])
    rows = [dict(branch(m,s,end,after+dk,**test),w=p) for s,p in zip(cases,w,strict=True)]

    def mean(f):
        return sum(a['w']*f(a) for a in rows)

    dates = sorted({dt for a in rows for dt in a['pay']})
    pay = {dt:mean(lambda a: a['pay'].get(dt,0.)) for dt in dates}
    yearly = [{key:mean(lambda a:a['ledger'][i][key]) for key in rows[0]['ledger'][i]}
              for i in range(3)]
    return dict(terminal=mean(lambda a:a['price']), equity=mean(lambda a:a['equity']),
                profit26=mean(lambda a:a['profit26']), pay=pay, cost=k,
                yearly=yearly, paths=rows, eps=mean(lambda a:a['eps']),
                details=[[a['operating'],a['price'],a['equity']] for a in rows])


def first_valuation(cfg):
    m = cfg['initial']
    # 底稿为三季报衔接当年末季，再预测三个完整年度。避免把旧现金流滚到新时点。
    start, end = map(date.fromisoformat, (m['date'], m['end']))
    assert cfg['as_of'] == m['date'] and start.year == 2026 and start.month >= 10
    assert end.year == 2029 and m['shares'] > 0 and cfg['quote'] > 0
    assert len(m['cases']) == 3 and 0 <= m['fees']['tax'] < 1
    data = dict(end=m['end'], days=m['days'], n=m['shares'], **m['fees'])

    def measure(d, params=cfg):
        if not d['terminal'] and not sum(d['pay'].values()):
            return dict(value=0., prices=[0.]*3, hold=None, irr=None)
        return price(data, params, d)

    base = distribution(m)
    assert isclose(base['cost'],cfg['cost'])
    out = {**base, **measure(base)}
    out['inputs'] = dict(data, paths=base['paths'])
    out['protection'] = protection(out['inputs'],cfg,out)

    def trial(**options):
        t = distribution(m, **options)
        result = {**t, **measure(t,{**cfg,'cost':t['cost']})}
        result.pop('details')
        if not ('external' in options or 'only' in options):
            result.pop('paths')
        result.pop('yearly')
        return result

    tests = {'higher_cost':dict(dk=.01), 'lower_cost':dict(dk=-.01),
             'slower':dict(delay=1), 'both':dict(delay=1, dk=.01),
             'flat':dict(flat=True), 'shift':dict(move=.1), 'up':dict(up=.1),
             'history':dict(history=1), 'unit_beta':dict(history=0, sector=False),
             'normal_compression':dict(only=1, dk=.01),
             'weak':dict(only=0), 'strong':dict(only=2), 'middle':dict(only=1),
             'no_payout':dict(payout=0.), 'expensive_bank':dict(funding=m['borrow']+.02),
             **m.get('tests', {})}
    if 'life' in m:
        tests.pop('flat')  # 矿山按年限折现，不再测试永续经营。
    if 'sector' in m['risk']:
        tests.update(empirical=dict(sector=False), industry=dict(history=0.))
    for key, args in tests.items():
        out[key] = trial(**args)
    out['tax_sensitivity'] = price({**data, 'tax':.1}, cfg, base)

    # 用相同的概率和开支反推需要的税后净利率平移。路径截到零时不外推负股权。
    def roots(key, lo, hi):
        def prices_at(x):
            p = distribution(m, **{key:x})
            return price(data,{**cfg, 'cost':p['cost']},p,levels_only=True)
        lower,upper = prices_at(lo),prices_at(hi)
        result = []
        for index in range(4):
            target = cfg['quote']
            if min(lower[index],upper[index]) <= target <= max(lower[index],upper[index]):
                a,b = lo,hi
                for _ in range(36):
                    mid = (a+b)/2
                    if (prices_at(mid)[index]<target) == (lower[index]<target):
                        a = mid
                    else:
                        b = mid
                result.append((a+b)/2)
            else:
                result.append(None)
        return result

    out['switch'] = {key:roots(key, *rng) for key,rng in m['ranges'].items()}
    out['all_up'] = trial(up=m['cases'][1]['weight'])
    out['all_down'] = trial(move=m['cases'][1]['weight'])
    for key, leg in cfg.get('comparisons', {}).items():
        assert max(leg)==m['end']
        row = dict(pay={d:x for d,x in leg.items() if d!=m['end']},terminal=leg[m['end']])
        out[key] = {**row, **measure(row)}
    return out
