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
