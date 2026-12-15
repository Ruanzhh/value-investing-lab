"""华阳股份困境反转。单位为亿元、亿股、万吨和元/吨，利率用小数。"""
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
DIV = date(2027, 7, 15)  # 估计付款日
T = (END - START).days / 365.25
TD = (DIV - START).days / 365.25
STUB = 16 / 365.25
F = 76 / 92  # 2027Q4 中已过的部分
S = 36.075

CASH = 105.0371281189
DUE = 28.0554660003 + 27.5405488261
BANK = DUE + 227.9719490359
MIN_CASH = 166.6236209827 / 9
PREF = [(10, .0295), (15, .0271), (10, .0214), (10, .0237), (10, .0225),
        (20, .0204), (10, .0188), (5, .019), (5, .0191)]
CP = sum(a*b for a, b in PREF)
CP4 = sum(a*b for a, b in PREF[:5]) + 5*.0251
COUPONS = [CP4, 0, .408+.188+.095, .0955, CP-.408-.188-.095-.0955]
MR = 4.770373
BOOK = 381.4357017678 - 99.7554245285
LEVER = 1 + .75 * (BANK + 95 - (CASH - 5 - MIN_CASH)) / BOOK
BETA = .96744 * LEVER
K = .010934 - .005614592162 + BETA * .042 + .0087278584
KT = K + .015077 - .010934
PARENT = 16.824746273

# 12 月 15 日或之前最后交易日。仅使用当时已披露的分母。
# 年、收盘、股本、三季末归母权益、其他权益工具
HISTORY = [
    (2018, 5.38, 24.05, 193.374, 29.826),
    (2019, 5.23, 24.05, 225.601, 49.676),
    (2020, 5.07, 24.05, 242.443, 69.487),
    (2021, 11.15, 24.05, 227.885, 39.661),
    (2022, 15.58, 24.05, 257.098, 19.811),
    (2023, 8.78, 36.075, 278.763, 0),
    (2024, 7.42, 36.075, 305.337, 29.937),
    (2025, 7.94, 36.075, 335.789, 59.711),
]
MULT = sorted(price * shares / (book - other) for _, price, shares, book, other in HISTORY)
LOW, MID, HIGH = median(MULT[:4]), median(MULT), median(MULT[4:])

# 26Q4 至 27Q4，p 经营权重，m 市场上档条件权重，d 普通股分红比例。
# v 销量，a 售价，c 吨成本，w 周转释放，x 购建，minor 少数损益。
# steady 为 2030 年起代表性销量、售价、成本、少数损益。
CASES={
'upside': dict(p=.17,m=.60,d=.50,v=[900,900,945,950,955],a=[695,675,660,650,655],c=[351,344,343,340,343],
    w=[6,-10,2,4,4],x=[18,14,12,12,15],minor=[2.15,2,2.1,2,2.1],steady=(3800,610,322,7)),
'normal': dict(p=.46,m=.45,d=.50,v=[870,850,885,900,895],a=[660,620,585,575,590],c=[340,326,315,310,317],
    w=[5,-11,1,3,6],x=[18,14,11,11,14],minor=[1.9,1.7,1.5,1.45,1.6],steady=(3580,575,309,5.7)),
'delay': dict(p=.27,m=.30,d=.45,v=[840,800,815,830,850],a=[635,555,510,515,535],c=[334,311,298,301,308],
    w=[2,-13,-1,2,5],x=[17,13,10,10,13],minor=[1.75,1.35,1.05,1.1,1.2],steady=(3450,550,305,5)),
'failure': dict(p=.10,m=.70,d=.30,v=[790,730,730,760,770],a=[600,485,445,450,465],c=[340,316,311,308,313],
    w=[-1,-16,-4,1,3],x=[16,12,9,9,10],minor=[1.5,1,.8,.8,.9],steady=(3100,495,304,3.8))}


def oper(v, a, c, minor, othergross, period, scale=1):
    coal = v * a / 10000
    margin = v * (a-c) / 10000
    tax = coal * .10 + 3.2 * scale
    pbt = margin + othergross - tax - period
    net = pbt - max(0, pbt) * .25 - .95 * scale
    return dict(v=v, a=a, c=c, coal=coal, margin=margin, tax=tax, pbt=pbt,
                net=net, minor=minor, profit=net-minor)


def model(state, *, kt=KT, attr=.85, maint=30, life=22, price_shift=0, spot=0, capex_shift=0,
          no_div=False, waive_balloon=False, cp_increase=0, access=1, mr26=True, redemption=0,
          pb=None, recognition=None, probs=None, market="historical", replay=False, rescue_chance=None,
          impairment=48.841865, payout=None, extra_cost=0, wc=0):
    b = CASES[state]
    failure = state == "failure"
    assert life >= 3
    q = []
    for i in range(5):
        extra = .3 if failure and i else 0
        r = oper(b["v"][i], b["a"][i] + (spot if i else 0), b["c"][i] + (extra_cost if i else 0),
                 b["minor"][i], [1.6, 1.9, 1.6, 1.55, 1.6][i],
                 [11, 7.25, 8.25, 9, 11.5][i] + extra, .25)
        # 剔除不能加回的租赁等支出。付息在筹资现金内，计算归母时已计入费用。
        da = [6.25, 6.4, 6.4, 6.55, 6.65][i]
        interest = [1.6, 1.7, 1.7, 1.7, 1.7][i] + extra
        r.update(da=da, w=b["w"][i] - (wc/4 if i else 0), interest=interest,
                 capex=b["x"][i] + (capex_shift/4 if i else 0))
        r["cfo"] = r["net"] + da + interest + r["w"]
        r["group_cash"] = r["cfo"] - r["capex"] - interest
        r["ordinary"] = r["profit"] + attr * (da + r["w"] - r["capex"])
        q.append(r)

    def total(key, first=1, end=5):
        return sum(z[key] for z in q[first:end])

    if replay and state == "normal":
        # 开源全年表还原到季度。少数损益和现金分开替换，以等幅售价变化反推归母。
        for i, r in enumerate(q):
            i26 = i == 0
            minor = 6.80 - 4.567 if i26 else r["minor"] + (7.52-total("minor"))/(5-i)
            target = 24.79-PARENT if i26 else r["profit"] + (27.39-total("profit"))/(5-i)
            delta = (target - r["profit"] + minor - r["minor"]) * 10000 / (.75*.90*r["v"])
            margin = oper(r["v"], r["a"]+delta, r["c"], minor, [1.6,1.9,1.6,1.55,1.6][i],
                          [11,7.25,8.25,9,11.5][i], .25)
            r.update(margin)
            assert isclose(r["profit"], target)
            r["cfo"] = 70.31-27.8476087574 if i26 else r["cfo"]+(79.79-total("cfo"))/(5-i)
            r["capex"] = 35.52-35.211610035 if i26 else r["capex"]+(35.26-total("capex"))/(5-i)
            r["group_cash"] = r["cfo"] - r["capex"] - r["interest"]
            r["ordinary"] = r["profit"] + attr * (r["group_cash"] - r["net"])
        assert isclose(total("profit"), 27.39) and isclose(total("cfo"), 79.79)
    fy26 = PARENT + q[0]["profit"]
    payment = 0 if no_div else fy26 * (b["d"] if payout is None else payout)
    ttm = total("profit", 0, 4)
    fy27 = total("profit")
    # 9 月末至终点的权益桥。年末两笔七元付款均估在 12 月 10 日。
    ordinary = total("ordinary", 0, 4) + q[4]["ordinary"] * F - (1+mr26)*MR - CP4 - CP
    excess = attr * ((CASH-2.94)*access - 2*MIN_CASH) - 5 + ordinary - payment - redemption
    # 测算全额续银行债和全不续银行债两端，未将授信额度视作持有现金。
    balance = (CASH - 2.94) * access - 5
    due = 0
    liq = []
    for i, r in enumerate(q):
        due += DUE / 4 if i < 4 else 40.0523922342 * F / 4
        balance += r["group_cash"] * (F if i == 4 else 1) - COUPONS[i]
        if i == 4 or (i == 0 and mr26):
            balance -= MR
        if i == 3:
            balance -= payment + 2.94
        if i == 4:
            balance -= redemption
        liq.append(dict(due=due, roll=balance, no_roll=balance-due, gap=max(0, MIN_CASH-balance+due)))

    # 2028、2029 逐渐过渡，2030 年起按稳态。不把维持后的经营现金和矿权残值叠加。
    forward = []
    a27 = total("coal") * 10000 / total("v")
    c27 = a27 - total("margin") * 10000 / total("v")
    for n in range(1, life+1):
        t = min(n, 3) / 3
        v, a, c, m = [u*(1-t) + z*t for u, z in zip((total("v"), a27, c27, total("minor")), b["steady"])]
        r = oper(v, a + price_shift, c, m, 6.5, 37)
        more = [12, 6][n-1] if n <= 2 else 0
        fee = MR if n <= 3 else (2.764 if n <= 22 else 0)
        coupon = CP + cp_increase - (sum(x*y for x, y in PREF[:3]) * redemption/35)
        fcfe = r["profit"] + attr*(27-maint-more) - fee - coupon
        forward.append(dict(year=2027+n, profit=r["profit"], fcfe=fcfe, capex=maint+more, fee=fee))

    balloon = 0 if waive_balloon else attr*(BANK-2*MIN_CASH) + 95 - redemption
    tail = (1-F)*q[-1]["ordinary"] / (1+kt)**STUB
    pv = sum(z["fcfe"] / (1+kt)**(n+STUB) for n, z in enumerate(forward, 1))
    before_floor = excess + tail + pv - balloon / (1+kt)**(life+STUB)
    owner = max(0, before_floor)

    # 普通股账面扣除付给永续持有人的现金和分红。已扣除其他权益工具，不再扣兑付本金。
    book = BOOK + ttm - sum(COUPONS[:4]) - payment
    high, low = book * (pb or HIGH), book * (pb or LOW)
    cond = b["m"] if recognition is None else recognition
    if failure:
        # 融资可接续时按矿权损伤后的低档计；清偿失败时旧股无残值。
        high, low, cond = max(0, book-impairment)*(pb or LOW), 0, b["m"] if rescue_chance is None else rescue_chance
    if market == "recent":
        # 只用最近两项对照，不额外叠加融资失败。仅用于判断持有阈值的敏感性。
        high = low = book * MID
    if market == "cash":
        high = low = owner
    prob = b["p"] if probs is None else probs[list(CASES).index(state)]
    return dict(state=state, prob=prob, recognition=cond, fy26=fy26,
                sales26=161.6942807044+q[0]["coal"]+6.4, cfo26=27.8476087574+q[0]["cfo"],
                capex26=35.211610035+q[0]["capex"], fy27=fy27, vol=total("v"), price=a27, cost=c27,
                cfo=total("cfo"), capex=total("capex"), earnings=fy27-CP,
                cash=total("ordinary")-MR-CP, ttm=ttm, visible=ttm-CP, book=book, ordinary=ordinary,
                excess=excess, dps=payment/S, q3=total("profit", 1, 4), cfo3=total("cfo", 1, 4),
                shares=S, before_floor=before_floor, tail=tail, balloon=balloon, pv=pv, owner=owner,
                upper=high, lower=low, gap=max(z["gap"] for z in liq), roll=balance,
                no_roll=liq[-1]["no_roll"], quarterly=q, liq=liq, forward=forward[:4])


def sensitivity():
    tests = {
        "两年中点": dict(market="recent"),
        "本股月频": dict(cost=.010934-.005615+.6214*.050728, kt=.015077-.005615+.6214*.050728),
        "境内行业": dict(cost=.014047+.042*1.24211*LEVER, kt=.018190+.042*1.24211*LEVER),
        "沿用去年": dict(pb=7.94*36.075/(335.789-59.711), impairment=0, rescue_chance=1),
        "延后两季": dict(probs=[0,0,1,0], no_div=True),
        "不重估": dict(pb=8.22*S/BOOK),
        "同行": dict(pb=11.01*19.8245614/171.4271741152),
        "外部如期": dict(replay=True), "外部全额": dict(replay=True, probs=[0,1,0,0]),
        "外部不重估": dict(replay=True, probs=[0,1,0,0], pb=8.22*S/BOOK),
        "仅如期": dict(probs=[0,1,0,0]), "如期不重估": dict(probs=[0,1,0,0], pb=8.22*S/BOOK),
        "量价成本": dict(spot=80, extra_cost=35),
        "收入更快": dict(probs=[.28,.52,.15,.05], spot=30, extra_cost=10),
        "上次景气": dict(pb=8.78*36.075/278.763),
        "低档": dict(recognition=0), "高档": dict(recognition=1), "中位": dict(pb=MID),
        "不损伤": dict(impairment=0, rescue_chance=1), "失败全损": dict(rescue_chance=0),
        "只付内在价值": dict(market="cash"), "股息免税": dict(tax_rate=0),
        "不分": dict(no_div=True), "多付购建": dict(capex_shift=10),
        "多占周转": dict(wc=15), "续期加息": dict(cp_increase=1.05),
        "现金兑付": dict(redemption=35), "只付一次": dict(mr26=False),
        "维持少五亿": dict(maint=25), "维持多五亿": dict(maint=35),
        "资源延长": dict(life=35), "免期末本金": dict(waive_balloon=True),
        "吨价升五十": dict(spot=50), "吨价降五十": dict(spot=-50),
        "利好": dict(probs=[.35, .45, .15, .05]), "利空": dict(probs=[.05, .30, .45, .20]),
        "稳态价高五十": dict(price_shift=50), "稳态价低五十": dict(price_shift=-50),
        "低成本": dict(cost=K-.015, kt=KT-.015), "高成本": dict(cost=K+.015, kt=KT+.015),
    }
    output = {}
    for name, kwargs in tests.items():
        _, cases, result = evaluate(**kwargs)
        output[name] = dict(fy27=sum(c["prob"]*c["fy27"] for c in cases),
                            value=result["value"], exit=result["terminal"],
                            entry=result["prices"][0], irr=result["irr"], hold=result["hold"])
    return output

# 仅在经营、期限和退出分布确定后接入报价。
def evaluate(quote=8.22, *, tax_rate=.10, cost=K, **options):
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
                  next_review="2026-12-30", quote_time="2026-12-15 14:05:54", quote=quote,
                  shares_yi=S, cost=cost, buy_fee=.0003, sell_fee=.0008, dividend_tax=tax_rate,
                  paths=paths)
    config["pricing_paused"] = True
    config["reason"] = "普通股退出倍数与融资失败后残值缺乏足够证据，仅检验边界"
    # 登记输入始终暂停。副本只取未复核诊断，供检验分歧，不发布模型试算价格。
    assert evaluate_turnaround(config)["pricing_paused"]
    result = evaluate_turnaround(dict(config, pricing_paused=False, reviewed=False))["diagnostic"]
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
            ("pb", 0.5, 2, {}),
            ("recognition", 0, 1, {}),
            ("spot", -50, 600, {}),
            ("spot_median", -50, 600, {"pb": MID}),
        ]:
            out[key][variable] = solve(variable.split("_median")[0], low, high, attr, ratio, extra)
    out["owner_at_quote"] = solve("price_shift", -20, 180, "value", 8.22, {})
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
        data = dict(pricing_paused=True, reason=config["reason"], cases=cases, diagnostic=result,
                    tests=sensitivity(), reverse=reverse())
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
