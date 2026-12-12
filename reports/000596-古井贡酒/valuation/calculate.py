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

def multiple(k, g, R):
    assert k > g >= 0 and R > 0 and g <= R
    return (1 + g) * (1 - g / R) / (k - g)


def operating_case(d, case):
    c = d['business_cases'][case]
    l = d['liquidity']
    initial = d['initial_dividend']
    mid = initial['per_share'] * d['shares']
    assert d['research_date'] < initial['date'] <= d['operating_start']
    cash = (l['cash_equivalents'] + l['trading_financial'] - l['nci_cash_estimate']
            - l['operating_reserve'] + l['q4_2026_net_change_before_dividend'] - mid)
    initial_cash = cash
    rows, dividends = [], [(initial['date'], initial['per_share'])]
    reserve = l['operating_reserve']
    start = date(d['operating_start'])
    for i, end_s in enumerate(d['cashflow_year_ends']):
        end = date(end_s)
        full_days = (dt.date(end.year, 12, 31) - start).days
        days = (end - start).days
        fraction = days / full_days
        revenue = c['yuanjiang_volume'][i] * c['yuanjiang_price'][i] + c['other_revenue'][i]
        core_np = c['core_np'][i]
        target = l['operating_reserve'] + l['variable_reserve'] * (revenue/d['fy2026_revenue'] - 1)
        change = target - reserve
        capex = c['maintenance'] + c['growth_capex']
        operating_fcfe = (core_np + c['da'] - capex - c['nwc_increase']) * fraction - change
        if i == 0:
            annual_dividend = d['fy2026_profit_estimate'] * d['fy2026_total_payout_assumption'] - mid
        else:
            annual_dividend = rows[-1]['total_np'] * c['payout']
        day = d['annual_dividend_dates'][i]
        assert start < date(day) <= end and annual_dividend >= 0
        dividends.append((day, annual_dividend/d['shares']))
        # 年内自由现金均匀形成，按平均可投资现金估算税后利息。
        interest = (cash + operating_fcfe/2 - annual_dividend * (end-date(day)).days/days
                    ) * l['excess_cash_aftertax_yield'] * fraction
        closing = cash + operating_fcfe + interest - annual_dividend
        assert min(cash, cash + operating_fcfe) > annual_dividend and closing > 0
        rows.append(dict(end=end_s, fraction=fraction, revenue=revenue, core_np=core_np,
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
        pe = multiple(s['k'], s['g'], s['R'])
        c=cases[s['business']]
        op_value=c['rows'][-1]['core_np']*pe
        paths.append(dict(**s, pe=pe, terminal_operating_value=op_value,
                          terminal_cash=c['terminal_excess_cash'],
                          terminal_value=op_value+c['terminal_excess_cash']+d['liquidity']['other_assets_added'],
                          dividends=c['dividends']))
    flows=weighted_flows(d,paths)
    buy=pv(flows,d['research_date'],d['target_return'])/(1+d['tax_fees']['a_buy'])
    price=d['market']['a_price']
    expected={k:sum(p['weight']*p[k] for p in paths) for k in ['terminal_operating_value','terminal_cash','terminal_value']}
    expected['years']=[{k:sum(s['weight']*cases[s['business']]['rows'][i][k] for s in paths) for k in ['revenue','core_np','total_np','operating_fcfe','reserve_change','capex','nwc_increase','dividend_total']} for i in range(3)]
    expected.update(a_buy_price=buy, a_equivalent_buy_market_cap=buy*d['shares'],
                    a_price_irr=irr(price*(1+d['tax_fees']['a_buy']),flows,d['research_date']),
                    a_holding_irr=irr(price*(1-d['tax_fees']['a_sell']),flows,d['research_date']),
                    a_price=price, weighted_net_cashflows=flows,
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
    for src,dst in [('R','D'),('R','R_low'),('D','U')]:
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
        for r in [0,.085,.18]:
            total_needed=(p0*(1+d['tax_fees']['a_buy'])-pv(divs,d['research_date'],r))*(1+r)**end_years/(1-d['tax_fees']['a_sell'])*d['shares']
            op_needed=total_needed-expected['terminal_cash']
            implied[label+'_'+str(r)]=dict(terminal_equity_needed=total_needed,pe_on_expected_core=op_needed/expected_core,core_np_at_20pe=op_needed/20,core_np_at_12pe=op_needed/12)
    return dict(expected=expected,b_share_conditional=b,business_cases=cases,joint_scenarios=paths,sensitivity=sensitivity,reverse_conditions=implied)

def main():
    d=json.loads((ROOT/'inputs.json').read_text())
    result=run(d)
    alt=copy.deepcopy(d)
    alt['liquidity']['variable_reserve']=0
    result['sensitivity']['fixed_reserve']=run(alt)['expected']['a_buy_price']
    for name,delta in [('cash_minus10',-10),('cash_plus10',10)]:
        alt=copy.deepcopy(d);alt['liquidity']['q4_2026_net_change_before_dividend']+=delta
        result['sensitivity'][name]=run(alt)['expected']['a_buy_price']
    for tax in [.1,.2]:
        alt=copy.deepcopy(d);alt['tax_fees']['a_dividend_tax']=tax
        result['sensitivity']['dividend_tax_'+str(tax)]=run(alt)['expected']['a_buy_price']
    for name,y in [('yield_zero',0),('yield_2.4pct',.024)]:
        alt=copy.deepcopy(d);alt['liquidity']['excess_cash_aftertax_yield']=y
        result['sensitivity'][name]=run(alt)['expected']['a_buy_price']
    for change in [-.02,.02,.03]:
        alt=copy.deepcopy(d)
        for case in alt['business_cases'].values():
            for i, profit in enumerate(case['core_np']):
                revenue = case['yuanjiang_volume'][i]*case['yuanjiang_price'][i] + case['other_revenue'][i]
                case['core_np'][i] = profit - change * revenue * .72
        e=run(alt)['expected']
        result['sensitivity']['selling_ratio_shift_'+str(change)] = [e['a_buy_price'],e['a_holding_irr']]
    for name,dk,r_scale in [('k_lower',-.02,1),('k_higher',.02,1),('return_half',0,.5)]:
        alt=copy.deepcopy(d)
        for path in alt['joint_scenarios']:
            path['k'] += dk
            path['R'] *= r_scale
        e=run(alt)['expected']
        result['sensitivity'][name]=[e['terminal_value'],e['a_buy_price'],e['a_holding_irr']]
    def upgrade(weight):
        paths = copy.deepcopy(result['joint_scenarios'])
        for path in paths:
            path['weight'] = dict(U=weight,R=(1-weight)*.4/.55,R_low=(1-weight)*.15/.55,D=0)[path['id']]
        return weighted_flows(d, paths)
    for rate in (.02,.04,.18):
        net = d['market']['a_price'] * (1 + d['tax_fees']['a_buy'] if rate==.18 else 1 - d['tax_fees']['a_sell'])
        low = pv(upgrade(0),d['research_date'],rate)
        high = pv(upgrade(1),d['research_date'],rate)
        needed = (net-low)/(high-low)
        result['sensitivity']['upgrade_required_'+str(rate)] = needed
        if .45 <= needed <= 1:
            assert abs(irr(net,upgrade(needed),d['research_date'])-rate)<1e-9
    for name,weight in [('U_only',1),('D_to_U',.45),('U_majority',.85)]:
        alt=copy.deepcopy(d)
        for path in alt['joint_scenarios']:
            path['weight'] = dict(U=weight,R=(1-weight)*.4/.55,R_low=(1-weight)*.15/.55,D=0)[path['id']]
        e=run(alt)['expected']
        result['sensitivity'][name]=[e['a_buy_price'],e['a_holding_irr']]
    # 外部盈利假设的兑现路径。末年和定价由本研究承担。
    alt = copy.deepcopy(d)
    alt['fy2026_profit_estimate'] = 23.1
    alt['liquidity']['q4_2026_net_change_before_dividend'] += 2.6
    c = alt['business_cases']['strong']
    c['nwc_increase'] = 6
    for i,target in enumerate([30.3,34.9]):
        for _ in range(8):
            c['core_np'][i] += target - operating_case(alt,'strong')['rows'][i]['total_np']
        assert abs(operating_case(alt,'strong')['rows'][i]['total_np']-target)<1e-8
    for path in alt['joint_scenarios']:
        path['weight'] = float(path['id'] == 'U')
    result['sensitivity']['broker_recovery'] = run(alt)['expected']
    # 渠道退出压力，不与日常营运资金回收重复。
    recovery = 112.3525974456 - 4.89 - 5.286 - 2.01 - 2.91 - 2*6 - 25 - 30 + 8/.12
    tail = [('2026-12-31',1.),(d['terminal_date'],recovery/d['shares']*(1-d['tax_fees']['a_sell']))]
    result['sensitivity']['channel_damage'] = dict(residual=recovery,flows=tail,
        irr=[irr(p*(1+d['tax_fees']['a_buy']),tail,d['research_date'])
             for p in (d['market']['a_price'],result['expected']['a_buy_price'])])
    paths = result['joint_scenarios']
    for pe in [18.23,20,23,25]:
        alt=copy.deepcopy(paths)
        for path in alt:
            profit = result['business_cases'][path['business']]['rows'][-1]['core_np']
            path['terminal_value'] = profit * pe + path['terminal_cash']
        flows = weighted_flows(d,alt)
        result['sensitivity']['fixed_pe_'+str(pe)]=[
            pv(flows,d['research_date'],.18)/(1+d['tax_fees']['a_buy']),
            irr(d['market']['a_price']*(1-d['tax_fees']['a_sell']),flows,d['research_date'])]
    (ROOT/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ['expected','b_share_conditional','sensitivity','reverse_conditions']},ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
