"""杭氧股份。人民币亿元、亿股，原股一股，估值截止 2026-12-15。"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "skills/deep-valuation/scripts"))
from turnaround import evaluate_turnaround

S, FACE = 9.78359791, 11.363923
ORDINARY = 104.3142905482 - 1.0394250702
# 2026Q4 收入、毛利率、税销管研、双减值、财务和周转回收。
Q4 = ((47.5,.239,4.78,.38,.56,1.2), (44,.222,4.61,.52,.59,.6),
      (41.5,.205,4.58,.65,.65,-.4), (37.8,.188,4.45,.97,.68,-1.5))
# 气体量系数、参考价格下气体毛利率、制造负荷当量、每万方收入、
# 非空分制造、制造毛利率、液氧/氮/氩报价。报价单位元/吨。
SALES = (
    (1.102,.185,180,.338,6.0,.300,450,490,2200),
    (1.052,.177,174,.308,5.2,.282,420,450,1600),
    (1.019,.160,162,.294,4.8,.257,385,430,1100),
    (.960,.145,140,.260,4.7,.217,350,390, 750),
)
# 隔离初估的价量输入，用于同口径归因。
ORIGINAL = ((1.025,.195,233,.276), (1,.177,208,.265),
            (.98,.160,181,.254), (.945,.137,153,.240))
# 费用率、减值率、财务、所得税、少数、税后非经常、两次股息、
# 新增净周转、购建、净借款、外部股权出资。
FINANCE = (
    (.093,.008,2.18,.242,.105,.36,.43,.24,2.6,22.5,3.5,1.2),
    (.096,.011,2.35,.250,.103,.34,.35,.20,2.0,19.5,2.0,1.0),
    (.100,.0135,2.55,.255,.112,.32,.30,.10,3.8,16.5,0,.8),
    (.107,.026,2.98,.280,.180,.20,.15,0,5.8,14,-3,.6),
)
# 终点后气体、制造、减值率、新增资本回报、头两年净再投入。
NORMAL = ((.186,.291,.009,.110,7,5), (.176,.278,.011,.085,6,4),
          (.166,.263,.012,.060,4,3), (.150,.236,.018,.040,1,1))
NAMES = ("upside","normal","delay","failure")
WEIGHTS = (.20,.47,.23,.10)
CHANCE = (.62,.53,.38,.25)
# 低/高档依次为滚动扣非倍数，失败时改用减损后市净率。
MULT = ((20.290431,28.443096),(20.290431,25.430673),(12.376238,20.290431),(.52,.82))
INITIAL_MULT = ((10.5,16.5),(10,14.5),(9.5,13),(.52,.82))


# 行业报价与收入都取 2026H1。六月的单月均价只作口径误差对照。
H1 = (391,409,807)
JUNE = (480,497,951)


def project(i, *, old_ops=False, old_timing=False, cap=0, wc=0, argon=80,
            base=H1, gain=.70, transfer=.80, q4_change=0,
            spot=None, lag=0, erosion=0, margin=0, no_div=False, roll=True,
            stake=.86, broker=None, no_deposit=False):
    r4,m4,f4,bad4,fin4,release = Q4[i]
    vol,g0,u,price,petro,mm,ox,nit,ar = SALES[i]
    fees,bad,fin,t,nci,nr,d1,d2,dw,inv,debt,venture = FINANCE[i]
    keep = (1-t)*(1-nci)
    # 现货涨价单列，避免同时采用含涨价的毛利率。其他液体平均分配。
    gas = 116.4268069176*vol
    if old_ops:
        index,g0,u,price = ORIGINAL[i]
        gas *= index
        spread = 0
    else:
        m4 += (.009,.010,.010,.009)[i]+q4_change
        if spot is not None:
            ar = spot
        o0,n0,a0 = base
        spread = vol*(argon*(ar-a0)+(400-argon)/2*(ox-o0+nit-n0))/1e4
    gas_gp = gas*g0 + gain*spread - erosion
    gas += transfer*spread
    equip = (u-lag)*price+petro
    sales = gas+equip+4.1
    gross = gas_gp+equip*mm+4.1*.187+sales*margin
    inv += cap
    dw += wc
    if broker is not None:
        # 有利反例仅指定常态。机构只提供两年收入与归母。
        r4 = broker[0]-134.6507646968
        m4 = ((broker[1]-9.877129616-.09)/keep+f4+bad4+fin4-.09)/r4
        scale = broker[2]/sales
        gas, equip = gas*scale, equip*scale
        sales = broker[2]
        gross = (broker[3]-nr)/keep+sales*(fees+bad)+fin-.34
        gas_gp = gross-equip*mm-4.1*scale*.187
        dw += (scale-1)*26.74
        inv *= scale
        d1, d2 = round(broker[1]*.27/S,2), round(broker[3]*.14/S,2)
    if no_div:
        d1 = d2 = 0
    if not roll:
        debt = -24.2
    c4 = (r4*m4-f4-bad4-fin4+.09)*keep
    n4 = c4+.09
    core = (gross-sales*(fees+bad)-fin+.34)*keep
    net = core+nr
    quarters = [(r4,n4,c4)]
    for portion,delta,expense_share in zip((.23,.25,.27,.25),
                                           (0,-.008,.012,-.00496),(.24,.24,.255,.265)):
        cq = ((gross/sales+delta-bad)*sales*portion-sales*fees*expense_share+(.34-fin)/4)*keep
        quarters.append((sales*portion,cq+nr/4,cq))
    assert abs(sum(q[2] for q in quarters[1:])-core)<1e-8
    core9 = core-quarters[-1][2]
    cf4 = n4/(1-nci)+3.05+release-5.3-.50
    adjustment = 12.65-inv-dw-.2
    common_pre = net+stake*adjustment-venture
    common = common_pre+stake*debt
    group_pre = net/(1-nci)+adjustment
    # 净借款、两笔分红和外部股权投入假定均在截止日前发生。
    stub = 0 if old_timing else 16/365
    cash = (26.0446516+(0 if no_deposit else 6.4)+cf4+group_pre*(1-stub)
            +debt-venture-S*(d1+d2)-.60)
    book = ORDINARY+n4+net-S*(d1+d2)-(0 if old_timing else quarters[-1][1]*16/92)
    write = 0
    if i==3:
        write = .86*(.30*110.77+.25*10.92+.15*20.92)
        book -= write
    gm = gas_gp/gas
    g8,m8,b8,roi,re1,re2 = NORMAL[i]
    run = core+((g8-gm)*gas+(m8-mm)*equip+(bad-b8-margin)*sales)*keep
    return dict(state=NAMES[i], sales26=134.6507646968+r4, net26=9.877129616+n4,
                core26=9.3539617277+c4, gm4=m4, net9=core9+.75*nr, core9=core9,
                sales9=sales*.75, sales=sales, gas=gas, gas_gm=gm, equip=equip,
                spread=spread, gross=gross/sales, net=net, core=core, roll=core9+c4,
                quarters=quarters, cf4=cf4, pre=common_pre, common=common, cash=cash,
                group_pre=group_pre, dw=dw, inv=inv, debt=debt, write=write,
                book=book, run=run, first=d1, second=d2, div=d1+d2)


def worth(i, x, k, end_recovery, return_shift):
    start = book = x["book"]
    roi,re1,re2 = NORMAL[i][3:]
    result = 0
    for yr in range(1,13):
        persistence = min(1,(12-yr)/8)
        extra = x["run"]-k*start+(book-start)*(roi+return_shift-k)
        income = k*book+extra*persistence
        reinvest = re1 if yr==1 else re2 if yr==2 else max(0,income)*.18
        result += (income-reinvest)/(1+k)**yr
        book += reinvest
    return result + book*end_recovery/(1+k)**12


def build(weights=WEIGHTS, chance=CHANCE, k=.0808, cost=.0767, price=25.79,
          end_recovery=1, return_shift=0, old_market=False, multiple=None,
          convert="trigger", put=True, rescue=True, fee=0, tax_d=.10, **kw):
    cfg = dict(strategy="turnaround", grade="C", event="pending", reviewed=True,
               origin="2026-12-15", as_of="2026-12-15", quote_time="16:14:45",
               next_review="2027-01-31", end="2027-12-15", quote=price,
               shares_yi=S, cost=cost, buy_fee=.0003+fee, sell_fee=.0008+fee,
               dividend_tax=tax_d, paths=[])
    rows = []
    for i, weight in enumerate(weights):
        x = project(i, **kw)
        x.update(probability=weight, outcomes=[])
        rows.append(x)
        base = worth(i,x,k,end_recovery,return_shift)
        dps = x["div"]
        pay = [[day,x[key]] for day,key in (("2027-06-09","first"),("2027-09-30","second"))
               if x[key]>0]
        for j,q in enumerate((1-chance[i],chance[i])):
            mult = (INITIAL_MULT if old_market else MULT)[i][j]
            if i!=3 and multiple is not None:
                mult = multiple
            market = mult*(x["book"] if i==3 else x["core"] if old_market else x["roll"])
            owner = base
            shares = S
            conv = 25.47-dps
            cash = x["cash"]
            repayment = raised = 0
            original = market/S
            trigger = (original >= 1.30*conv if convert=="trigger"
                       else original > 1.08*conv if convert=="voluntary" else False)
            if trigger:
                action = "convert"
                shares += FACE/conv
                saved = FACE*1.08/1.025**(155/365)
                owner += saved
                market += saved
            elif put and original < .70*conv:
                # 假设低价维持满 30 日，终点附近回售。本金清偿同时消灭负债。
                action = "put"
                repayment = FACE*(1+.02*210/365)
                cash -= repayment
            else:
                action = "outstanding"
            if cash < 9:
                if rescue:
                    action = "issue"
                    raised = 9-cash
                    issue = min(.4*x["book"],.8*market)/S
                    shares += raised/(.95*issue)
                    owner += raised
                    market += raised
                    cash += raised
                else:
                    action = "no_funding"
                    owner = market = 0
            if old_market and kw.get("old_timing") and i==3 and j==0:
                raised = 3.6
                shares = S+raised/(.95*.4*x["book"]/S)
                owner,market = base+raised,mult*x["book"]+raised
                action = "initial_issue"
            x["outcomes"].append(dict(initial=original, action=action, shares=shares,
                owner=owner, terminal=market/shares, principal=repayment, raised=raised, cash=cash))
            cfg["paths"].append(dict(state=x["state"], weight=round(weight*q,10),
                shares_yi=round(shares,10), exit_yi=round(market,10),
                owner_yi=round(owner,10), dividends=pay))
    return cfg, rows


def stress():
    initial = dict(old_timing=True, old_market=True, convert="voluntary", put=False, k=.072, cost=.068)
    w = [.30,.55,.12,.03]
    better = [.80,.75,.55,.25]
    normal = [0,1,0,0]
    tests = dict(
        first=dict(old_ops=True,**initial), operations=initial,
        market_only=dict(old_ops=True), old_pricing=dict(old_market=True),
        early=dict(spot=2266), small=dict(argon=60), big=dict(argon=100),
        flat=dict(argon=0), weak=dict(spot=951), high_mix=dict(argon=76,spot=2266),
        june=dict(base=JUNE), june60=dict(base=JUNE,argon=60), retail=dict(argon=76),
        oilchem=dict(base=(388,409,772)), q3=dict(gain=.734929193),
        slow_price=dict(gain=.50,transfer=.60), full_price=dict(gain=.8,transfer=.88),
        low_gain=dict(gain=.60), lagged=dict(gain=.5), q4down=dict(q4_change=-.01),
        q4up=dict(q4_change=.01), half_share=dict(gain=.40),
        not_renewed=dict(roll=False,rescue=False),
        late=dict(lag=20), power=dict(erosion=1.9224), together=dict(lag=20,erosion=1.9224),
        credit=dict(wc=3,cap=4), no_deposit=dict(no_deposit=True),
        roll=dict(roll=False), cut_div=dict(roll=False,no_div=True),
        shut=dict(rescue=False), shut_roll=dict(rescue=False,roll=False,no_div=True),
        low_attrib=dict(stake=.75), high_attrib=dict(stake=.95),
        terminal_loss=dict(end_recovery=.5), worse_roi=dict(return_shift=-.03),
        lower=dict(k=.065,cost=.061), higher=dict(k=.096,cost=.092),
        no_convert=dict(convert="never"), optional=dict(convert="voluntary"),
        no_put=dict(put=False), no_div=dict(no_div=True), no_tax=dict(tax_d=0),
        liquidity=dict(fee=.005), lower_quote=dict(price=20.632), higher_quote=dict(price=30.948),
        conditional=dict(weights=normal), delay=dict(weights=[.20,.37,.33,.10]),
        failure=dict(weights=[.20,.37,.23,.20]), shift_all=dict(weights=[.43,.47,0,.10]),
        recent=dict(multiple=22.495718), unchanged=dict(multiple=22.587680),
        tick=dict(price=25.80), normal_cash=dict(weights=normal,multiple=1/.0808),
        normalized=dict(multiple=1/.0808),
        delayed=dict(weights=[.20,.465,.235,.10]),
        revised_cost=dict(old_ops=True,old_market=True,old_timing=True,convert="voluntary",put=False),
        timing=dict(old_timing=True), old_rate=dict(k=.072,cost=.068),
        soft=dict(chance=[0]*4), strong=dict(chance=[1]*4),
        before=dict(multiple=20.290431), history=dict(multiple=25.430673),
        alt=dict(weights=w,chance=better), wt=dict(weights=w), prob=dict(chance=better),
        broker=dict(weights=normal,broker=(177.5,13,203.7,15.9)),
    )
    return {name:brief(build(**a)[0]) for name,a in tests.items()}


def evaluate(cfg):
    out = evaluate_turnaround(cfg)
    return out.get("diagnostic", out)


def brief(cfg):
    q = evaluate(cfg)
    return [q["value"], q["terminal"], *q["prices"], q["irr"], q["hold"]]


def main():
    cfg, rows = build()
    path = HERE / "reassessment.json"
    if sys.argv[1:] == ["--input"]:
        print(json.dumps(cfg, ensure_ascii=False, indent=2, allow_nan=False))
        return
    if json.loads(path.read_text(encoding="utf-8")) != cfg:
        raise SystemExit("输入与经营假设不一致，请核对")
    print(json.dumps(dict(rows=rows, result=evaluate(cfg), stress=stress()),
                     ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
