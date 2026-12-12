"""国电南瑞 A 股。金额亿元，股数亿股，人民币元/股，贴现按实际日数/365。"""
from dataclasses import dataclass, replace
from datetime import date

START = date(2026, 12, 12)
END = date(2029, 11, 30)
FISCAL_END = date(2029, 12, 31)
SPOT = 24.90
BUY_FEE, SELL_FEE = .00021, .00071
# 预测支付日，节假日前后数日的误差不改变定价结论。
PAY_DATES = [date(y, m, d) for y, m, d in (
    (2027, 6, 30), (2027, 9, 29), (2028, 6, 30), (2028, 9, 29),
    (2029, 6, 29), (2029, 9, 28))]
REGISTERED = 80.31756156
CANCELLED = .00143730
TERMINAL_SHARES = REGISTERED - CANCELLED
TREASURY_NOV = .53935307 + (10_815_852 - 8_778_052) / 1e8
PLAN_PAID_SEP, PLAN_PAID_NOV = 1.312715344, 2.512615068
INTERIM_PAID = 12.2135755735
PARENT = 82.789717 / 88.580722
BASE_SALES = (350., 220., 170.)  # FY26估计：电网智能、能源低碳、其余收入
RESERVE_RATIO = 2 / 12 * 609.073193 / 662.289632
EARMARKED = 6.32639
# 三季报未拆分，下列三个科目的存款份额采用半年报各自的实测占比。
DEPOSIT_PROXY = (36.549323 * 29.027310 / 39.776181
                 + 32.809561 * 19.513876 / 35.941269
                 + 46.254332 * 32.740693 / 33.415269)
LIQUID = 68.776004 + 60.139274 + DEPOSIT_PROXY


@dataclass(frozen=True)
class State:
    name: str
    weight: float
    growth: tuple
    margins: tuple
    costs: float          # 毛利以下、税前的净经营费用率，含正常融资成本
    capex: float
    working: float        # 新增收入需要投入的非现金经营营运资金
    profit26: float       # FY26含金融收益的归母净利润
    q4_cfo: float         # 2026Q4合并经营净流入
    payout: float
    long_growth: float
    return_on_equity: float  # 增量经营股权回报
    cost_of_equity: float


NORMAL = State("按计划交付", .45, (.08, .14, .05), (.302, .193, .233),
               .121, .030, .25, 85.5, 78, .60, .045, .16, .0875)
STRONG = State("设备占比及毛利改善", .14, (.11, .20, .08), (.31, .21, .245),
               .117, .033, .22, 90, 94, .60, .05, .18, .085)
WEAK = State("低毛利及垫资延续", .21, (.035, .06, .02), (.28, .163, .215),
             .129, .027, .38, 81, 50, .50, .025, .11, .10)
STATES = (NORMAL, replace(NORMAL, name="正常经营但倍数压缩", weight=.16, cost_of_equity=.105),
          WEAK, STRONG, replace(STRONG, name="经营改善但倍数压缩", weight=.04, cost_of_equity=.1075))


def years(begin, end):
    return (end - begin).days / 365


def path(state, months=2, deposit_multiplier=1, cash_share=PARENT, plan=7.5,
         q4_cash_shift=0, margin_shift=0, employee_receipts=0):
    s = state
    reserve = RESERVE_RATIO * months / 2
    sales = BASE_SALES
    # 以9月底为已知起点，滚到FY26年底；三季度末已支付的当年中期股利不再扣。
    # 普通债务滚续，运营净利中保留融资成本。3.7693为应付股利等既有权利人的索取。
    available = LIQUID + DEPOSIT_PROXY * (deposit_multiplier - 1) - EARMARKED - 3.769259
    surplus = cash_share * (available + s.q4_cfo + q4_cash_shift - 9.2 - .25
                            - reserve * sum(sales)) - (PLAN_PAID_NOV - PLAN_PAID_SEP)
    # 未披露的11/30后回购统一在下个预测年扣，假设完成注销、库存最终全部授出。
    remaining_purchase = plan - PLAN_PAID_NOV
    new_treasury = TREASURY_NOV + remaining_purchase / SPOT
    shares = [TERMINAL_SHARES - new_treasury, TERMINAL_SHARES - new_treasury / 2, TERMINAL_SHARES]
    initial_surplus = surplus
    prior_profit, prior_interim = s.profit26, INTERIM_PAID
    divs, ledger = [], []
    for i in range(3):
        previous_sales = sum(sales)
        sales = tuple(x * (1 + g) for x, g in zip(sales, s.growth))
        turnover = sum(sales)
        gross = sum(x * gm for x, gm in zip(sales, s.margins)) + sales[1] * margin_shift
        operating = (gross - s.costs * turnover) * (1 - .12) * PARENT
        interest = surplus * .0125  # 归母超额金融资产税后净收益
        profit = operating + interest
        # 1.7%为不含使用权资产的折旧摊销；资本开支包含资本化开发支出。
        # 减值按预计终局损失计入利润；净营运资金按可收回余额增量估计。
        cash = (profit + .76 + cash_share * ((.017 - s.capex) * turnover
                    - (s.working + reserve) * (turnover - previous_sales)))
        # .76为权益结算费用归母近似。经营性租赁折旧与实际租赁付现之差假设为零。
        final_div = prior_profit * s.payout - prior_interim
        interim = profit * s.payout * .25
        divs.extend((final_div / shares[i], interim / shares[i]))
        # 限定用途部分已在期初隔离，募投支出已在总资本开支中；只随匹配支出释放。
        surplus += cash - final_div - interim
        if i < 2:
            surplus += cash_share * EARMARKED / 2
        if i == 0:
            surplus -= remaining_purchase + .017443
        if i == 2:
            surplus += employee_receipts
        ledger.append((turnover, operating, profit, cash, final_div + interim, surplus))
        prior_profit, prior_interim = profit, interim

    pe = (1 + s.long_growth) * (1 - s.long_growth / s.return_on_equity) / (s.cost_of_equity - s.long_growth)
    # FY29年末现金含当年已付股息后的留存；投资者退出日早31天，不直接移用年末数字。
    bridge = (1 + s.cost_of_equity) ** years(END, FISCAL_END)
    value = (operating * pe + surplus) / bridge
    return dict(ledger=ledger, initial=initial_surplus, pe=pe, bridge=bridge,
                value=value, divs=divs, quote=value / TERMINAL_SHARES)


def present_value(rate, divs, quote, end=END):
    return (sum(div / (1 + rate)**years(START, day) for day, div in zip(PAY_DATES, divs))
            + quote * (1 - SELL_FEE) / (1 + rate)**years(START, end))


def annual_return(price, divs, quote, end=END):
    lo, hi = -.90, 2.
    for _ in range(100):
        mid = (lo + hi) / 2
        if present_value(mid, divs, quote, end) > price * (1 + BUY_FEE):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def estimate(states=STATES, **kwargs):
    assert abs(sum(s.weight for s in states) - 1) < 1e-10
    rows = [path(s, **kwargs) for s in states]

    def mean(values):
        return sum(s.weight * v for s, v in zip(states, values))

    divs = [mean(row["divs"][i] for row in rows) for i in range(6)]
    value = mean(row["value"] for row in rows)
    quote = value / TERMINAL_SHARES
    buy = present_value(.18, divs, quote) / (1 + BUY_FEE)
    sell = present_value(.04, divs, quote) / (1 - SELL_FEE)
    strict_sell = present_value(.02, divs, quote) / (1 - SELL_FEE)
    return dict(strict_sell=strict_sell, profit=mean(row["ledger"][-1][2] for row in rows),
                operating=mean(row["ledger"][-1][1] for row in rows),
                surplus=mean(row["ledger"][-1][-1] for row in rows),
                operating_at_end=mean(row["ledger"][-1][1] / row["bridge"] for row in rows),
                surplus_at_end=mean(row["ledger"][-1][-1] / row["bridge"] for row in rows),
                value=value, quote=quote, divs=divs, buy=buy, sell=sell,
                rate=annual_return(SPOT, divs, quote))


def performance(price, divs, quote, end=END):
    cumulative = (sum(divs) + quote * (1 - SELL_FEE)) / (price * (1 + BUY_FEE)) - 1
    return f"{annual_return(price, divs, quote, end):.2%} / {cumulative:.2%}"


def report():
    e = estimate()
    print("期望输出", {k: [round(n, 5) for n in v] if isinstance(v, list) else round(v, 5)
                      for k, v in e.items()})
    print("买卖等价市值", e["buy"] * REGISTERED, e["sell"] * REGISTERED)
    print("严格卖出价及等价市值", e["strict_sell"], e["strict_sell"] * REGISTERED)
    print("存款估计、流动资金合计、储备占收入", DEPOSIT_PROXY, LIQUID, RESERVE_RATIO)
    for s in STATES:
        row = path(s)
        print(s.name, "PE、期初超额现金、期末价值", round(row["pe"], 2),
              round(row["initial"], 2), round(row["value"], 2))
        for year, record in enumerate(row["ledger"], 2027):
            print(year, *(round(x, 2) for x in record))
        print("现价 / 买入上限各自的年化及累计",
              *(performance(p, row["divs"], row["quote"]) for p in (SPOT, e["buy"])))
    for p in (SPOT, e["buy"]):
        print("延后一年", p, performance(p, e["divs"], e["quote"], date(2030, 11, 29)))
        for r in (0, .04, .18):
            needed = ((p*(1+BUY_FEE) - present_value(r, e["divs"], 0))
                      * (1+r)**years(START, END) * TERMINAL_SHARES / (1-SELL_FEE))
            print("所需期末权益、统一经营PE", r, round(needed, 2),
                  round((needed-e["surplus_at_end"])/e["operating_at_end"], 2))
    for kwargs in (dict(months=3), dict(deposit_multiplier=.5), dict(cash_share=.85),
                   dict(q4_cash_shift=-30), dict(margin_shift=-.02), dict(plan=10),
                   dict(employee_receipts=5)):
        print(kwargs, "买入上限", round(estimate(**kwargs)["buy"], 3))
    for new_states in (
        tuple(replace(s, weight=w) for s, w in zip(STATES, (.35, .16, .31, .14, .04))),
        tuple(replace(s, cost_of_equity=s.cost_of_equity+.01) for s in STATES),
        tuple(replace(s, cost_of_equity=s.cost_of_equity-.01) for s in STATES),
        tuple(replace(s, long_growth=s.long_growth-.01) for s in STATES),
    ):
        alt = estimate(new_states)
        print("调整权重或终值参数后的买价、卖价、参考价年化",
              round(alt["buy"], 3), round(alt["sell"], 3), f'{alt["rate"]:.2%}')

    buy, sell, strict_sell = e["buy"], e["sell"], e["strict_sell"]
    holding = lambda price: annual_return(price * (1-SELL_FEE)/(1+BUY_FEE), e["divs"], e["quote"])
    print("按收盘持有年化", holding(SPOT))
    assert abs(annual_return(buy, e["divs"], e["quote"]) - .18) < 1e-9
    print("加权现金台账", [tuple(round(sum(s.weight * path(s)["ledger"][i][j] for s in STATES), 2) for j in range(6)) for i in range(3)])
    assert abs(holding(sell) - .04) < 1e-9 and abs(holding(strict_sell) - .02) < 1e-9
    print("三档报价", buy, sell, strict_sell)


if __name__ == "__main__":
    report()
