from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'skills/deep-valuation/scripts'))
from cashflows import run, END, years

N = 252.19845601
# 生息资产增速、息差、年信用费用/贷款、非息增速、成本后保留、派息、稳定增长、增量回报、终端成本
states = [
    (.025,.0160,.0110,-.02,.64,.30,.015,.032,.115),
    (.05,.0180,.0078,.04,.665,.35,.035,.063,.09),
    (.05,.0180,.0078,.04,.665,.35,.035,.063,.11),
    (.06,.0190,.0065,.07,.675,.40,.04,.082,.088)]


def model(i, spread=0, credit=0, dk=0, dr=0, release=False):
    a,m,c,f,h,d,g,r,k = states[i]
    # 2026全年归母1540，永续及优先股扣46.377
    cash={'2027-01-05':1.043,'2027-07-10':1493.623*.35/N-1.043}
    ledger=[]
    core=11498.67 - 1493.623*.35
    for t in (1,2,3):
        scale=125000*(1+a)**t
        rev=scale*(m+spread)+1260*(1+f)**t
        loss=74530*(1+a)**t*(c+credit)
        e=(rev*h-loss)*.843-41.785
        need=79900*(1+a)**t*.13
        div=min(d*e,max(0,core+e-need))
        core+=e-div
        ledger.append([rev,loss,e,div,core,need])
        if t<3:
            cash[f'{2027+t}-01-05']=div*.5/N
            cash[f'{2027+t}-07-10']=div*.5/N

    # 普通股实际派付受资本和管理层政策两重限制
    h=1+k+dk
    def factor(y):
        return sum(.5/h**(years(str(y)+day)-years(END)) for day in ('-01-05','-07-10'))
    payout=min(1-g/(r+dr),1 if release else div/e)
    pe=(1+g)*payout*factor(2031)/(1-(1+g)/h)
    total=e*pe+div*factor(2030)
    cash[END]=total/N
    return dict(cash=cash,total=total,earnings=e,ledger=ledger,pe=pe)


if __name__=='__main__':
    run(model,[.2,.5,.15,.15],42.51,.09,N,dict(
        credit=dict(credit=.0015), spread=dict(spread=-.001),
        joint=dict(spread=-.001,credit=.0015), good=dict(spread=.0003,credit=-.0006),
        release=dict(release=True),cost=dict(dk=.01),returns=dict(dr=-.012),risk=dict(weights=[.3,.4,.15,.15])))
