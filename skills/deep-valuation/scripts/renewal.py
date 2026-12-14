"""分经营情景滚动归母资金。金额为亿元，股数为亿股，收款为元/股。"""
from datetime import date
from math import isclose


def cost_curve(risk, regime=None):
    """按保存的同期收益离差积复算。近端与期后均按人民币名义回报。"""
    def slope(s):
        assert 0 < s['xy'] ** 2 < s['xx'] * s['yy'] and s['n'] > 2
        return s['xy'] / s['xx']
    weight = risk['history_weight']
    equity = weight*slope(risk['recent']) + (1-weight)*risk['prior']
    x = risk['separated']/(risk['average_quote']*risk['shares'])
    assert 0 <= x < 1 and 0 <= weight <= 1
    operating = slope(risk['cycle'])/(1-x)
    near = risk['near'] + equity*risk['erp']
    forward = ((1+risk['long'])**30/(1+risk['near'])**3)**(1/27)-1
    prem = risk['erp'] if regime is None else risk['premiums'][regime]
    return near, forward + operating*prem


def franchise(spec, k, *, delay=0, mature=False, extend=0, flat=False):
    """每元末年经营利润的年末价值。先付增长投资，下一年才取得新增盈利。"""
    growth, initial_r, g, years, long_return = spec
    if flat:
        return 1/k
    r_end = k if mature or long_return is None else long_return
    assert k > g >= 0 and r_end > g and years >= 1

    def terms(i):
        phase = max(0, i-extend)/years
        step = growth+(g-growth)*phase
        r = initial_r+(r_end-initial_r)*phase
        assert r > step >= 0
        return step, r

    n = years+extend
    # 2029账只覆盖当年经营，第一笔期后投入在2029年末从经营权中预扣。
    e, pv = 1.0, -growth/initial_r
    for i in range(n):
        step, _ = terms(i)
        next_growth, next_r = terms(i+1)
        e *= 1+step
        pv += e*(1-next_growth/next_r)/(1+k)**(i+1)
    # 第 n 年现金已为 n+1 年预留增长投资。若成熟 R=k，下一年盈利倍数为 1/k。
    pv += e*(1+g)*(1-g/r_end)/(k-g)/(1+k)**n
    return pv/(1+k)**delay


def industrial(m, state, data, **shock):
    """重建产销、增量占用及股利。多产品时分部收入与毛率分别计算。"""
    n = m['shares']
    units = m['starting_sales']
    budget = [state['first_final']]
    ledger = []
    dates = m['distributions']
    pay = dict(m.get('fixed', {}))
    cash = sum(m['balance'].values()) + state['q4'] + shock.get('balance', 0)
    cash -= sum(pay.values()) * m.get('entitled', n)
    if 'buyback' in m:
        amount, at = m['buyback']
        n -= amount/at
        cash -= amount
    if 'issue' in shock:
        portion, net_price = shock['issue']
        cash += n * portion * net_price
        n *= 1+portion
    for i in range(3):
        previous = sum(units)
        units = [v*(1+g) for v,g in zip(units,state['growth'][i],strict=True)]
        sales = sum(units)
        if 'external' in state:
            earnings = state['external'][i] - state['strip'][i] - shock.get('extra_strip',(0,0,0))[i]
        else:
            gross = sum(v*r for v,r in zip(units,state['gross'][i],strict=True))
            pretax = gross - sales * state['burden'][i] + state['other'][i]
            earnings = pretax * (state.get('claims') or [m['claim']]*3)[i] - state['minority'][i]
        earnings += shock.get('margin',0)*sales
        change = max(0, sales-previous)
        fixed = state['fixed'][i] + shock.get('extra_capex',0)
        working = change*state['intensity'] + state['reversal'][i]
        fc = earnings-fixed-working
        interest = cash*(m['yield'] if cash >= 0 else shock.get('borrow_cost',m['borrow_cost']))
        total = earnings+interest
        planned = total*shock.get('plan',state['payout'])
        if i == 0 and 'floor' in m:
            per_share, fraction = m['floor']
            planned = max(planned, n*per_share, total*fraction)
        budget.append(max(0,planned))
        distributed = 0
        for d, ref, portion in dates:
            if int(d[:4]) == 2027+i:
                assert ref <= i+1 and d not in pay
                pay[d] = budget[ref]*portion/n
                distributed += budget[ref]*portion
        start = cash
        # 按全年均匀收现，集中派息，另测年内现金低点和跨年投资。只诊断，不再扣第二次。
        year = 2027+i
        low = cash
        start_day, end_day = date(year,1,1), date(year+1,1,1)
        balance = cash
        for dt, dividend in sorted(pay.items()):
            day = date.fromisoformat(dt)
            if day.year == year:
                balance -= dividend*n
                low = min(low, balance+(fc+interest)*(day-start_day).days/(end_day-start_day).days)
        cash += fc+interest-distributed
        ledger.append(dict(sales=sales, segments=units, operating=earnings, profit=total,
                           fixed=fixed, working=working, available=fc, interest=interest,
                           paid=distributed, opening=start, balance=cash, low=min(low,cash), shares=n))
    # 终点至年末还有一小段。先保留已收现金，再折回剩余现金和经营权。
    remaining = (date(2029,12,31)-date.fromisoformat(data['end'])).days
    stub = remaining/data['days']
    late = (fc+interest)*remaining/365
    def terminal(k, **options):
        pe = franchise(state['tail'], k, **options)/(1+k)**stub
        ledger[-1]['after_first'] = cash - (0 if options.get('flat') else earnings*state['tail'][0]/state['tail'][1])
        return pe, cash-late + late/(1+k)**stub
    return ledger, pay, terminal


def distribution(model, data, build, *, dk=0., move=0., broker=False, only=None, replace_middle=False, history=False,
                 regime=None, delay=0, extend=0, mature=False, flat=False, **shock):
    _, base_cost = cost_curve(model['risk'],regime)
    if shock.get('use_short'):
        risk = model['risk']
        _,base_cost = cost_curve(dict(risk,cycle=risk['recent']))
    if shock.get('no_split'):
        _,base_cost = cost_curve(dict(model['risk'],separated=0))
    base_cost = shock.get('force_cost',base_cost)
    cases = model['states']
    w = [s['weight'] for s in cases]
    if history:
        w = list(model['previous_mix'])
    if replace_middle:
        # 只替换常态经营与资金要求，保留原常态期后竞争和分配政策。
        middle = dict(model['alternative' if shock.get('alternative') else 'market'])
        for key in ('tail', 'payout', 'return_on_retained', 'mature_growth', 'convert', 'reset'):
            if key in cases[1]:
                middle[key] = cases[1][key]
        cases = [cases[0], middle, cases[2]]
    up = shock.get('up',0)
    w[1] -= up
    w[2] += up
    w[0] += move
    w[1] -= move
    if only is not None:
        w = [float(i == only) for i in range(len(cases))]
    if broker:
        cases, w = [model['market']], [1.]
    assert min(w) >= 0 and isclose(sum(w),1)
    flows, details, paths = {}, [], []
    equity = terminal = eps = residual = 0.
    for prob, state in zip(w, cases, strict=True):
        rows, pay, capitalize = build(model, state, data, **shock)
        n, e = rows[-1]['shares'], rows[-1]['operating']
        for t, amount in pay.items():
            assert amount >= 0
            flows[t] = flows.get(t,0)+prob*amount
        k = base_cost
        pe, balance = capitalize(k+dk, delay=delay, mature=mature, extend=extend, flat=flat)
        total = e*pe+balance
        assert total > 0
        weight = prob
        equity += weight*total
        terminal += weight*total/n
        eps += weight*e/n
        residual += weight*balance/n
        details.append([pe,total/n,total])
        paths.append(dict(name=state['name'], w=weight, pay=pay, end=data['end'],
                          price=total/n, equity=total, profit=e, pe=pe, k=k+dk, fc=rows[-1]['available']/e,
                          assets=balance, ledger=rows))
    assert isclose(sum(p['w'] for p in paths),1)
    weighted = [{key:sum(p['w']*p['ledger'][i][key] for p in paths)
                 for key in paths[0]['ledger'][i] if key!='segments'} for i in range(3)]
    return dict(pay=dict(sorted(flows.items())), terminal=terminal, equity=equity, details=details,
                eps=eps, residual=residual, weighted=weighted), paths


def bridge(a,b):
    """先换每股盈利，再换分配及余钱，再换经营倍数。始终是同一原股，不平均倍数。"""
    def multiple(x):
        return (x['terminal']-x['residual'])/x['eps']
    income = dict(pay=a['pay'],terminal=b['eps']*multiple(a)+a['residual'])
    cash = dict(pay=b['pay'],terminal=b['eps']*multiple(a)+b['residual'])
    tail = dict(pay=a['pay'],terminal=a['eps']*multiple(b)+a['residual'])
    return income,cash,tail


def impairment(model, data):
    """独立的停贷及折价筹资边界。不使用主预测中的估值或假定可借到新款。"""
    a = model['impairment']
    cash = sum(a['funds'].values()) + a['operating_cash'] - sum(a['obligations'].values())
    liquid = a['contingent'] * a['recoverable']
    shortfall = max(0., -cash-liquid)
    old = model.get('shares', data['n'])
    if 'buyback' in model:
        spend, at = model['buyback']
        old -= spend/at
    issue_price = a['book'] * a['issue_to_book']/old
    extra = shortfall / issue_price
    excess = max(0., cash+liquid) * a['cash_share']
    # 以原终点的恢复价值表示。修复期仅求收支平衡，不能把筹资再加回。
    sustainable = a['annual_free']/a['cost']
    terminal = (excess+sustainable)/(old+extra)
    assert all(v>=0 for v in a['funds'].values())
    assert all(v>=0 for v in a['obligations'].values())
    assert 0 <= a['recoverable'] <= 1 and 0 <= a['cash_share'] <= 1
    assert isclose(cash+liquid+extra*issue_price, max(0., cash+liquid), abs_tol=1e-7)
    return dict(before_assets=cash, liquid=liquid, shortfall=shortfall,
                old_shares=old, issue_price=issue_price, extra_shares=extra,
                excess=excess, pay=model.get('fixed', {}), terminal=terminal)
