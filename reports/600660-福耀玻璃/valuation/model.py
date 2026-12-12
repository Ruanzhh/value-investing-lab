"""福耀玻璃：亿元、亿股、CNY；仅使用 Python 标准库，路径不依赖工作目录。"""
import copy
import datetime as dt
import json

START = dt.date(2026, 12, 12)
END = dt.date(2029, 11, 19)
SHARES = 26.09743532
REFERENCE_PRICE = 55.56  # 2026-12-11 收盘，冻结的行情比较基准
BUY_FEE = 0.0003
SELL_FEE = 0.0008
DIVIDEND_TAX = 0.0  # 境内个人持有超过一年；另测20%情形
SURPLUS_YIELD = 0.015  # 新留存现金的税后收益率，不资本化进经营PE
SCENARIOS = [
    dict(name="恢复兑现", p=.45, revenue=[500, 540, 580], margin=[.195, .20, .205],
         da=[32,35,38], maintenance=[28,30,32], capex=[60,58,55], wc=[7,8,8], lease_delta=[1,1,1], payout=.60, pe=16),
    dict(name="经营正常但估值压缩", p=.20, revenue=[500,540,580], margin=[.195,.20,.205],
         da=[32,35,38], maintenance=[28,30,32], capex=[60,58,55], wc=[7,8,8], lease_delta=[1,1,1], payout=.60, pe=13),
    dict(name="升级与份额超预期", p=.10, revenue=[510,575,650], margin=[.20,.21,.22],
         da=[33,37,42], maintenance=[28,31,34], capex=[65,65,60], wc=[9,12,14], lease_delta=[1,1,1], payout=.55, pe=21),
    dict(name="需求与回报受损", p=.25, revenue=[460,460,480], margin=[.17,.16,.16],
         da=[32,34,36], maintenance=[29,30,32], capex=[50,48,48], wc=[5,4,5], lease_delta=[1,1,1], payout=.50, pe=12),
]

def years(date):
    return (date - START).days / 365.0

def path(s, tax=DIVIDEND_TAX, delay=0):
    cash = 0.0
    rows, flows = [], []
    for i in range(3):
        ni = s['revenue'][i] * s['margin'][i]
        interest = cash * SURPLUS_YIELD
        fcfe = ni + interest + s['da'][i] - s['capex'][i] - s['wc'][i] - s['lease_delta'][i]
        dividend = ni * s['payout']
        cash += fcfe - dividend
        assert cash >= -1e-8, '路径需要新融资：须另行解释'
        rows.append(dict(year=i+1, revenue=s['revenue'][i], operating_profit=ni,
                         surplus_interest=interest, total_profit=ni+interest, fcfe=fcfe,
                         dividend=dividend, incremental_cash=cash))
        for month, day in [(6,30),(9,30)]:
            flows.append((dt.date(2027+i,month,day), dividend / 2 / SHARES * (1-tax)))
    equity = rows[-1]['operating_profit'] * s['pe'] + cash
    terminal_date = END.replace(year=END.year+delay)
    flows.append((terminal_date, equity / SHARES * (1-SELL_FEE)))
    return dict(name=s['name'], p=s['p'], pe=s['pe'], years=rows,
                equity=equity, terminal_price=equity/SHARES, flows=flows)

def pv(flows, rate):
    return sum(v / (1+rate)**years(d) for d,v in flows)

def irr(flows, cost):
    lo, hi = -.95, 5.0
    for _ in range(180):
        mid = (lo+hi)/2
        if pv(flows,mid) > cost: lo=mid
        else: hi=mid
    return (lo+hi)/2

def aggregate(scenarios=SCENARIOS, tax=DIVIDEND_TAX, delay=0):
    assert abs(sum(s['p'] for s in scenarios)-1)<1e-10
    paths = [path(s,tax,delay) for s in scenarios]
    by_date = {}
    for p in paths:
        for d,v in p['flows']: by_date[d] = by_date.get(d,0)+p['p']*v
    flows = sorted(by_date.items())
    buy = pv(flows,.18)/(1+BUY_FEE)
    sell = pv(flows,.04)/(1-SELL_FEE)
    strict_sell = pv(flows, .02) / (1-SELL_FEE)
    return dict(expected_operating_profit=sum(p['p']*p['years'][-1]['operating_profit'] for p in paths),
                expected_total_profit=sum(p['p']*p['years'][-1]['total_profit'] for p in paths),
                expected_equity=sum(p['p']*p['equity'] for p in paths),
                expected_incremental_cash=sum(p['p']*p['years'][-1]['incremental_cash'] for p in paths),
                expected_dividends=[sum(p['p']*p['years'][i]['dividend'] for p in paths) for i in range(3)],
                flows=flows, buy=buy, sell=sell, buy_equivalent_cap=buy*SHARES,
                strict_sell_price=strict_sell, strict_sell_market_cap=strict_sell*SHARES,
                sell_equivalent_cap=sell*SHARES, holding_irr=irr(flows,REFERENCE_PRICE*(1-SELL_FEE)),
                reference_irr=irr(flows,REFERENCE_PRICE*(1+BUY_FEE)),paths=paths)

def result():
    a=aggregate()
    # 财报原始元数统一换算为亿元，减少主文手算漂移。
    historical_ni = [5629256054, 7497976123, 9312304150]
    historical_cfo = [7624580890, 8562187329, 12055090552]
    a['historical_checks'] = dict(
        ni_2023_2025=sum(historical_ni)/1e8,
        cfo_2023_2025=sum(historical_cfo)/1e8,
        cfo_to_ni=sum(historical_cfo)/sum(historical_ni),
        normalized_2026_9m=(71.24973951+10.669817)*.82-1.27340623-.02601495,
        q3_ex_fx_2026=(71.24973951-46.38346946)+(10.669817-8.026316),
        q3_ex_fx_2025=(85.77135182-57.94320749)-(4.805614-6.015511),
        implied_asp_growth_2025=1.173/1.0854-1)
    for p in a['paths']:
        for tag,price in [('reference',REFERENCE_PRICE),('buy_limit',a['buy'])]:
            p[tag+'_irr']=irr(p['flows'],price*(1+BUY_FEE))
            p[tag+'_total_return']=sum(v for _,v in p['flows'])/(price*(1+BUY_FEE))-1
    sens={}
    for label,delta in [('pe_minus_2',-2),('pe_plus_2',2)]:
        s=copy.deepcopy(SCENARIOS)
        for x in s:x['pe']+=delta
        sens[label]=aggregate(s)['buy']
    for label,delta in [('margin_minus_1pp',-.01),('margin_plus_1pp',.01)]:
        s=copy.deepcopy(SCENARIOS)
        for x in s:x['margin']=[m+delta for m in x['margin']]
        sens[label]=aggregate(s)['buy']
    s=copy.deepcopy(SCENARIOS)
    s[0]['p']-=.10; s[3]['p']+=.10
    sens['shift_10pp_base_to_down']=aggregate(s)['buy']
    s=copy.deepcopy(SCENARIOS)
    for x in s:x['capex']=[c+5 for c in x['capex']]
    # 增投压力可能需要小额融资：用降低对应分红覆盖新增现金需求，保持零新债务。
    for x in s:x['payout']-=.06
    sens['capex_plus_5_payout_minus_6pp']=aggregate(s)['buy']
    sens['dividend_tax_20pct']=aggregate(tax=.20)['buy']
    delayed=aggregate(delay=2)
    sens['delay_2years_reference_irr']=delayed['reference_irr']
    sens['delay_2years_buy_limit_irr']=irr(delayed['flows'],a['buy']*(1+BUY_FEE))
    # 反推时固定分红和留存，不冒称完全联动的经营预测。
    dividends=a['flows'][:-1]
    terminal_cash=a['expected_incremental_cash']
    def required_equity(price,rate):
        return (price*(1+BUY_FEE)-pv(dividends,rate))*(1+rate)**years(END)*SHARES/(1-SELL_FEE)
    reverse={}
    for label,price in [('reference',REFERENCE_PRICE),('buy_limit',a['buy'])]:
        for r in [0,.18]:
            value=required_equity(price,r)
            reverse[f'{label}_r{r}']=dict(required_equity=value, required_profit_at_16pe=(value-terminal_cash)/16,
                required_pe_at_expected_profit=(value-terminal_cash)/a['expected_operating_profit'])
    def justified_pe(k, growth, n, roe, terminal_growth=.025):
        return sum((1+growth)**t*(1-growth/roe)/(1+k)**t for t in range(1,n+1)) + (1+growth)**n*(1+terminal_growth)*(1-terminal_growth/roe)/(k-terminal_growth)/(1+k)**n
    a['pe_cash_checks'] = dict(normal_low=justified_pe(.095,.06,10,.20),
                              normal_high=justified_pe(.09,.06,10,.20),
                              stronger=justified_pe(.09,.08,15,.22),
                              compression=justified_pe(.10,.05,8,.18))
    a['sensitivity']=sens; a['reverse']=reverse
    return a

if __name__=='__main__':
    out=result()
    assert abs(irr(out['flows'],out['buy']*(1+BUY_FEE))-.18)<1e-10
    assert abs(irr(out['flows'],out['sell']*(1-SELL_FEE))-.04)<1e-10
    assert abs(sum(x['p']*x['equity'] for x in out['paths'])-out['expected_equity'])<1e-8
    assert abs(irr(out['flows'],out['strict_sell_price']*(1-SELL_FEE))-.02)<1e-10
    print(json.dumps(out,ensure_ascii=False,indent=2,default=str))
