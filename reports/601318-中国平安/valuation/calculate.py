from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'skills/deep-valuation/scripts'))
from cashflows import run, END, years

N=181.07641995
# 寿险、财险、银行、其他净额、投资偏差、利润增长率、实际派息率、稳态增长/回报/成本
states=[
    (920,130,250,-90,-.0075,-.01,.32,.01,.018,.12),
    (1040,190,285,-65,-.0025,.035,.37,.03,.055,.10),
    (1040,190,285,-65,-.0025,.035,.37,.03,.055,.12),
    (1130,230,305,-25,0,.05,.39,.04,.082,.092)]


def model(i,shock=0,life=0,dk=0,dr=0,convert=True, capacity=.405, capped=False):
    l,p,b,x,s,a,d,g,r,k=states[i]
    cash={'2027-06-15':1.75}
    ledger=[]
    n=N
    for t in (1,2,3):
        e=(l+life+p+b+x+68300*(s+shock)*.45)*(1+a)**(t-1)
        if t==3 and (not convert or i==0):
            e-=245*(.035-.00875)*.75
        upstream=e*capacity
        div=min(e*d,upstream-45)
        if t==3 and convert and i:
            n+=7.09072392 + (2.29560975 if i==3 else 0)
        cash[f'{2026+t}-09-10']=div*.36/n
        if t<3:
            cash[f'{2027+t}-06-15']=div*.64/n
        ledger.append([e,upstream,div,n])
    h=1+k+dk
    def df(day):
        return h**(years(END)-years(day))
    payout=min(1-g/(r+dr),capacity-45/(e*(1+g)),div/e if capped else 1)
    # 2030年港元债到期，未转股按续借3.5%，税盾25%
    continuation=e*(1+g)
    if i!=3 or not convert:
        continuation-=100*.035*.75
    payout=min(payout,capacity-45/continuation)
    pe=continuation/e*payout*(.36*df('2030-09-10')+.64*df('2031-06-15'))/(1-(1+g)/h)
    total=e*pe+div*.64*df('2030-06-15')
    cash[END]=total/n
    return dict(cash=cash,total=total,earnings=e,ledger=ledger,pe=pe)


if __name__=='__main__':
    run(model,[.23,.45,.15,.17],54.98,.105,N,dict(
        investment=dict(shock=-.0025),life=dict(life=-100),
        joint=dict(shock=-.0025,life=-100),good=dict(shock=.0025,life=60),
        cost=dict(dk=.01),returns=dict(dr=-.003),risk=dict(weights=[.33,.35,.15,.17]),
        recover=dict(capacity=.46,shock=.0025),history=dict(capacity=.4724),cap=dict(capped=True),up=dict(capacity=.46),debt=dict(convert=False)))

# 上方函数保留为历史基准。以下用新单、承保、银行、母公司资金和回售条款推导。
def parent(m, state, data, **shock):
    from datetime import date
    n, cash, csm = N, sum(m['balance'].values()), m['csm']
    cash += shock.get('cash_delta',0)
    pay, ledger = {}, []
    unfinanced = cash
    risk, annual = 0., state['first_final']
    bonds = m['bonds']
    split = m['interim']
    capital, minimum = m['life_capital'], m['minimum']
    for i in range(3):
        new = state['new']*(1+state['new_growth'])**i
        base = csm*(1+m['accretion'])+new
        release = base*m['release']
        csm = base-release+state['experience'][i]
        service = state['investment']*(1+state['investment_growth'])**i
        variance = m['assets']*(state['gap']+shock.get('gap',0))*m['pass_through']
        life = (release+state['other_life']+service)*m['life_claim']+variance
        premium = m['premium']*(1+state['pc_growth'])**i
        pc = (premium*(1-state['combined'])+
              (state['pc_income']-m['pc_cost'])*(1+state['pc_growth'])**i)*m['pc_claim']
        bank = m['bank']*(1+state['bank_growth'])**(i+1)
        gross = (life*(state['remit']+shock.get('remit',0))
                 +pc*m['pc_div']+bank*m['bank_div']+state['other_div'])
        final, start = annual, cash
        interest = risk
        repay = issue = 0.
        converted = shock.get('convert',state['convert'])
        if i < 2:
            principal, increment, coupon, part_year = bonds[i]
            if converted[i]:
                # 利息节省。发行不带来第二笔募集资金。
                delta = principal * coupon * .75
                issue = increment * (1+state['reset'][i])
            else:
                repay = principal
                delta = principal * (coupon-m['refinance']) * .75
            risk += delta
            interest += delta * part_year
        if i == 1:
            n += issue   # 港元券按6月11日结算，假设赶在年度登记前
        pay[m['dates'][i][0]] = final/n
        if i == 0:
            n += issue   # 美元券按7月22日结算
        profit = life+pc+bank+state['other']+interest
        if 'external' in state:
            # 只让有上缴来源的利润增加派息，不把资产重估全额当现金。
            extra = state['external'][i]-profit
            profit += extra
            gross += extra*shock.get('extra_remit',state['extra_remit'])
        # 寿险单体实际资本净生成与最低资本分开，寿健分部上缴中另含健康、养老。
        minimum *= 1 + state['capital_growth'] + shock.get('minimum_shift',0)
        generation = life * (state['generation']+shock.get('capital_gain',0))
        life_paid = max(0,life*(state['remit']+shock.get('remit',0))-m['non_life_div'])/m['life_ownership']
        before = capital+generation-life_paid
        injection = max(0,(m['buffer']+shock.get('buffer_change',0))*minimum-before)
        capital = before+injection
        net = gross-m['expenses']-injection+interest
        annual = max(0, min(profit*state['payout'],net))
        interim, annual = annual*split, annual*(1-split)
        paid = final+interim
        pay[m['dates'][i][1]] = interim/n
        cash += net-paid
        # 未能置换的边界。半年可上缴比例取50%，六月与七月义务先于下半年收入。
        # 当年沿用原利息和分红，未计不再续借的利息节约，衡量维持原分配所需的流动性。
        trough = unfinanced + net*.5-final-repay
        september = unfinanced + net*.8-paid-repay
        unfinanced += net-paid-repay
        ledger.append(dict(life=life, pc=pc, bank=bank, csm=csm, nb=new, profit=profit,
                           operating=profit, gross=gross, available=net, paid=paid,
                           attributable=annual+interim, opening=start, balance=cash, shares=n,
                           interest=interest, capital=capital, minimum=minimum, generated=generation,
                           life_paid=life_paid, injection=injection, rolled=repay, no_roll=unfinanced, mid_gap=max(0,-trough),
                           mid_cash=start+net*.5-final, sep_gap=max(0,-september),
                           sep_cash=start+net*.8-paid, late_need=max(0,paid-start-net*.5)))
    # 已获利、尚未派发的2029年末期单列。以后按可上缴比例和留存回报增长。
    def terminal(k, *, delay=0, mature=False, extend=0, flat=False):
        def df(d):
            fraction = (date.fromisoformat(d)-date.fromisoformat(data['end'])).days / data['days']
            return (1+k)**(-fraction)
        # 显性期中的一次补资不永续化。期后资本最低额随业务同速增长。
        r = k if mature else state['return_on_retained']+shock.get('dr',0)
        trend = 0 if flat else state['mature_growth']+shock.get('trend',0)
        pre = net+injection
        required = (m['buffer']+shock.get('buffer_change',0))*minimum
        p_max = min(state['payout'], pre/profit)
        def affordable(g):
            return min(p_max, (pre+generation-life_paid-required*g/(1+g))/profit)
        # 求最大可支持的增速，同时不把留存资本当作可直接分配的股息。
        g = trend
        if g > (1-affordable(g))*r:
            assert profit > required*r
            # 稳态的新增资本以本年末存量为基数，分配率分母用下一年利润。
            lo, hi = 0., trend
            for _ in range(48):
                mid = (lo+hi)/2
                if mid <= r*(1-affordable(mid)):
                    lo = mid
                else:
                    hi = mid
            g = lo
        p = affordable(g)
        assert 0 < p < 1 and 0 <= g < k and g <= trend+1e-9 and g <= r*(1-p)+1e-9
        # 显性期末利润恢复较慢，给留存回报三年过渡；长期不另加母公司结余。
        achieved = (profit-ledger[-2]['operating'])/(ledger[-2]['operating']-ledger[-2]['attributable'])
        start = min(g,max(0,achieved)*(1-p))
        years = 3+extend
        income, pv = 1., 0.
        stream = split*df('2030-09-10')+(1-split)*df('2031-06-16')
        for j in range(years):
            step = start+(g-start)*j/years
            income *= 1+step
            pv += income*p*stream/(1+k)**j
        pe = pv + income*p*(1+g)*stream/(1-(1+g)/(1+k))/(1+k)**years
        ledger[-1].update(steady_payout=p, steady_growth=g, effective_r=g/(1-p), first_growth=start)
        return pe/(1+k)**delay, annual*df('2030-06-17')
    return ledger, pay, terminal
