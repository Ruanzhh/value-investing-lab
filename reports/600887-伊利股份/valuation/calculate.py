"""伊利三年持续持股者模型；金额亿元、股数亿股、价格元，标准库即可运行。"""
import copy
import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
def years(start, end):
    return (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days / 365.25

def pv(cash, rate, start):
    return sum(c / (1 + rate) ** years(start, d) for d, c in cash)

def irr(price, cash, inp, holding=False):
    cost = price * (1 - inp['sell_fee'] if holding else 1 + inp['buy_fee'])
    lo, hi = -0.95, 5.0
    for _ in range(150):
        mid = (lo + hi) / 2
        if pv(cash, mid, inp['as_of']) > cost:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2

def path(s, inp):
    rem = inp['buyback_total_100m'] - inp['buyback_paid_100m']
    current = inp['issued_shares_100m'] - inp['treasury_shares_100m']
    shares = current - rem / inp['future_buyback_price']
    paid = inp['buyback_paid_100m'] - inp['buyback_open_paid_100m']
    invested = rem + paid
    first_year = sum(amount * years(day, '2027-11-19') for amount, day in
                     [(paid, inp['november_payment_date']), (rem, inp['future_buyback_date'])])
    first_year /= years(inp['operating_start'], '2027-11-19')
    profits, fcfe = [], []
    for j in range(3):
        p = ((s['revenue'][j] * s['core_margin'][j] + s['net_finance'][j]
              + s['equity_income'][j] - s['recurring_impairment'][j]
              - s['other_expense'][j]) * (1 - s['tax_rate']) - s['minority_profit'][j])
        p -= inp['cash_after_tax_yield'] * (first_year if j == 0 else invested)
        profits.append(p)
        fcfe.append(p + s['da'][j] - s['maintenance_capex'][j] - s['growth_capex'][j]
                    - s['working_capital_increase'][j] - s['other_cash_cost'][j])
    # 2026年度总分红1.22元；后两年度用对应滚动年度利润代理，非管理层承诺。
    dividend_2027 = max(1.22, profits[0] * 0.75 / shares)
    dividend_2028 = profits[1] * s['payout'] / shares
    divs = [0.42, 0.80, dividend_2027 * 0.35, dividend_2027 * 0.65,
            dividend_2028 * 0.35, dividend_2028 * 0.65]
    total_dividend_cash = divs[0] * current + sum(divs[1:]) * shares
    # 所有基期资产与收益已含于整体PE；仅增加未来新增、未分配现金。
    retention = sum(fcfe) - total_dividend_cash - invested
    value = profits[-1] * s['pe'] + retention
    price = value / shares
    cash = [(d, v * (1 - inp['dividend_tax'])) for d, v in zip(inp['dividend_dates'], divs)]
    cash.append((inp['terminal_date'], price * (1 - inp['sell_fee'])))
    yearly_reserve = []
    reserve = 0
    for j in range(3):
        paid = (divs[0] * current + divs[1] * shares) if j == 0 else sum(divs[j*2:j*2+2]) * shares
        reserve += fcfe[j] - paid - (invested if j == 0 else 0)
        yearly_reserve.append(reserve)
    assert abs(reserve - retention) < 1e-8
    return dict(id=s['id'], probability=s['probability'], profits=profits, fcfe=fcfe,
                dividends=divs, terminal_shares=shares, retained_cash=retention,
                reserve_by_holding_year=yearly_reserve, terminal_value=value,
                terminal_price=price, cash=cash)

def model(inp):
    assert abs(sum(s['probability'] for s in inp['scenarios']) - 1) < 1e-9
    paths = [path(s, inp) for s in inp['scenarios']]
    cash = [(d, sum(p['probability'] * p['cash'][j][1] for p in paths))
            for j, (d, _) in enumerate(paths[0]['cash'])]
    buy = pv(cash, inp['buy_return'], inp['as_of']) / (1 + inp['buy_fee'])
    sell = pv(cash, inp['sell_return'], inp['as_of']) / (1 - inp['sell_fee'])
    strict_sell = pv(cash, .02, inp['as_of']) / (1 - inp['sell_fee'])
    for p in paths:
        p['irr_at_reference'] = irr(inp['reference_price'], p['cash'], inp)
        p['irr_at_buy'] = irr(buy, p['cash'], inp)
        for tag, px in [('reference', inp['reference_price']), ('buy', buy)]:
            p['total_return_at_'+tag] = sum(c for _, c in p['cash']) / (px*(1+inp['buy_fee']))-1
    expected_profit = sum(p['probability'] * p['profits'][-1] for p in paths)
    expected_value = sum(p['probability'] * p['terminal_value'] for p in paths)
    expected_retention = sum(p['probability'] * p['retained_cash'] for p in paths)
    n = paths[0]['terminal_shares']
    def required_terminal(r, px):
        return (px*(1+inp['buy_fee'])-pv(cash[:-1],r,inp['as_of']))*(1+r)**years(inp['as_of'],inp['terminal_date'])/(1-inp['sell_fee'])
    result = dict(expected_terminal_profit=expected_profit, expected_terminal_value=expected_value,
                  expected_terminal_price=expected_value/n, expected_retained_cash=expected_retention,
                  expected_cash=cash, buy_price=buy, sell_price=sell, strict_sell_price=strict_sell,
                  strict_sell_market_cap=strict_sell*inp['issued_shares_100m'],
                  buy_market_cap=buy*inp['issued_shares_100m'], sell_market_cap=sell*inp['issued_shares_100m'],
                  reference_market_cap=inp['reference_price']*inp['issued_shares_100m'],
                  reference_irr=irr(inp['reference_price'],cash,inp),
                  holding_irr=irr(inp['reference_price'],cash,inp,True), paths=paths,
                  required_terminal_price_for_18=required_terminal(.18,inp['reference_price']),
                  required_terminal_price_for_breakeven=required_terminal(0,inp['reference_price']))
    result['required_effective_pe_for_18']=(result['required_terminal_price_for_18']*n-expected_retention)/expected_profit
    result['breakeven_effective_pe_at_reference']=(result['required_terminal_price_for_breakeven']*n-expected_retention)/expected_profit
    result['breakeven_effective_pe_at_buy']=(required_terminal(0,buy)*n-expected_retention)/expected_profit
    # 延迟2年：只推迟期末变现，延迟期不添利润/分红，纯时间压力测试。
    delayed=cash[:-1]+[('2031-11-19',cash[-1][1])]
    result['delay_2y_irr_at_reference']=irr(inp['reference_price'],delayed,inp)
    result['delay_2y_irr_at_buy']=irr(buy,delayed,inp)
    assert abs(pv(cash,.18,inp['as_of'])-buy*(1+inp['buy_fee']))<1e-8
    assert abs(pv(cash,.04,inp['as_of'])-sell*(1-inp['sell_fee']))<1e-8
    for quote,rate in [(buy,.18),(sell,.04),(strict_sell,.02)]:
        assert abs(irr(quote,cash,inp,holding=rate!=.18)-rate)<1e-10
    return result

def main():
    inp=json.loads((ROOT/'inputs.json').read_text())
    result=model(inp)
    sensitivity={}
    for name, mutate in [
        ('受损概率增加10个百分点',lambda x:(x['scenarios'][0].update(probability=.35),x['scenarios'][3].update(probability=.25))),
        ('常态减值8亿元且受损仍9亿元',lambda x:[s.update(recurring_impairment=[max(v,8) for v in s['recurring_impairment']]) for s in x['scenarios']]),
        ('全部PE下降2倍',lambda x:[s.update(pe=s['pe']-2) for s in x['scenarios']]),
        ('全路径核心利润率下降1个百分点',lambda x:[s.update(core_margin=[v-.01 for v in s['core_margin']]) for s in x['scenarios']]),
        ('每年维持资本支出增加10亿元',lambda x:[s.update(maintenance_capex=[v+10 for v in s['maintenance_capex']]) for s in x['scenarios']]),
        ('维持投入永久增加且PE下降2倍',lambda x:[s.update(maintenance_capex=[v+10 for v in s['maintenance_capex']],pe=s['pe']-2) for s in x['scenarios']]),
        ('股息税率10%',lambda x:x.update(dividend_tax=.10)),
        ('回购20亿元',lambda x:x.update(buyback_total_100m=20)),
        ('仅已完成回购无新增',lambda x:x.update(buyback_total_100m=x['buyback_paid_100m'])),
    ]:
        altered=copy.deepcopy(inp);mutate(altered);r=model(altered)
        sensitivity[name]={k:r[k] for k in ['buy_price','sell_price','reference_irr','expected_terminal_value']}
    result['sensitivity']=sensitivity
    # 用正常路径替换其PE，交叉检验盈利与倍数。
    result['normal_pe_grid']={}
    for pe in [12,13,15,17,20]:
        alt=copy.deepcopy(inp);alt['scenarios']=[alt['scenarios'][0]];alt['scenarios'][0].update(probability=1,pe=pe)
        r=model(alt);result['normal_pe_grid'][pe]={k:r[k] for k in ['buy_price','reference_irr']}
    (ROOT/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ['paths','expected_cash']},ensure_ascii=False,indent=2))

if __name__=='__main__': main()
