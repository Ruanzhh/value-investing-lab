"""迅安科技。除每股金额、比率和日期外用万元、万股、万件当量。"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "skills/deep-valuation/scripts"))
from turnaround import evaluate_turnaround

S = 7397
# 依次为四季度收入/毛利率/固定费/财务，2027 两产品量价及毛利率，
# 固定费、变费率、损失率、财务费、权益法、税率、分红、周转、购建。
CASES = (
    ("upside", .19, 6200,.412,870, 0,88,254,3.50,1340,.401,.499,3250,.049,.007,  0,100,.12,.38,.235,1600),
    ("normal", .44, 5650,.396,870,35,81,248,3.02,1300,.383,.480,3150,.051,.009, 75, 85,.12,.35,.240,1320),
    ("delay",  .26, 5250,.374,855,60,74,241,2.70,1280,.360,.461,3050,.054,.012,160, 70,.12,.30,.280,1110),
    ("failure",.11, 4550,.350,840,90,60,230,2.40,1250,.310,.425,2800,.061,.028,210, 40,.14,.20,.345, 920),
)
CHANCE = (.65, .55, .35, .20)
MARKET = (25.574095, 23.623773, 20.690673, 20.690673)


def project(i, k=.0755, growth=True, cut=0, tax=0, gm=0, shock=0,
            cash_ratio=.75, extra_wc=0, extra_cap=0, date_fix=True, outside=False, forward=False, missing=0):
    (name,p,r4,m4,f4,fx4,u1,p1,u2,p2,m1,m2,F,v,l,fx,j,t,d,wc,I) = CASES[i]
    # 按成本重算面罩让价。一次性毛利冲击与永久损伤分开。
    t += tax
    c4 = (r4*(m4-.06)-f4-fx4-42.72)*.88+20
    e4 = c4+25
    R = u1*p1*(1-cut)+u2*p2
    G = u1*p1*(m1-cut)+u2*p2*m2+gm*R
    w0 = 4685.717277+5679.503299-5274.317028+900-508.541347
    # 外部仅取开源收入和归母。其余是显式补齐的反例，非机构逐季明细。
    if outside:
        r4, e4, R = 21000-17407.113179, 4600-3268.680724, 24300
        c4 = e4-25
        G = (5700-110-j)/(1-t)+R*(v+l)+F+fx+186.98
    if forward:
        R = 24300
        G = (5700-110-j)/(1-t)+R*(v+l)+F+fx+186.98
    r26 = 17407.113179+r4
    quarters = [(r4,e4,c4)]
    for qr,qf,dgm in zip((.24,.26,.25,.25),(.235,.244,.244,.277),(-.01,0,.0096,0)):
        c = (R*qr*(G/R+dgm-v-l)-F*qf-(fx+186.98)/4)*(1-t)+j/4
        quarters.append((R*qr,c+27.5,c))
    op = (G-R*(v+l)-F-fx-186.98)*(1-t)
    core, net = op+j, op+j+110
    assert abs(sum(q[2] for q in quarters[1:])-core) < 1e-7
    core9 = core-quarters[-1][2]
    roll = c4+core9
    vis = roll-20-.75*j
    w4, w27 = .24*r26, (wc+extra_wc)*R
    cf4 = e4-20+265+42.72-260-450-(w4-w0)
    cashflow = net-j+1050+186.98-I-extra_cap-450-(w27-w4)
    # 旧工程款视作上半年付清，除此外年度现金流按日均匀到账。
    remaining = (cashflow+450)*16/365 if date_fix else 0
    cash = 13774.645+cf4+cashflow-remaining-d*S
    reserve = 350+max(3500,(R-G+F+v*R)/6)
    spare = cash-reserve-missing
    asset = spare+(288,288,240,145)[i]
    g, roi, n = ((.06,.22,3),(.03,.16,3),(0,.10,0),(0,.10,0))[i]
    sustained = op-shock
    premium = sum(sustained*((1+g)/(1+k))**t*g*(1/k-1/roi)
                  for t in range(n)) if growth else 0
    owner = asset+sustained/k+premium
    if name == "failure":
        release = .50*w27+.20*11786.61+reserve-2800
        owner = asset+sustained*(1-(1+k)**-6)/k+release/(1+k)**6
    soft = max(0,vis/.0755)+spare*cash_ratio
    strong = roll*MARKET[i]
    return dict(state=name, probability=p, sales26=r26, core26=3187.007822+c4,
                net26=3268.680724+e4, quarters=quarters, sales9=R*.75,
                net9=core9+82.5, core9=core9, sales=R, gross=G/R, core=core, net=net,
                op=op, roll=roll, vis=vis, w4=w4, w27=w27, cf4=cf4, cf=cashflow,
                remaining=remaining, cash=cash, reserve=reserve, spare=spare,
                div=d, premium=premium, owner=owner, soft=soft, strong=strong)


def build(chance=CHANCE, weights=None, market=None, cost=.0683, price=11.30,
          tax_d=.10, fee=0, prior=False, **kw):
    cfg = dict(strategy="turnaround", grade="C", event="pending", reviewed=True,
               origin="2026-12-15", as_of="2026-12-15", quote_time="15:32:35",
               next_review="2027-02-28", end="2027-12-15", quote=price,
               shares_yi=S/1e4, cost=cost, buy_fee=.0003+fee, sell_fee=.0008+fee,
               dividend_tax=tax_d, paths=[])
    rows = []
    for i in range(4):
        r = project(i, **kw)
        rows.append(r)
        wt = r["probability"] if weights is None else weights[i]
        for high, q in enumerate((1-chance[i], chance[i])):
            if prior:
                m = ((11,16),(10,14),(9,13),(7,11))[i][high]
                eq = r["op"]*m + (.75,1)[high]*r["spare"]
            elif market is not None:
                eq = r["roll"]*market
            else:
                eq = r["strong"] if high else r["soft"]
            cfg["paths"].append(dict(state=r["state"], weight=round(wt*q, 10),
                shares_yi=S/1e4, exit_yi=round(eq/1e4, 10),
                owner_yi=round(r["owner"]/1e4, 10), dividends=[["2027-05-31",r["div"]]]))
    return cfg, rows


def stress():
    tests = dict(
        first=dict(prior=True, date_fix=False, cost=.0616), dated=dict(prior=True),
        low_k=dict(k=.065, cost=.05), high_k=dict(k=.09, cost=.08),
        no_growth=dict(growth=False), no_tax=dict(tax_d=0), illiquid=dict(fee=.01),
        no_rerating=dict(chance=[0]*4), history=dict(chance=[1]*4),
        stable=dict(market=20.690673), peak=dict(market=25.574095),
        dec24=dict(market=23.623773), recent=dict(market=26.663084),
        split=dict(chance=[1,1,0,0]), shift_all=dict(weights=[.45,.44,0,.11]),
        miss=dict(weights=[.19,.34,.26,.21]), recognition=dict(chance=[.55,.45,.25,.10]),
        delay=dict(weights=[.19,.34,.36,.11]), no_relief=dict(tax=.10),
        squeeze=dict(cut=.05), cash_lag=dict(extra_wc=.06,extra_cap=500),
        both=dict(cut=.05,extra_wc=.06,extra_cap=500),
        permanent=dict(shock=200), gross_margin=dict(gm=-.01),
        full_cash=dict(cash_ratio=1), quote_down=dict(price=9.04), quote_up=dict(price=13.56),
        forward=dict(forward=True,weights=[0,1,0,0]),
        earmark=dict(missing=390), unconfirmed=dict(chance=[0]*4,weights=[0,1,0,0]),
        broker=dict(outside=True,weights=[0,1,0,0]),
        fast=dict(weights=[1,0,0,0]), normal=dict(weights=[0,1,0,0]),
        rebound=dict(weights=[.4,.5,.08,.02], chance=[.8,.75,.50,.2]),
        fast_only=dict(weights=[.4,.5,.08,.02]), demand_only=dict(chance=[.8,.75,.50,.2]),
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
