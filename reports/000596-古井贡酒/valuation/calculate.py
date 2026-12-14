#!/usr/bin/env python3
"""古井贡酒：联合情景、归母现金桥和期望现金流 IRR；仅使用标准库。"""
import copy
import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def date(s):
    return dt.date.fromisoformat(s)

def years(a, b):
    return (date(b) - date(a)).days / 365.25

def pv(flows, start, rate):
    return sum(v / (1 + rate) ** years(start, day) for day, v in flows)

def irr(cost, flows, start):
    lo, hi = -.999, 10.
    if cost <= 0 or any(value < 0 for _, value in flows):
        raise ValueError('本模型仅支持一次买入及后续非负现金流')
    if not pv(flows, start, lo) > cost > pv(flows, start, hi):
        raise ValueError('IRR超出求解区间，须检查现金流及价格')
    for _ in range(160):
        mid = (lo + hi) / 2
        if pv(flows, start, mid) > cost:
            lo = mid
        else:
            hi = mid
    root = (lo + hi) / 2
    assert abs(pv(flows, start, root) - cost) < 1e-7
    return root

def multiple(s, fc):
    """下一段增长先满足再投入；当期资金占用不会立即消失。"""
    k, g, h = s['k'], s['g'], s['first']
    r, mature, n = s['R'], s['mature'], s['years']
    assert k > g >= 0 and r > max(h, g) and mature > g and n > 1
    income, value = 1., 0.
    for i in range(1, n + 1):
        growth = h + (g - h) * (i - 1) / (n - 1)
        income *= 1 + growth
        release = min(fc, 1) + (1 - g / s.get('transition_target_R', mature) - min(fc, 1)) * i / n
        value += income * min(1 - growth / r, release) / (1 + k) ** i
    return value + income * (1 + g) * (1 - g / mature) / (k - g) / (1 + k) ** n


def core(d, c, i):
    sales = c['yuanjiang_volume'][i] * c['yuanjiang_price'][i] + c['other_revenue'][i]
    selling = c['nonpromo_sales'][i] + c['promo_ratio'][i] * sales
    earnings = sales * c['margin_after_surtax'][i] - selling - c['overhead'][i]
    return sales, selling, earnings * d['parent_after_tax']


def operating_case(d, case):
    c = d['business_cases'][case]
    l = d['liquidity']
    initial = d['initial_dividend']
    mid = initial['per_share'] * d['shares']
    assert d['research_date'] < initial['date'] <= d['operating_start']
    cash = (l['cash_equivalents'] + l['trading_financial'] - l['nci_cash_estimate']
            - l['operating_reserve'] - l['legacy_project_reserve']
            + l['q4_2026_net_change_before_dividend'] - mid)
    initial_cash = cash
    rows, dividends = [], [(initial['date'], initial['per_share'])]
    reserve = l['operating_reserve']
    previous_mid = mid
    start = date(d['operating_start'])
    for i, end_s in enumerate(d['cashflow_year_ends']):
        end = date(end_s)
        full_days = (dt.date(end.year, 12, 31) - start).days
        days = (end - start).days
        fraction = days / full_days
        revenue, selling, core_np = core(d, c, i)
        target = l['operating_reserve'] + l['variable_reserve'] * (revenue/d['fy2026_revenue'] - 1)
        change = target - reserve
        capex = c['maintenance'] + c['growth_capex']
        operating_fcfe = (core_np + c['da'] - capex - c['nwc_increase']) * fraction - change
        if i == 0:
            annual_dividend = d['fy2026_profit_estimate'] * d['fy2026_total_payout_assumption'] - mid
        else:
            annual_dividend = rows[-1]['total_np'] * c['payout'] - previous_mid
        day = d['annual_dividend_dates'][i]
        assert start < date(day) <= end and annual_dividend >= 0
        dividends.append((day, annual_dividend/d['shares']))
        # 年内自由现金均匀形成，按平均可投资现金估算税后利息。
        interest = (cash + operating_fcfe/2 - annual_dividend * (end-date(day)).days/days
                    ) * l['excess_cash_aftertax_yield'] * fraction
        current_mid = 0.
        if end.month == 12:
            current_mid = min(d['shares'], (core_np + interest) * c['payout'] * d['interim_fraction'])
            dividends.append((end_s, current_mid / d['shares']))
        previous_mid = current_mid
        annual_dividend += current_mid
        closing = cash + operating_fcfe + interest - annual_dividend
        assert min(cash, cash + operating_fcfe) > annual_dividend and closing > 0
        rows.append(dict(end=end_s, fraction=fraction, revenue=revenue, selling=selling, core_np=core_np,
                         core_margin=core_np/revenue, total_np=core_np + interest/fraction,
                         da=c['da']*fraction, capex=capex*fraction, nwc_increase=c['nwc_increase']*fraction,
                         operating_fcfe=operating_fcfe, reserve_change=change, closing_reserve=target,
                         excess_cash_interest=interest, cash_open=cash, dividend_total=annual_dividend,
                         cash_close=closing))
        start, cash, reserve = end, closing, target
    assert abs(cash - initial_cash - sum(r['operating_fcfe'] + r['excess_cash_interest']
                                       - r['dividend_total'] for r in rows)) < 1e-8
    return dict(initial_excess_cash=initial_cash, rows=rows, dividends=dividends,
                terminal_excess_cash=cash)

def flows_for(d, path, share_class='a', terminal_multiplier=1., delay_years=0, dividend_tax=None):
    f=d['tax_fees']
    tax=f[share_class+'_dividend_tax'] if dividend_tax is None else dividend_tax
    flows=[(day, value*(1-tax)) for day, value in path['dividends']]
    end=date(d['terminal_date'])
    end=end.replace(year=end.year+delay_years).isoformat()
    terminal=path['terminal_value']/d['shares']*terminal_multiplier*(1-f[share_class+'_sell'])
    flows.append((end, terminal))
    return flows

def weighted_flows(d, paths, **kwargs):
    totals={}
    for p in paths:
        for day, value in flows_for(d,p,**kwargs):
            totals[day]=totals.get(day,0)+p['weight']*value
    return sorted(totals.items())

def run(d):
    if d['tax_fees']['capital_gains_tax'] != 0:
        raise ValueError('本模型仅实现资本利得税为0的假设；其他税率须先补充成本基础与计税逻辑')
    assert abs(sum(p['weight'] for p in d['joint_scenarios'])-1)<1e-10
    assert abs(d['a_shares']+d['b_shares']-d['shares'])<1e-10
    cases={k:operating_case(d,k) for k in d['business_cases']}
    paths=[]
    for s in d['joint_scenarios']:
        assert s['weight']>=0
        c=cases[s['business']]
        last=c['rows'][-1]
        fc=last['operating_fcfe']/last['fraction']/last['core_np']
        pe=multiple(s,fc)
        op_value=c['rows'][-1]['core_np']*pe
        paths.append(dict(**s, conversion=fc, pe=pe, terminal_operating_value=op_value,
                          terminal_cash=c['terminal_excess_cash'],
                          terminal_value=op_value+c['terminal_excess_cash']+d['liquidity']['other_assets_added'],
                          dividends=c['dividends']))
    flows=weighted_flows(d,paths)
    buy=pv(flows,d['research_date'],d['target_return'])/(1+d['tax_fees']['a_buy'])
    price=d['market']['a_price']
    expected={k:sum(p['weight']*p[k] for p in paths) for k in ['terminal_operating_value','terminal_cash','terminal_value']}
    expected['years']=[{k:sum(s['weight']*cases[s['business']]['rows'][i][k] for s in paths) for k in ['revenue','selling','core_np','total_np','operating_fcfe','reserve_change','capex','nwc_increase','dividend_total']} for i in range(3)]
    expected.update(a_buy_price=buy, a_equivalent_buy_market_cap=buy*d['shares'],
                    a_price_irr=irr(price*(1+d['tax_fees']['a_buy']),flows,d['research_date']),
                    a_holding_irr=irr(price*(1-d['tax_fees']['a_sell']),flows,d['research_date']),
                    a_price=price, weighted_net_cashflows=flows,
                    value=pv(weighted_flows(d,paths,dividend_tax=0)[:-1]
                             + [(d['terminal_date'],expected['terminal_value']/d['shares'])],
                             d['research_date'],d['equity_cost']),
                    a_buy_price_irr=irr(buy*(1+d['tax_fees']['a_buy']),flows,d['research_date']))
    assert abs(expected['a_buy_price_irr']-d['target_return'])<1e-9
    # 将未来现金流折至研究日，再还原现在卖出前的报价。
    for field, rate in (('reasonable_sell', d['sell_target_return']),
                        ('strict_sell', d.get('strict_sell_target_return', 0.02))):
        proceeds = pv(flows, d['research_date'], rate)
        price_at_rate = proceeds / (1 - d['tax_fees']['a_sell'])
        expected[field] = dict(target_return=rate, pricing_date=d['research_date'],
                          terminal_date=d['terminal_date'], price=price_at_rate,
                          equivalent_market_cap=price_at_rate * d['shares'], net_sale_proceeds=proceeds,
                          return_metric='irr_of_expected_cashflows_on_net_sale_proceeds')
        assert abs(irr(proceeds, flows, d['research_date']) - rate) < 1e-9

    for p in paths:
        fl=flows_for(d,p)
        p['irr_at_a_price']=irr(price*(1+d['tax_fees']['a_buy']),fl,d['research_date'])
        p['irr_at_buy']=irr(buy*(1+d['tax_fees']['a_buy']),fl,d['research_date'])
        p['cumulative_at_a_price']=sum(v for _,v in fl)/(price*(1+d['tax_fees']['a_buy']))-1
        p['cumulative_at_buy']=sum(v for _,v in fl)/(buy*(1+d['tax_fees']['a_buy']))-1
        p['own_18pct_buy']=pv(fl,d['research_date'],.18)/(1+d['tax_fees']['a_buy'])
    m=d['market']; b_cny=m['b_price_hkd']*m['cny_per_hkd']; b_relative=b_cny/price
    bflows=weighted_flows(d,paths,share_class='b',terminal_multiplier=b_relative)
    bbuy=pv(bflows,d['research_date'],.18)/(1+d['tax_fees']['b_buy'])
    b=dict(relative_exit_price=b_relative,price_cny=b_cny,buy_cny=bbuy,buy_hkd=bbuy/m['cny_per_hkd'],
           irr_constant_relative_discount=irr(b_cny*(1+d['tax_fees']['b_buy']),bflows,d['research_date']),
           actual_ab_market_cap=price*d['a_shares']+b_cny*d['b_shares'],a_equivalent_market_cap=price*d['shares'])
    sensitivity={}
    for r in [.12,.15,.18,.20]:
        sensitivity['target_'+str(r)]=pv(flows,d['research_date'],r)/(1+d['tax_fees']['a_buy'])
    for change in [-4,4]:
        alt=copy.deepcopy(paths)
        for p in alt:
            delta=cases[p['business']]['rows'][-1]['core_np']*change
            p['terminal_value']+=delta
        sensitivity['all_pe_shift_'+str(change)]=pv(weighted_flows(d,alt),d['research_date'],.18)/(1+d['tax_fees']['a_buy'])
    for src,dst in [('R','D'),('R','U'),('D','U')]:
        if next(p for p in paths if p['id']==src)['weight'] < .10:
            continue
        alt=copy.deepcopy(paths)
        for p in alt:
            p['weight']+= .1 if p['id']==dst else (-.1 if p['id']==src else 0)
        sensitivity['weight_10pp_'+src+'_to_'+dst]=pv(weighted_flows(d,alt),d['research_date'],.18)/(1+d['tax_fees']['a_buy'])
    # 仅转移一对路径的概率，其他条件不动。按当前卖出净额反求持有门槛。
    thresholds = {}
    source = next(p for p in paths if p['id'] == 'D')
    net_now = price * (1 - d['tax_fees']['a_sell'])
    for field in ('reasonable_sell', 'strict_sell'):
        rate = expected[field]['target_return']
        current = pv(flows, d['research_date'], rate)
        values = {p['id']: pv(flows_for(d, p), d['research_date'], rate) for p in paths}
        for dst in ('R', 'U'):
            slope = values[dst] - values['D']
            shift = 0. if current == net_now else ((net_now - current) / slope if slope else None)
            reachable = shift is not None and 0 <= shift <= source['weight']
            thresholds[field + '_D_to_' + dst] = dict(
                required_shift=shift, available=source['weight'], reachable=reachable,
                full_shift_quote=(current + slope * source['weight']) / (1 - d['tax_fees']['a_sell']))
            if reachable:
                alt = copy.deepcopy(paths)
                for p in alt:
                    p['weight'] += shift * ((p['id'] == dst) - (p['id'] == 'D'))
                assert abs(irr(net_now, weighted_flows(d, alt), d['research_date']) - rate) < 1e-9
    sensitivity['holding_thresholds'] = thresholds
    for delay in [1,2]:
        delayed=weighted_flows(d,paths,delay_years=delay)
        sensitivity['delay_'+str(delay)]=dict(irr_at_a_price=irr(price*(1+d['tax_fees']['a_buy']),delayed,d['research_date']),irr_at_buy=irr(buy*(1+d['tax_fees']['a_buy']),delayed,d['research_date']))
    # 反推：期间分红与期末现金保持原模型，仅改变经营利润×PE。
    divs=flows[:-1]; end_years=years(d['research_date'],d['terminal_date'])
    expected_core=expected['years'][-1]['core_np']
    implied={}
    for label,p0 in [('market',price),('buy',buy)]:
        for r in [0,d['equity_cost'],.18]:
            total_needed=(p0*(1+d['tax_fees']['a_buy'])-pv(divs,d['research_date'],r))*(1+r)**end_years/(1-d['tax_fees']['a_sell'])*d['shares']
            op_needed=total_needed-expected['terminal_cash']
            implied[label+'_'+str(r)]=dict(terminal_equity_needed=total_needed,pe_on_expected_core=op_needed/expected_core,core_np_at_20pe=op_needed/20,core_np_at_12pe=op_needed/12)
    return dict(expected=expected,b_share_conditional=b,business_cases=cases,joint_scenarios=paths,sensitivity=sensitivity,reverse_conditions=implied)

def mix(d, result, old_operations, old_pricing):
    """将经营与定价分开，旧版有限修复的两种成本合并为条件期望倍数。"""
    pay, terminal = {}, 0.
    for path in result['joint_scenarios']:
        case, w = path['business'], path['weight']
        old = d['previous'][case]
        last = result['business_cases'][case]['rows'][-1]
        if old_operations:
            dividends, income, cash, fc = old['dividends'],old['core_np'],old['cash'],old['fc']
        else:
            dividends, income, cash, fc = path['dividends'],last['core_np'],path['terminal_cash'],path['conversion']
        pe = old['pe'] if old_pricing else multiple(path, fc)
        for day, value in dividends:
            pay[day] = pay.get(day, 0.) + w * value
        terminal += w * (income * pe + cash) / d['shares']
    return dict(pay=pay,terminal=terminal)


def challenge(d, cost, last_profit=37):
    """外部利润目标反解所需营销额，不能同一笔利息既乘倍数又加现金。"""
    x=copy.deepcopy(d)
    x['fy2026_profit_estimate']=23.1
    x['fy2026_total_payout_assumption']=.65
    x['liquidity']['q4_2026_net_change_before_dividend']+=23.1-d['fy2026_profit_estimate']
    c=x['business_cases']['strong']
    c.update(yuanjiang_volume=[6.0,6.5,6.6], yuanjiang_price=[21.5,22.,22.5],
             other_revenue=[41,42,41.5], margin_after_surtax=[.635]*3,
             overhead=[14.7]*3, nonpromo_sales=[35.05]*3, promo_ratio=[.11]*3, payout=.65, nwc_increase=6)
    for i, target in enumerate((30.3,34.9,last_profit)):
        field='total_np' if i < 2 else 'core_np'
        for _ in range(8):
            actual=operating_case(x,'strong')['rows'][i][field]
            c['promo_ratio'][i]+=(actual-target)/x['parent_after_tax']/core(x,c,i)[0]
        assert abs(operating_case(x,'strong')['rows'][i][field]-target)<1e-8
    for path in x['joint_scenarios']:
        path['weight']=float(path['id']=='U')
        path.update(k=cost,first=.015,g=.015,R=.14,mature=.14)
    return x


def analyze(d):
    result=run(d)
    ref=d['cost_reference']
    stats={}
    for name, t in ref['moments'].items():
        xx=t['x2']-t['x1']**2/t['n']
        yy=t['y2']-t['y1']**2/t['n']
        xy=t['xy']-t['x1']*t['y1']/t['n']
        stats[name]=dict(beta=xy/xx, r2=xy**2/xx/yy, se=((yy/xx-(xy/xx)**2)/(t['n']-2))**.5)
    result['cost_check']=dict(regressions=stats, **{
        key:ref['china_gov_10y']+ref[key]*ref['china_erp'] for key in ['representative_beta','operating_beta']})
    e=result['expected']
    start, end=d['research_date'], d['terminal_date']
    fees=d['tax_fees']
    net_now=e['a_price']*(1-fees['a_sell'])
    f=e['weighted_net_cashflows']
    horizon=years(start,end)
    terminal=e['terminal_value']/d['shares']
    assert abs(f[-1][1]-terminal*(1-fees['a_sell']))<1e-8

    def required(cost,r):
        needed=max(0,(cost-pv(f[:-1],start,r))*(1+r)**horizon/(1-fees['a_sell']))
        return dict(minimum=needed,change=needed/terminal-1)
    result['breakpoints']={key: {str(r):required(cost,r) for r in rates}
        for key,cost,rates in [('new',e['a_price']*(1+fees['a_buy']),[0,.18]),
                              ('limit',e['a_buy_price']*(1+fees['a_buy']),[0,.18]),
                              ('hold',net_now,[.04,.02])]}
    variants=dict(prior=mix(d,result,True,True),operating=mix(d,result,False,True),
                  tail_only=mix(d,result,True,False),current=mix(d,result,False,False))
    assert abs(variants['current']['terminal']-terminal)<1e-9
    for v in variants.values():
        flows=sorted((day,z*(1-fees['a_dividend_tax'])) for day,z in v['pay'].items())
        flows.append((end,v['terminal']*(1-fees['a_sell'])))
        v['hold']=irr(net_now,flows,start)
        v['buy']=pv(flows,start,.18)/(1+fees['a_buy'])
    result['comparisons']=variants
    stress=result['sensitivity']

    def trial(name, x):
        alt=run(x)['expected']
        stress[name]=dict(hold=alt['a_holding_irr'],buy=alt['a_buy_price'],
                          terminal=alt['terminal_value']/d['shares'])
        if name in ('lower_cost','mature_at_cost'):
            stress[name]['pay']=dict(alt['weighted_net_cashflows'][:-1])
        return alt

    for name in ('lower_cost','higher_cost','mature_at_cost','low_cost_mature','extends',
                 'cash_minus10','cash_discount','extra_cost','selling_up','selling_down',
                 'paid','unpaid','more_working_capital','lower_cost_upper','no_advantage',
                 'dividend_tax_20','no_interest','unchanged_reserve','upper_only','all_to_upper'):
        x=copy.deepcopy(d)
        for s in x['joint_scenarios']:
            if name=='higher_cost':s['k']+=.01
            if name in ('lower_cost','lower_cost_upper'):s['k']-=.01
            if name=='no_advantage':s.update(first=0,g=0)
            if name=='lower_cost_upper':s['weight']=dict(D=0,R=.55,U=.45)[s['id']]
            if name=='low_cost_mature':s['k']=.066573
            if name=='mature_at_cost':s['transition_target_R']=s['mature']
            if name in ('mature_at_cost','low_cost_mature'):s['mature']=s['k']
            if name=='extends' and s['id']!='D':s['years']+=3
            if name=='upper_only':s['weight']=float(s['id']=='U')
            if name=='all_to_upper':s['weight']=dict(D=0,R=.55,U=.45)[s['id']]
        for c in x['business_cases'].values():
            if name=='more_working_capital':c['nwc_increase']+=3
            if name=='extra_cost':c['maintenance']+=2
            if name in ('selling_up','selling_down'):
                c['promo_ratio']=[r+(.02 if name=='selling_up' else -.02) for r in c['promo_ratio']]
        if name=='paid':x['liquidity']['legacy_project_reserve']=0
        if name=='unpaid':x['liquidity']['legacy_project_reserve']=10.445
        if name=='cash_minus10':x['liquidity']['q4_2026_net_change_before_dividend']-=10
        if name=='no_interest':x['liquidity']['excess_cash_aftertax_yield']=0
        if name=='unchanged_reserve':x['liquidity']['variable_reserve']=0
        if name=='dividend_tax_20':x['tax_fees']['a_dividend_tax']=.20
        if name=='cash_discount':x['liquidity']['other_assets_added']=-.30*e['terminal_cash']
        trial(name,x)

    for cost,profit in [(.085,37),(.08,37),(.085,33.5),(.075,37)]:
        x=challenge(d,cost,profit)
        label=f'broker_{cost}_{profit}'
        a=trial(label,x)
        cashflows=a['weighted_net_cashflows']
        gaps={}
        for rate in (.02,.04):
            uplift=pv(cashflows,start,rate)-net_now
            slope=pv(cashflows,start,rate)-pv(f,start,rate)
            gaps[str(rate)]=dict(needed_weight=1-uplift/slope if slope else None,
                                cash_room=uplift*(1+rate)**horizon*d['shares']/(1-fees['a_sell']))
        stress[label].update(boundaries=gaps,promo=x['business_cases']['strong']['promo_ratio'],
                             sales_expense=[r['selling'] for r in a['years']],
                             dividends=a['weighted_net_cashflows'][:-1],cash=a['terminal_cash'])
        if profit==37:
            x['joint_scenarios'][-1]['mature']=cost
            trial(label+'_fade',x)
            x=challenge(d,cost,profit)
            x['business_cases']['strong']['nwc_increase']+=6
            trial(label+'_tied_cash',x)
    # 受损权重先全部转至强修复，之后从正常路径继续移入。
    paths={p['id']:p for p in result['joint_scenarios']}
    for rate in (.02,.04,.18):
        cost=e['a_price']*(1+fees['a_buy']) if rate==.18 else net_now
        vals={k:pv(flows_for(d,p),start,rate) for k,p in paths.items()}
        weight=(cost-vals['R'])/(vals['U']-vals['R'])
        stress['upgrade_required_'+str(rate)]=weight
        if .45<=weight<=1:
            assert abs(vals['R']*(1-weight)+vals['U']*weight-cost)<1e-8
    # 经营资产退出的尾部损失与主预测分列，避免同一损失重复扣减。
    l=d['liquidity']
    recovery=(l['cash_equivalents']-l['nci_cash_estimate']-d['shares']*d['initial_dividend']['per_share']
              -l['legacy_project_reserve']-2.01-2.91-2*6-25-30+8/.12)
    bad=[(d['initial_dividend']['date'],1.),(end,recovery/d['shares']*(1-fees['a_sell']))]
    stress['channel_damage']=dict(residual=recovery,flows=bad,irr=[
        irr(p*(1+fees['a_buy']),bad,start) for p in (e['a_price'],e['a_buy_price'])])
    return result


if __name__=='__main__':
    output=analyze(json.loads((ROOT/'inputs.json').read_text()))
    (ROOT/'results.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(output['expected'],ensure_ascii=False,indent=2))
