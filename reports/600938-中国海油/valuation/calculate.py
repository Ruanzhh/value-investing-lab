from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'skills/deep-valuation/scripts'))
from cashflows import run, END

N=475.29953984
# 百万桶当量、实际油价、桶油成本、资本支出、留存税后斜率、分配、终端成本、年限
states=[
    ([780,765,750],[59,55,55],33,1080,.60,.4,.115,14),
    ([810,825,840],[80,75,72],30.5,1210,.62,.46,.095,22),
    ([810,825,840],[80,75,72],30.5,1210,.62,.46,.115,22),
    ([820,845,870],[94,90,85],30,1320,.57,.5,.095,24)]


def model(i, oil=0, spend=0, dk=0, life=0, curve=False, opening=1, gas=0, fx=0, interest=.0125, haircut=0, slope=0, dc=0):
    vols,prices,cost,budget,tax,d,k,h=states[i]
    # 2026全年归母1591.18，折算约386.54亿元已除中期
    cash={'2027-07-15':1591.18*.455/N-.81324}
    # 以9月末货币资金为起点，扣已除息与预计末息，留足经营资金
    reserve=(3295.05+68.26-385.58-400-25.01+400-95-cash['2027-07-15']*N)*opening
    ledger=[]
    for t,(v,p) in enumerate(zip(vols,prices),1):
        price=p+oil+([2.5,0,0][t-1] if curve else 0)
        # 以2025净利扣现金利息为起点，负向价差少缴特别收益金
        e=v/777.3*(1190*6.60/6.98+(.60*min(0,price-66.47)+(tax+slope)*max(0,price-66.47))*599.7*.066
                    -(cost+dc-27.9)*777.3*.066*.75)
        e+=v*(1.29*gas*.066*.73+(.78*price+1.29*8.13)*fx*.0073)
        reinvest=budget+spend-v*1.13
        income=reserve*interest
        free=e-reinvest
        div=min((.45 if t==1 and i==0 else d)*(e+income),max(0,free+reserve+income))
        reserve+=free+income-div
        cash[f'{2026+t}-10-15']=.53*div/N
        if t<3:
            cash[f'{2027+t}-07-15']=.47*div/N
        ledger.append([price,v,e,reinvest,free,div,reserve,income])
    factor=(1-(1+k+dk)**(-h-life))/(k+dk)
    total=free*factor+reserve*(1-haircut)+div*.47/(1+k+dk)**.59
    cash[END]=total/N
    return dict(cash=cash,total=total,earnings=e,ledger=ledger,pe=total/e)


if __name__=='__main__':
    run(model,[.25,.45,.13,.17],28.82,.10,N,dict(
        price=dict(oil=-6),budget=dict(spend=100),joint=dict(oil=-6,spend=100),
        good=dict(curve=True),high=dict(oil=8),cost=dict(dk=.01),
        drag=dict(dc=1.5,slope=-.11),discount=dict(haircut=.2),nointerest=dict(interest=0),nocash=dict(opening=0),fx=dict(fx=-.3),gas=dict(gas=-1),shorter=dict(life=-5),risk=dict(weights=[.35,.35,.13,.17])))
