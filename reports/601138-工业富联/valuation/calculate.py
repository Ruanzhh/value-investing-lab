from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'skills/deep-valuation/scripts'))
from cashflows import run, END

N=198.28258931
# 年营收，归母利润率，新增营运资本/增收、净设备投入/增收、成熟增速、回报、成本
states=[
    ([13900,13200,13500],.028,.18,.03,.01,.11,.135),
    ([16800,19300,20800],.041,.122,.025,.03,.155,.108),
    ([16800,19300,20800],.041,.122,.025,.03,.155,.133),
    ([18500,22900,25800],.045,.103,.023,.03,.19,.105)]


def model(i, margin=0, wc=0, dk=0, dr=0, strong=False, global_cost=False):
    sales,m,w,q,g,r,k=states[i]
    if global_cost:
        k=[.095,.085,.10,.085][i]
    cash={'2027-01-15':.67,'2027-07-25':(590*.48-.67*N)/N}
    reserve=-590*.48
    prev=13750
    ledger=[]
    for t,s in enumerate(sales,1):
        if strong:
            s*=1.08
        delta=max(0,s-prev)
        need=delta*(w+wc+q)
        # 增长垫款由存量现金过桥，净额为负部分按3%计入额外资本成本
        e=s*(m+margin)-max(0,-reserve)*.03
        free=e-need
        div=min(e*.48,max(0,free+reserve+500))
        reserve+=free-div
        if t<3:
            cash[f'{2027+t}-01-15']=div*.46/N
            cash[f'{2027+t}-07-25']=div*.54/N
        ledger.append([s,e,need,free,div,reserve])
        prev=s
    # 两年过渡到成熟期。保留资金缺口，存量盈余不加第二遍
    bridge=0
    for t,rate in enumerate([(sales[-1]/sales[-2]-1+g)/2,g],1):
        new=prev*(1+rate)
        flow=new*(m+margin)-(new-prev)*(w+wc+q)
        bridge+=flow/(1+k+dk)**t
        prev=new
    pe=(1+g)*(1-g/(r+dr))/(k+dk-g)
    total=bridge+prev*(m+margin)*pe/(1+k+dk)**2+reserve+div/(1+k+dk)**.32
    cash[END]=total/N
    return dict(cash=cash,total=total,earnings=e,ledger=ledger,pe=pe)


if __name__=='__main__':
    run(model,[.24,.41,.15,.20],36.98,.115,N,dict(
        price=dict(margin=-.004),cash=dict(wc=.04),joint=dict(margin=-.004,wc=.04),
        abroad=dict(global_cost=True),good=dict(strong=True,margin=.002),cost=dict(dk=.01),returns=dict(dr=-.03),
        risk=dict(weights=[.34,.31,.15,.2])))
