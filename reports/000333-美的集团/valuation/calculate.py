"""美的A股三年期人民币现金流，金额亿元、亿股，日期按实际天数。"""
from copy import deepcopy
from datetime import date
import json
from math import isclose, isfinite
from pathlib import Path

HERE = Path(__file__).resolve().parent


def years(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days / 365.25


def opening(x, s):
    b = x['balance']
    shares = x['a_ex_treasury'] + x['h_ex_treasury']
    liquid = b['cash_equivalents'] + b['current_deposits_proxy'] + b['long_deposits_proxy']
    reserve = sum(b[k] for k in ('pledged_deposits', 'operating_buffer', 'nci_cash_buffer',
                                  'after_q3_net_repurchase_cost', 'other_settlement_reserve'))
    debt = sum(b[k] for k in ('short_loans', 'long_loans', 'current_debt_and_leases', 'long_leases'))
    liquid -= reserve + debt + 2 * x['cb_par_hkd'] * x['hkd_cny'] + x['old_interim_paid_or_reserved']
    assets = sum(b[k] for k in ('trade_assets', 'other_equity_assets', 'associates')) + cxmt_change(x)
    nav = assets * s['nav_fraction'] * b['nav_parent_share'] - b['financial_trading_liability']
    return shares, liquid, nav


def cxmt_change(x):
    return x['cxmt_sep_carrying_proxy'] * (x['cxmt_asof_close'] / x['cxmt_sep_close'] - 1)


def path(x, case):
    s = x['paths'][case['path']]
    shares, cash, nav = opening(x, s)
    base_shares = shares
    consumer, other = x['fy26_consumer_sales'], x['fy26_other_sales']
    prior_total = x['fy26_reported_profit_proxy'] + cxmt_change(x) * (1 - x['income_tax'])
    last_interim = x['old_interim_paid_or_reserved']
    flows, rows = {}, []
    initial_spending = (consumer + other) * (1 - 0.0947)
    previous_buffer = x['balance']['operating_buffer']
    bond_par = x['cb_par_hkd'] * x['hkd_cny']
    for i in range(3):
        year = 2027 + i
        start_shares, start_cash = shares, cash
        # 上一滚动经营期的中期股息在十一月末支付。首期既有中期款已另作拨备。
        interim = 0 if i == 0 else last_interim
        if interim:
            flows[f'{year-1}-11-27'] = interim / shares
        cash -= interim
        # 两券的本金已从起点资金池扣除。未转股的长券在首次回售日补付溢价。
        convert = s['cb'][0] if i == 0 else (s['cb'][1] if i == 2 else 0)
        tranche = 0 if i == 0 else 1
        converted_shares = convert * x['cb_shares'][tranche]
        conversion_cash = convert * bond_par
        put_premium = (1 - convert) * bond_par * x['long_put_premium'] if i == 2 else 0.
        vest = x['a_options_to_vest'] if i == 0 else 0.
        treasury_release = x.get('extra_treasury_shares', 0.) if i == 0 else 0.
        shares += vest + converted_shares + treasury_release
        proceeds = vest * x['option_strike']
        cash += proceeds + conversion_cash - put_premium
        final_dividend = max(0, prior_total * s['payout'] - last_interim)
        flows[f'{year}-07-15'] = final_dividend / shares
        consumer *= (1 + s['volume'][i]) * (1 + s['asp'][i])
        other *= 1 + s['other_growth'][i]
        revenue = consumer + other
        operating = revenue * s['margin'][i] * (1 - x['income_tax']) * x['parent_interest']
        reinvest = (s['maint'][i] + s['growth'][i] - s['da'][i] + s['wc'][i] + s['ma'][i]) * x['parent_interest']
        # 非现金营运资金之外，按经营付现规模另保留可动用现金。
        required_buffer = x['balance']['operating_buffer'] * revenue * (1 - s['margin'][i]) / initial_spending
        buffer_increase = required_buffer - previous_buffer
        previous_buffer = required_buffer
        fraction = 1.
        if i == 0:
            fraction = years(x['asof'], '2027-11-19') / years(x['original_start'], '2027-11-19')
        fcfe = (operating - reinvest) * fraction - buffer_increase
        # 以期初流动资金计息，七月分红扣约四个月利息；当年净经营现金取半年。
        annual_interest = x['liquid_yield_after_tax'] * (start_cash - interim + .5 * (fcfe + proceeds + conversion_cash - put_premium) - final_dividend / 3)
        financial_income = fraction * annual_interest
        cash += fcfe + financial_income - final_dividend
        assert cash > 0 and isclose(cash, start_cash + fcfe + financial_income + proceeds + conversion_cash - put_premium - interim - final_dividend)
        assert isclose(shares, start_shares + vest + converted_shares + treasury_release)
        prior_total = operating + annual_interest
        last_interim = min(0.5 * shares, prior_total * s['payout'])
        rows.append(dict(year=year, revenue=revenue, consumer=consumer, other=other,
                         operating=operating, total_recurring=prior_total, fcfe=fcfe, reinvest=reinvest,
                         holders_dividend=interim + final_dividend, retained_liquid=cash,
                         shares=shares, option_proceeds=proceeds, conversion_cash=conversion_cash,
                         put_premium=put_premium, required_buffer=required_buffer, buffer_increase=buffer_increase,
                         period_fraction=fraction, financial_income=financial_income))
    terminal_equity = operating * case['pe'] + cash + nav
    terminal_per_share = terminal_equity / shares
    return dict(**case, rows=rows, opening_cash=opening(x, s)[1], base_shares=base_shares,
                nav=nav, terminal_equity=terminal_equity, terminal_per_share=terminal_per_share,
                flows=flows, operating=operating)


def pv(flows, rate, asof):
    return sum(v / (1 + rate) ** years(asof, day) for day, v in flows.items())


def irr(flows, cost, asof):
    if not (isfinite(cost) and cost > 0 and any(flows.values())
            and all(isfinite(v) and v >= 0 and years(asof, d) > 0 for d, v in flows.items())):
        raise ValueError("IRR 需要正成本和非负、非全零的未来现金流")
    lo, hi = -.90, 5.
    for _ in range(64):
        if pv(flows, lo, asof) < cost:
            lo = (lo - 1) / 2
            if lo == -1:
                raise ValueError("IRR 过于接近 -100%")
        elif pv(flows, hi, asof) > cost:
            hi *= 2
        else:
            break
    else:
        raise ValueError("未能确定 IRR 求解区间")
    for _ in range(80):
        mid = (lo + hi) / 2
        if pv(flows, mid, asof) > cost:
            lo = mid
        else:
            hi = mid
    result = (lo + hi) / 2
    if not isclose(pv(flows, result, asof), cost, rel_tol=1e-9):
        raise ValueError("IRR 回代未通过")
    return result


def evaluate(x, delay=0):
    cases = [path(x, c) for c in x['cases']]
    assert isclose(sum(c['p'] for c in cases), 1)
    expected = {}
    terminal = x['end'] if not delay else str(2029 + delay) + x['end'][4:]
    for c in cases:
        flows = {d: v * (1 - x['dividend_tax']) for d, v in c['flows'].items()}
        flows[terminal] = c['terminal_per_share'] * (1 - x['exit_fee'])
        for d, v in flows.items():
            expected[d] = expected.get(d, 0) + c['p'] * v
        cost = x['reference'] * (1 + x['entry_fee'])
        c['reference_irr'] = irr(flows, cost, x['asof'])
        c['cumulative'] = sum(flows.values()) / cost - 1
    buy = pv(expected, x['buy_yield'], x['asof']) / (1 + x['entry_fee'])
    strict_rate = x.get('strict_sell_yield', 0.02)
    sell = pv(expected, x['sell_yield'], x['asof']) / (1 - x['exit_fee'])
    strict_sell = pv(expected, strict_rate, x['asof']) / (1 - x['exit_fee'])
    assert isclose(irr(expected, strict_sell * (1 - x['exit_fee']), x['asof']), strict_rate)
    assert isclose(irr(expected, buy * (1 + x['entry_fee']), x['asof']), x['buy_yield'])
    assert isclose(irr(expected, sell * (1 - x['exit_fee']), x['asof']), x['sell_yield'])
    for c in cases:
        flows = {d: v*(1-x['dividend_tax']) for d,v in c['flows'].items()}
        flows[terminal] = c['terminal_per_share']*(1-x['exit_fee'])
        c['buy_irr'] = irr(flows,buy*(1+x['entry_fee']),x['asof'])
        c['buy_cumulative'] = sum(flows.values())/(buy*(1+x['entry_fee']))-1
    weights = {k: sum(c['p'] * c[k] for c in cases) for k in ('operating', 'terminal_equity', 'terminal_per_share')}
    count = cases[0]['base_shares']
    return dict(**weights, buy=buy, sell=sell, buy_cap=buy*count, sell_cap=sell*count,
                strict_sell=strict_sell, strict_sell_cap=strict_sell * count,
                holding_irr=irr(expected,x['reference']*(1-x['exit_fee']),x['asof']),
                reference_irr=irr(expected,x['reference']*(1+x['entry_fee']),x['asof']),
                net_flows=expected,cases=cases)


def compact(o):
    return {k: o[k] for k in ('buy','sell','strict_sell','reference_irr')}


def run(x):
    out = evaluate(x)
    stress = {}
    for name in ('margin_minus_2pp','wc_extra_60','lower_nav_300','all_pe_10max',
                 'base_ttm_margin','supplier_credit_unwind','downweight_to_40','cb_cash','cb_all_convert','tax20',
                 'cxmt_zero','cxmt_146','other_treasury_reissued'):
        y = deepcopy(x)
        for s in y['paths'].values():
            if name == 'margin_minus_2pp':
                s['margin'] = [m-.02 for m in s['margin']]
            if name == 'wc_extra_60':
                s['wc'] = [v+60 for v in s['wc']]
            if name in ('cb_cash','cb_all_convert'):
                s['cb'] = [int(name=='cb_all_convert')]*2
        if name == 'base_ttm_margin':
            y['paths']['base']['margin'] = [0.0947] * 3
        if name == 'supplier_credit_unwind':
            for s in y['paths'].values():
                s['wc'][0] += 250
        if name == 'lower_nav_300':
            y['balance']['other_settlement_reserve'] += 300
        if name == 'all_pe_10max':
            for c in y['cases']:
                c['pe'] = min(10,c['pe'])
        if name == 'downweight_to_40':
            for c in y['cases']:
                if c['path']=='down': c['p'] += .15
                if c['path']=='base': c['p'] *= .40/.55
        if name == 'tax20': y['dividend_tax']=.20
        if name == 'cxmt_zero': y['cxmt_sep_carrying_proxy'] = 0
        if name == 'cxmt_146': y['cxmt_sep_carrying_proxy'] = 146
        if name == 'other_treasury_reissued':
            # 现有期权照常行使；压力情景再将非本轮注销的A股库存无偿释放。
            y['extra_treasury_shares'] = (213137757 - 148497601) / 1e8
        stress[name]=compact(evaluate(y))
    delayed=evaluate(x,2)
    stress['two_year_delay_no_further_dividends'] = dict(**compact(delayed),irr_at_buy=irr(delayed['net_flows'],out['buy']*(1+x['entry_fee']),x['asof']))
    multiples={}
    for rate in (0, x['buy_yield']):
        measures=[]
        for pe in (10, 11):
            y=deepcopy(x)
            for c in y['cases']: c['pe']=pe
            measures.append(pv(evaluate(y)['net_flows'],rate,x['asof'])/(1+x['entry_fee']))
        multiples[str(rate)]=10+(x['reference']-measures[0])/(measures[1]-measures[0])
    return dict(asof=x['asof'],end=x['end'],expected=out,stress=stress,uniform_pe_required=multiples)


if __name__=='__main__':
    result = run(json.loads((HERE/'inputs.json').read_text()))
    (HERE/'results.json').write_text(json.dumps(result, ensure_ascii=False,indent=2)+'\n')
    print(compact(result['expected']))
