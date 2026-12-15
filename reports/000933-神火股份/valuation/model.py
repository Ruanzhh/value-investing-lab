"""神火股份困境反转。单位为亿元、亿股、万吨和元/吨，利率用小数。"""
from datetime import date
import json
from math import isclose
from pathlib import Path
from statistics import mean, median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "skills/deep-valuation/scripts"))
from turnaround import evaluate_turnaround


START = date(2026, 12, 15)
END = date(2027, 12, 15)
DIV = date(2027, 5, 31)  # 估计付款日
T = (END - START).days / 365.25
TD = (DIV - START).days / 365.25
STUB = 16 / 365.25
F = 76 / 92  # 2027Q4 中已过的部分
S = 22.49004399
DISTR_SH = S - .01570860  # 尚未转出的库存股，按余股不参与本次分红
Y9 = 74.8678468103
BANK = 93.4030743531 + 11.1044200181
OPEN = 119.7640545177
SUB = 20.5216399529  # 中报其他应付款中的借款，三季末沿用
REC = 1.91538585
MINORITY_DUE = 1.3504290426
BOOK = 303.3996177953
BUFFER = 30
LONG = 16.6335
LEVER = 1 + .75 * (BANK + LONG + SUB + .081 - (OPEN - BUFFER)) / BOOK
BETA = (.9 * 1.40178 + .1 * .96744) * LEVER
K = .010934 - .005614592162 + BETA * .042 + .0087278584
KT = K + .015077 - .010934
IDLE = .010934
PAY = (17.86867 + 17.9177 + 17.9896) / (40.0536 + 43.0678 + 59.0539)


# 12 月 15 日或之前最后交易日。仅使用当时已披露的分母。
# 年、收盘、股本、前三季归母、年报单列第四季归母（仅用于下一年滚动）
HISTORY = [
    (2020, 7.53, 19.005, 4.9274908922, -1.3442610269),
    (2021, 8.79, 22.50986609, 22.9925479195, 9.3484774815),
    (2022, 16.45, 22.50986609, 58.5496778502, 17.1623501414),
    (2023, 15.24, 22.50986609, 41.0263511571, 14.6951692968),
    (2024, 17.34, 22.49350569, 35.3838496561, 7.683943302),
    (2025, 25.68, 22.49004399, 34.8970744363, 5.1565174142),
]
MULT = sorted(price * shares / (nine + HISTORY[i-1][4])
              for i, (_, price, shares, nine, _) in enumerate(HISTORY) if i)
LOW, MID, HIGH = MULT[1:4]

# 各三季末短借、年内到期非流动、长借，货币资金、现金等价物、月经营付现和滚动净利息。
# 仅作偿债后估值变化的反证。2021 产能变化过渡期，退出替代使用 2022 至 2025 年。
FUNDING = [
    (150.3277, 20.8791, 33.8467, 94.0828, 29.5711, 248.0419/9, 6.1063-1.3494+14.1627-2.1396-12.3289+.73),
    (210.6227, 15.5702, 41.6923, 179.88, 43.0327, 236.0798/9, 3.1978-2.5976+9.5635-2.4849-6.1063+1.3494),
    (141.8911, 10.1921, 33.672, 98.7589, 40.2119, 240.5055/9, 3.9841-2.7069+5.1696-4.9572-3.1978+2.5976),
    (125.9177, 16.2425, 33.48, 101.7325, 61.571, 273.9469/9, 2.622-1.3621+4.5548-4.2601-3.9841+2.7069),
]


OTHER = [13.575177, 14.298433, 17.612459, 18.284716]  # 中报其他应付款中的借款


# 2022–26 年半年报在货币资金以外列报的定存及利息，三季末是否仍在仅检验边界。
TERM = [8.14126, 14.29624, 20.50328, 27.9941, 8.23132]


def operating_multiples(cce, include_term=False):
    data = []
    for i, (short, due, long, money, available, month, net) in enumerate(FUNDING, 2):
        _, price, shares, nine, _ = HISTORY[i]
        ttm = nine + HISTORY[i-1][4]
        debt = short + due + long + OTHER[i-2] - (available if cce else money) + month
        if include_term:
            debt -= TERM[i-2]
        data.append((price * shares + .8*debt) / (ttm + .64*net))
    return data


# 上半年含税铝、氧化铝代理，按两地子公司归母桥还原吨利润
AL0 = mean([23808, 24762, 25145, 24573, 24426, 23810])
AO0 = mean([2812, 2836, 2901, 2765, 2648, 2759])
XJ = 26.425027 / 40 * 10000 / .75
YN = 30.871801 / 45 * 10000 / .85
REST = (47.813773054 - 26.425027 - 30.871801 * .5825 - (4.6089802639 - 1.0775664289)) * 2
DEP = (8.1595698071 + .5650628172) * 2
RATIO = 1 - 5.8854904347 / (DEP / 2) * (90 / 170) * .4175
MAINT = ((168.3678906384 / 35 + 4.335226588 / 7 + 36.2083102462 / 20
          + 147.4115464612 / 15 + 2.0970620079 / 10) * .97 + 1.13)

# 经营概率、市场上档条件概率、铝、氧化铝、煤吨毛利、云南量、煤量、单位其他成本增量、
# 额外损耗、分红率、营运占用、项目付现、其中股权投资、回收率、额外代偿
CASES = {
'upside': (.15,.75, [21100,22400,23200,23300], [2570,2580,2640,2680],
           [380,370,365,350],90,720,-50,.5,.40,3,9,5,.95,0),
'normal': (.45,.60, [19600,20100,20500,20700], [2630,2670,2710,2750],
           [300,280,250,225],89,695,0,1.2,.35,0,7,4,.85,0),
'delay':  (.30,.35, [18900,18600,18900,19200], [2700,2770,2840,2900],
           [255,210,170,150],85,670,140,2.5,.30,3,6,4,.7,0),
'failure':(.10,.20, [17700,17200,16800,17300], [3000,3150,3020,2880],
           [160,100,80,60],72,630,400,5,0,8,4,3,.5,4)
}


def tax(x, rate):
    return x - max(x, 0) * rate


def op(al, ao, gp, y=90, c=695, cost=0, loss=0, post=False, x=80, drag=120):
    # 季度条件对应的年率。停产仍承担固定成本，亏损无当期税盾。
    margin = ((al - AL0) - 1.92 * (ao - AO0)) / 1.13 - cost
    xin = tax((XJ + margin) * x / 1e4, .25)
    yn = tax(((YN + margin) * y - (90 - y) * 1200) / 1e4, .25 if post else .15)
    coal = tax((gp - drag) * c / 1e4, .25)
    owner = xin + yn * .5825 + coal + REST - loss
    return dict(al=al, ao=ao, spread=al - 1.92 * ao, al_t=x+y, coal_t=c, coal_gp=gp,
                xin=xin, yn=yn, coal=coal, minority=yn*.4175, profit=owner)


def model(state, *, kt=KT, lead=4, base_al=20400, base_ao=2990, base_gp=185,
          delta_al=0, delta_ao=0, flat_al=None, flat_ao=None, maint=MAINT, probs=None,
          q4_al=22495, q4_ao=2655, q4_gp=300, drag=120, q4_bad=1, capex=0, recognition=None, pe=None, loss_total=False,
          market="historical", replay=False, distribute=True, payout_override=None,
          early_coal=False, rollover=True, g_delta=0, loan_price=.60):
    (w, m, als, aos, gps, y, c, cost, loss, payout, wc, inv, fund, recovery, drain) = CASES[state]
    if probs is not None:
        w = probs[list(CASES).index(state)]
    if recognition is not None:
        m = recognition
    failure = state == "failure"
    if early_coal:
        gps = [[206,208,210,205], [186,172,166,163], [150,123,110,103], [100,75,56,58]][list(CASES).index(state)]
        q4_gp, drag, base_gp = 193, 77, 150
    qs = [op((flat_al or al) + delta_al, (flat_ao or ao) + delta_ao, gp+g_delta, y, c, cost, loss+.63725, drag=drag)
          for al, ao, gp in zip(als, aos, gps)]
    q4 = op(q4_al, q4_ao, q4_gp, c=(695-364.48)*2, drag=drag)
    np4 = q4["profit"] / 4 - q4_bad - .162853
    # 国金全年原表只替换如期支。以各季相同的增量价差求解所需铝价。
    if replay and state == "normal":
        np4 = 96.75 - Y9
        def level(shift):
            return [op(al+shift, ao, gp, y, c, cost, loss+.63725) for al, ao, gp in zip(als, aos, gps)]
        d = mean(z["profit"] for z in level(0))
        diff = (99.29-d) / (mean(z["profit"] for z in level(1000))-d) * 1000
        qs = level(diff)
        assert isclose(mean(z["profit"] for z in qs), 99.29)
        payout = 1.75 * DISTR_SH / 96.75
    fy26 = Y9 + np4
    base_div = fy26 * payout
    dividend = (fy26 * payout_override if payout_override is not None else base_div) if distribute else 0
    quarters = [z["profit"]/4 for z in qs]
    np27 = sum(quarters)
    ttm = sum(quarters[:3]) + np4

    # 归母利息已扣。用完整股数计价，故加回股票报酬。仅追踪三季末后的净资产增量。
    adj = (DEP - maint) * RATIO
    cash = [z + (adj + .63725 - wc - inv - capex) / 4 for z in quarters]
    cash[0] -= drain
    q4_cash = np4 + adj / 4 + .162853 - 1
    if replay and state == "normal":
        # 采用原表经营净流和 27 年购建。26 年资本开支低于三季实际，Q4 沿用我方维持及在建。
        interest = 1.6256028432 / 3
        q4_cash = (139.55-111.12171363) - (27.75-18.56506493) - interest - maint/4 - 1
        gap = (144.22 - 23.37 - 28.28 - 4*interest - sum(cash)) / 4
        cash = [z+gap for z in cash]
        fund = 0
    end_cash = q4_cash + REC + sum(cash[:3]) + cash[3] * F - dividend
    project_value = fund * recovery * (3 + F) / 4

    # 压力边界以合并可用现金为起点，未来少数股东的增量现金不动用。
    # 短贷和一年内到期项在四个季度等分，第五段以长期借款同比例作压力代理。
    avail = OPEN + q4_cash + REC - MINORITY_DUE
    slack = [avail - BUFFER - BANK / 4]
    for i, z in enumerate(cash, 1):
        avail += z * (F if i == 4 else 1)
        if i == 2:
            avail -= dividend
        due = BANK * min(i+1, 4) / 4 + (SUB if i >= 2 else 0) + (LONG * F / 4 if i == 4 else 0)
        slack.append(avail - BUFFER - due)
    rescue = max(-min(slack), 0) if failure and not rollover else 0
    shares = S + rescue / (loan_price * BOOK / S)

    def normalized(post):
        return op(base_al, base_ao, base_gp - (45 if failure else 0),
                  y=80 if failure else 87, c=620 if failure else 695, cost=240 if failure else 0,
                  loss=2 if failure else 1, post=post, drag=drag)["profit"]

    pre, post = normalized(False), normalized(True)
    # 从 2027-12-15 到年底的 16 天单独计入。项目投资仅按可收回份额回到股东。
    rem = end_cash + rescue
    delay_factor = ((1 + IDLE) / (1 + kt)) ** lead
    take = PAY + (1 - PAY) * delay_factor
    extra = min(rem, 0) + (max(rem, 0) + project_value) * delay_factor
    tail_cash = (1 - F) * (cash[-1] + fund * recovery / 4)
    tail = (min(tail_cash, 0) + max(tail_cash, 0) * delay_factor) / (1 + kt) ** STUB
    clean = np27 + .63725 + loss - (2 if failure else 1)
    fcf = [pre + u * (clean - pre) + adj for u in (.6, .3, .1)]
    mature = post + adj
    pv = sum(z / (1 + kt)**(i+STUB) for i, z in enumerate(fcf, 1))
    perpetuity = mature / kt / (1 + kt)**(3+STUB)
    owner = max(0, (pv + perpetuity) * take + extra + tail)

    # 终点已知四季为 26Q4 至 27Q3。仅加异常融资款或相对基准分红的净留存差额。
    def exit_value(multiple):
        if market == "cash":
            return owner
        return max(0, ttm * multiple + rescue + base_div - dividend)

    # 盈利与市场反应拆分。估值锚均取自同季和相应盈利阶段，不用研究日股价。
    brackets = {
        "upside": (7.22, MULT[0]),
        "normal": (8.77, 7.22),
        "delay": (HIGH, LOW),
        "failure": (MID, MULT[0]),
    }
    top, bottom = brackets[state]
    if market == "unconditional":
        top, bottom = HIGH, LOW
    high, low = exit_value(pe or top), exit_value(pe or bottom)
    if market.startswith("debt"):
        cce = "cce" in market
        include_term = "term" in market
        multiple = operating_multiples(cce, include_term)
        initial = .8 * (BANK + LONG + SUB - (OPEN if cce else 148.5224) + 318.415/9)
        if include_term:
            initial -= .8 * TERM[-1]
        # 与历史对称，计入其他应付款借款；减掉全部项目和周转。无重复加现金或股息。
        delta = q4_cash + REC + sum(cash[:3]) - dividend + rescue
        def total(mult):
            return max(0, mult*(ttm+.64*2*(1.2325-.5002)) - initial + delta)
        high, low = total(max(multiple[:3])), total(median(multiple[:3]))
        if market.endswith("_low"):
            high, low = low, total(min(multiple[:3]))
    if failure and loss_total:
        high = low = owner = 0.0
    return dict(state=state, prob=w, recognition=m, q4=np4, fy26=fy26, quarters=quarters,
                q3=sum(quarters[:3]), fy27=np27, ttm=ttm, dps=dividend/DISTR_SH,
                amount=dividend, al_t=80+y, coal_t=c, cash=sum(cash), normal=pre, post=post,
                q4_cash=q4_cash, net_maint=adj, slack=slack, rescue=rescue, shares=shares,
                retained=end_cash, recovered=project_value, fcf=fcf, mature=mature,
                perpetuity=perpetuity*take, tail=tail, extra=extra, owner=owner,
                upper=high, lower=low, operating=qs)


def liquidation():
    core = 214.922433857 + 8.1280071756 + 48.1893070127
    liquid = OPEN + .8 * (15.4323610532 + .3747045905 + 10.6988962157) + .6 * 48.6004099203
    invest = .5 * (51.6005728228 + 6.6697637082)
    ahead = 243.8341574504 + 50.5697060909 + 10
    return ((ahead-liquid-invest)/core, [max(liquid+invest+p*core-ahead, 0)/S for p in (.25, .4, .6)])


def sensitivity():
    tests = {
        "初估经营": dict(q4_al=22450, q4_ao=2680, early_coal=True),
        "仅改铝": dict(early_coal=True),
        "仅改煤": dict(q4_al=22450, q4_ao=2680),
        "统一上下档": dict(market="unconditional"),
        "煤毛利少一百": dict(g_delta=-100),
        "煤毛利多一百": dict(g_delta=100),
        "折价补缺": dict(rollover=False),
        "更深折价": dict(rollover=False, loan_price=.35),
        "借款及货币资金": dict(market="debt"), "借款及等价物": dict(market="debt_cce"),
        "负债低档": dict(market="debt_low"), "负债等价物低档": dict(market="debt_cce_low"),
        "等价物加定存": dict(market="debt_cce_term"),
        "等价物加定存低档": dict(market="debt_cce_term_low"),
        "本股周频": dict(cost=.06646, kt=.07060),
        "本股月频": dict(cost=.010934-.005615+.7572*.050728, kt=.015077-.005615+.7572*.050728),
        "境内行业": dict(cost=.014047+.042*(.9*1.93643+.1*1.24211)*LEVER,
                       kt=.018190+.042*(.9*1.93643+.1*1.24211)*LEVER),
        "不重估": dict(pe=21.31*S/(Y9 + 40.0535918505 - 34.8970744363)),
        "同行": dict(pe=20.04*34.67957405/(116.1160311118+60.5468655259-43.9817222953)),
        "外部如期": dict(replay=True), "外部全额": dict(replay=True, probs=[0,1,0,0]),
        "外部不重估": dict(replay=True, probs=[0,1,0,0], pe=21.31*S/(Y9 + 40.0535918505 - 34.8970744363)),
        "仅如期": dict(probs=[0,1,0,0]), "如期不重估": dict(probs=[0,1,0,0], pe=21.31*S/(Y9 + 40.0535918505 - 34.8970744363)),
        "现货铝": dict(flat_al=19950, flat_ao=2628),
        "成长": dict(delta_al=1700, delta_ao=-50, probs=[.25,.50,.20,.05]),
        "低库存": dict(flat_al=21500, probs=[.25,.50,.20,.05]),
        "低档": dict(recognition=0), "高档": dict(recognition=1), "中位": dict(pe=MID),
        "只付内在价值": dict(market="cash"), "股息免税": dict(tax_rate=0),
        "停分": dict(distribute=False), "重损失": dict(loss_total=True),
        "近月": dict(flat_al=19220, flat_ao=2628), "六月": dict(flat_al=18765, flat_ao=2672),
        "国盛铝价": dict(flat_al=23500), "上半年": dict(flat_al=AL0, flat_ao=AO0),
        "炼料": dict(delta_ao=200), "铝价上行": dict(delta_al=1000),
        "铝价下行": dict(delta_al=-1000), "矿损重现": dict(q4_bad=7.256575),
        "乐观": dict(probs=[.35, .45, .15, .05]), "悲观": dict(probs=[.05, .30, .45, .20]),
        "即分": dict(lead=0), "慢分": dict(lead=8), "维持多五亿": dict(maint=MAINT+5),
        "低成本": dict(cost=K-.015, kt=KT-.015), "高成本": dict(cost=K+.015, kt=KT+.015),
        "正常铝低千": dict(base_al=19400), "正常铝高千": dict(base_al=21400),
    }
    output = {}
    for name, kwargs in tests.items():
        _, cases, result = evaluate(**kwargs)
        output[name] = dict(fy27=sum(c["prob"]*c["fy27"] for c in cases),
                            value=result["value"], exit=result["terminal"],
                            entry=result["prices"][0], irr=result["irr"], hold=result["hold"])
    return output

# 仅在经营、期限和退出分布确定后接入报价。
def evaluate(quote=21.31, *, tax_rate=.10, cost=K, **options):
    cases = [model(state, **options) for state in CASES]
    paths = []
    for case in cases:
        p, m = case["prob"], case["recognition"]
        assert 0 <= p <= 1 and 0 <= m <= 1
        for fraction, amount in ((m, case["upper"]), (1 - m, case["lower"])):
            if not fraction:
                continue
            paths.append(dict(state=case["state"], weight=p * fraction, shares_yi=case["shares"],
                              exit_yi=amount, owner_yi=case["owner"],
                              dividends=[[DIV.isoformat(), case["dps"]]] if case["dps"] else []))
    config = dict(strategy="turnaround", grade="C", event="pending", reviewed=True,
                  origin=START.isoformat(), as_of=START.isoformat(), end=END.isoformat(),
                  next_review="2027-01-15", quote_time="2026-12-15 14:05:54", quote=quote,
                  shares_yi=S, cost=cost, buy_fee=.0003, sell_fee=.0008, dividend_tax=tax_rate,
                  paths=paths)
    result = evaluate_turnaround(config)
    result = result.get("diagnostic", result)
    assert isclose(sum(c["prob"] for c in cases), 1)
    assert isclose(result["value"], sum(c["prob"] * (c["owner"] / c["shares"] / (1+cost)**T
                            + c["dps"] / (1+cost)**TD) for c in cases))
    assert isclose(result["terminal"], result["need"][1][0])
    return config, cases, result


def reverse():
    # 给固定报价求使投资等式成立的单变量变化。校核单调性，超出范围则不外推。
    def solve(key, lo, hi, attr, target, options):
        def f(x):
            return evaluate(**{key: x}, **options)[2][attr]
        if f(lo) > target or f(hi) < target:
            return None
        for _ in range(42):
            x = (lo+hi) / 2
            if f(x) < target:
                lo = x
            else:
                hi = x
        assert abs(f(hi) - target) < 1e-7
        return hi

    out = {}
    for attr, ratio in (("irr", 0.), ("irr", .18), ("hold", .04), ("hold", .02)):
        key = attr + str(ratio)
        out[key] = {}
        for variable, low, high, extra in [
            ("pe", 3, 17, {}),
            ("recognition", 0, 1, {}),
            ("delta_al", -400, 5000, {}),
            ("delta_al_median", -400, 5000, {"pe": MID}),
        ]:
            out[key][variable] = solve(variable.split("_median")[0], low, high, attr, ratio, extra)
    out["owner_at_quote"] = solve("base_al", 17500, 25000, "value", 21.31, {})
    return out


def main():
    config, cases, result = evaluate()
    if sys.argv[1:] == ["--input"]:
        data = config
    elif sys.argv[1:] == ["--check"]:
        saved = json.loads(Path(__file__).with_name("reassessment.json").read_text(encoding="utf8"))
        assert config == saved
        for quote in (config["quote"] * .7, config["quote"] * 1.3):
            other = evaluate(quote)[2]
            for key in ("value", "prices", "terminal", "pay"):
                assert result[key] == other[key]
        for state in CASES:
            assert sum(c["state"] == state for c in cases) == 1
        print("已核对路径、输入、价值现值、回报回代和报价独立性")
        return
    elif sys.argv[1:]:
        raise SystemExit("可选参数为 --input 或 --check")
    else:
        data = dict(cases=cases, pricing=result, tests=sensitivity(), reverse=reverse())
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
