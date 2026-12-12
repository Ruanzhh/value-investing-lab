"""标准库复算；金额亿元，股数为股，分配为所属年度次年支付。"""
from pathlib import Path
from datetime import date
import json
from math import isclose, isfinite
BASE = Path(__file__).resolve().parent
I = json.loads((BASE / 'inputs.json').read_text())
def years(d): return (date.fromisoformat(d)-date.fromisoformat(I['as_of'])).days/365.0
T=years(I['terminal_date']); ts=[years(d) for d in I['distribution_dates']]
S=I['terminal_shares']/1e8; S0=I['current_shares']/1e8
bf,sf,tax=I['buy_fee'],I['sell_fee'],I['dividend_tax']
def pv(ds,v,r,delay=0): return sum(d/(1+r)**t for d,t in zip(ds,ts))+v*(1-sf)/(1+r)**(T+delay)
def irr(price,ds,v,delay=0):
    cost = price * (1 + bf)
    flows = [*ds, v * (1 - sf)]
    if not (isfinite(cost) and cost > 0 and len(ds) == len(ts) and min(*ts, T + delay) > 0
            and any(flows) and all(isfinite(x) and x >= 0 for x in flows)):
        raise ValueError("IRR 需要正成本和非负、非全零的未来现金流")
    lo, hi = -.95, 5.
    for _ in range(64):
        if pv(ds, v, lo, delay) < cost:
            lo = (lo - 1) / 2
            if lo == -1:
                raise ValueError("IRR 过于接近 -100%")
        elif pv(ds, v, hi, delay) > cost:
            hi *= 2
        else:
            break
    else:
        raise ValueError("未能确定 IRR 求解区间")
    for _ in range(160):
        mid = (lo + hi) / 2
        if pv(ds, v, mid, delay) > cost:
            lo = mid
        else:
            hi = mid
    result = (lo + hi) / 2
    if not isclose(pv(ds, v, result, delay), cost, rel_tol=1e-9):
        raise ValueError("IRR 回代未通过")
    return result

def metrics(price,ds,v,delay=0):
 return {'irr':irr(price,ds,v,delay),'total_return':(sum(ds)+v*(1-sf))/(price*(1+bf))-1}
assert abs(sum(s['p'] for s in I['scenarios'])-1)<1e-10
paths=[]
for x in I['scenarios']:
 divs=[x['profit_2026']*x['payout'][0],x['profit'][0]*x['payout'][1],x['profit'][1]*x['payout'][2]]
 extra=max(I['first_dividend_floor']-divs[0],0)
 divs[0]+=extra
 first_shares=I['first_distribution_shares']/1e8
 assert I['terminal_shares']==I['first_distribution_shares']-I['planned_cancellation']
 ds=[divs[0]/first_shares*(1-tax)]+[d/S*(1-tax) for d in divs[1:]]
 # 额外股息占用原已由整体PE计价的资产，扣除本金及至到期日的利息。
 val=x['profit'][-1]*x['pe']-extra*(1+I['retained_cash_after_tax_yield'])**(T-ts[0])
 v=val/S
 fcfe=[n+da-cap-wc-lease-gap for n,da,cap,wc,lease,gap in zip(x['profit'],x['da'],x['capex'],x['wc'],x['lease_adjust'],x['associate_cash_gap'])]
 paths.append({'name':x['name'],'p':x['p'],'profit_2029':x['profit'][-1],'value':val,'terminal_price':v,'dividend_total':divs,'dividend_ps':ds,'fcfe':fcfe,'retained_cash':sum(fcfe)-sum(divs),'at_reference':metrics(I['reference_price'],ds,v)})
eds=[sum(x['p']*x['dividend_ps'][j] for x in paths) for j in range(3)]
ev=sum(x['p']*x['terminal_price'] for x in paths); ep=sum(x['p']*x['profit_2029'] for x in paths)
buy=pv(eds,ev,.18)/(1+bf); sell=pv(eds,ev,.04)/(1-sf)
strict_sell = pv(eds, ev, .02) / (1-sf)
for x in paths: x['at_buy']=metrics(buy,x['dividend_ps'],x['terminal_price'])
# 替代资产处理仅用于敏感性，既去掉利息资本化也计现金，避免双计。
cash_uplift=0
for raw,x in zip(I['scenarios'],paths):
 net_cash=x['retained_cash']-I['capital_allocation_reserve']
 positive=max(0,net_cash)
 adjustment=positive*(1-I['retained_cash_after_tax_yield']*raw['pe'])
 cash_uplift+=x['p']*adjustment
 x['cash_after_reserve']=net_cash
 x['alternative_cash_asset_adjustment']=adjustment
 x['attribution_tests']={}
 for error in I['attribution_error_rates']:
  gross=[sum(a) for a in zip(raw['da'],raw['capex'],raw['wc'],raw['lease_adjust'],raw['associate_cash_gap'])]
  conservative=[f-error*g for f,g in zip(x['fcfe'],gross)]
  x['attribution_tests'][str(error)]={'fcfe_gross_adverse':conservative,'cash_after_dividends_and_reserve':sum(conservative)-sum(x['dividend_total'])-I['capital_allocation_reserve']}
# 固定期间分配，反推期末价值；不把两者都随利润调整。
def required_value(price,r):return (price*(1+bf)-sum(d/(1+r)**t for d,t in zip(eds,ts)))*(1+r)**T/(1-sf)*S
sens={}
for delta in [-2,-1,1,2]:
 vv=ev+delta*ep/S
 sens['pe_shift_'+str(delta)]=pv(eds,vv,.18)/(1+bf)
# 把温和修复10个百分点转到不利路径
alt=[.35,.20,.35,.10]
ads=[sum(p*x['dividend_ps'][j] for p,x in zip(alt,paths)) for j in range(3)]
av=sum(p*x['terminal_price'] for p,x in zip(alt,paths))
sens['retained_cash_separate_net_of_interest']=pv(eds,ev+cash_uplift/S,.18)/(1+bf)
sens['bear_probability_plus_10pp']=pv(ads,av,.18)/(1+bf)
sens['all_dividends_tax_20pct']=pv([d*.8 for d in eds],ev,.18)/(1+bf)
sens['dilution_2pct']=pv([d/1.02 for d in eds],ev/1.02,.18)/(1+bf)
R={'alternative_retained_cash_value_uplift':cash_uplift,'expected_profit_2029':ep,'expected_value':ev*S,'expected_terminal_price':ev,'expected_dividend_ps':eds,'buy':buy,'buy_equiv_cap':buy*S0,'sell':sell,'sell_equiv_cap':sell*S0,'reference_equiv_cap':I['reference_price']*S0,'at_reference':metrics(I['reference_price'],eds,ev),'at_buy':metrics(buy,eds,ev),'delay_1yr_reference':metrics(I['reference_price'],eds,ev,1),'delay_1yr_buy':metrics(buy,eds,ev,1),'required_value_18pct_reference':required_value(I['reference_price'],.18),'required_value_break_even_reference':required_value(I['reference_price'],0),'required_value_break_even_buy':required_value(buy,0),'sensitivity_buy':sens,'paths':paths}
R['holding_irr']=irr(I['reference_price']*(1-sf)/(1+bf),eds,ev)
assert abs(pv(eds,ev,.02)-strict_sell*(1-sf))<1e-9
assert abs(R['at_buy']['irr']-.18)<1e-9
R['strict_sell_price'] = strict_sell
R['strict_sell_market_cap'] = strict_sell * S0
assert abs(pv(eds,ev,.04)-sell*(1-sf))<1e-9
(BASE/'results.json').write_text(json.dumps(R,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(R,ensure_ascii=False,indent=2))
