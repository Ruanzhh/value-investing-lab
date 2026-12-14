"""在相同卖出净额或新增资金下比较完整候选方案。仅从标准输入读取 JSON。"""
from collections import defaultdict
from datetime import date, timedelta
from math import isfinite, sqrt
from statistics import mean, stdev
import json
import sys

CAP = {"A": .30, "B": .20, "C": .10, "D": 0.}


def number(n):
    if type(n) not in (int, float) or not isfinite(n):
        raise ValueError("需要有限数字")
    return n


EXIT = "严格线复核成立，卖出判断独立于替代机会"


def trigger(price, reference, strict, holding_irr, reviewed, continuation_irr=None):
    if not 0 < number(reference) < number(strict) or number(price) <= 0:
        raise ValueError("核实两档价格和报价")
    if price < reference:
        return "未触发价格复核"
    if price < strict:
        return "参考线复核，比较继续持有、替代与现金"
    # 复核记录与回报结论分开。未排除的续持解释仍可跨线时不确认退出。
    if (reviewed is True and holding_irr is not None and number(holding_irr) <= .02
            and continuation_irr is not None and number(continuation_irr) <= .02):
        return EXIT
    return "严格线待核实，勿按旧价自动卖出"


def exposures(assets, weights):
    totals = defaultdict(float)
    for code, weight in weights.items():
        groups = assets[code]["groups"]
        if not isinstance(groups, list) or not groups or not all(isinstance(g, str) and g for g in groups):
            raise ValueError(f"{code} 须先核实共同风险")
        for group in set(groups):
            totals[group] += weight
    return dict(totals)


def returns(assets, weights, dates):
    return [sum(w*number(assets[c]["weekly"][day]) for c, w in weights.items()) for day in dates]


def correlation(x, y):
    if len(x) < 52 or not stdev(x) or not stdev(y):
        return None
    a, b = mean(x), mean(y)
    return sum((v-a)*(u-b) for v, u in zip(x, y))/((len(x)-1)*stdev(x)*stdev(y))


def risk(assets, weights, dates, shocks):
    losses = {s: sum(w*number(assets[c]["loss"][s]) for c, w in weights.items()) for s in shocks}
    weekly = returns(assets, weights, dates)
    return dict(stress=losses, worst=max(0., *losses.values()),
                volatility=stdev(weekly)*sqrt(52) if len(weekly) >= 52 else None,
                recent_volatility=stdev(weekly[-52:])*sqrt(52) if len(weekly) >= 104 else None)


def qualifies(a, target):
    return (a.get("valid") is True and a["grade"] in CAP and CAP[a["grade"]] > 0
            and 0 < number(a["price"]) <= number(a["buy"]) and number(a["irr"]) >= target)


def proposals(assets, budget, target, old):
    """同一笔钱分别给单家、两家或全部达标公司。限额在统一的比较步骤检验。"""
    names = [c for c, a in assets.items() if c != old and "valid" in a]
    plans = {"单家 " + c: {c: budget} for c in names}
    passed = [c for c in names if qualifies(assets[c], target)]
    for i, c in enumerate(passed):
        for other in passed[:i]:
            plans[f"两家 {other} {c}"] = {other: budget/2, c: budget/2}
    if len(passed) > 2:
        plans["全部达标等分"] = {c: budget/len(passed) for c in passed}
    return plans


def compare(*, as_of, end, assets, budget, cash_factor, plans=None, sell=None, target=.18):
    """交易后净资产按 1 归一。budget 是其中本轮可投入的净现金权重。"""
    if (date.fromisoformat(end) <= date.fromisoformat(as_of) or not 0 < number(budget) <= 1
            or number(cash_factor) < 0 or number(target) <= 0):
        raise ValueError("核对共同终点、资金和目标")
    baseline = number(sell["hold_factor"]) if sell else cash_factor
    if baseline < 0:
        raise ValueError("持有净终值不得为负")
    state = trigger(**sell["signal"]) if sell else "新增现金"
    base = {c: number(a["weight"]) for c, a in assets.items() if number(a["weight"]) != 0}
    if min(base.values(), default=0) < 0 or sum(base.values()) + budget > 1 + 1e-10:
        raise ValueError("原持仓和可用资金重复计入或超过净资产")
    original = exposures(assets, base)
    old = sell["code"] if sell else None
    if plans is None:
        plans = proposals(assets, budget, target, old)
    feasible, excluded = [], {}
    for name, allocation in plans.items():
        if (not allocation or any(number(x) <= 0 for x in allocation.values())
                or abs(sum(allocation.values()) - budget) > 1e-10):
            raise ValueError(f"{name} 须按同一笔净现金比较，缩小金额后整组重算")
        weights, reasons, future = dict(base), [], 0.
        for code, amount in allocation.items():
            a = assets[code]
            if code == old:
                reasons.append(code + " 续持须与替代分开")
                continue
            if not qualifies(a, target):
                reasons.append(code + " 未通过研究或价格门槛")
                continue
            weights[code] = weights.get(code, 0.) + amount
            if weights[code] > CAP[a["grade"]] + 1e-10:
                reasons.append(code + " 超过公司上限")
            if number(a["factor"]) < 0:
                raise ValueError("候选净终值不得为负")
            future += amount * a["factor"]
        if not reasons:
            groups = exposures(assets, weights)
            reasons.extend(g + " 超过共同风险上限" for g, w in groups.items()
                           if w > .40 + 1e-10 and w > original.get(g, 0.) + 1e-10)
        if reasons:
            excluded[name] = reasons
        else:
            feasible.append((name, weights, groups, future))

    # 仅用已过价格关的候选和剩余持仓对齐日期，禁止为缺失收益补零。
    codes = set(base).union(*(set(w) for _, w, _, _ in feasible))
    hold = dict(base)
    if sell:
        hold[old] = hold.get(old, 0.) + budget
        codes.add(old)
    dates = sorted(set.intersection(*(set(assets[c].get("weekly", {})) for c in codes))) if codes else []
    cutoff = date.fromisoformat(as_of)
    dates = [d for d in dates if cutoff-timedelta(weeks=104) < date.fromisoformat(d) <= cutoff]
    if any(date.fromisoformat(d).weekday() != 4 for d in dates):
        raise ValueError("对齐到各周周五日期")
    shocks = sorted(set().union(*(set(assets[c]["loss"]) for c in codes)))
    if codes and (not shocks or any(set(assets[c]["loss"]) != set(shocks) for c in codes)):
        raise ValueError("须提供同一组完整联合压力，未知不能填零")
    before = risk(assets, base, dates, shocks) if shocks else None
    hold_risk = risk(assets, hold, dates, shocks) if sell else None
    choices = []
    residual = returns(assets, base, dates)
    for name, weights, groups, future in feasible:
        after = risk(assets, weights, dates, shocks)
        added = returns(assets, plans[name], dates)
        choices.append(dict(plan=name, groups=groups, risk=after,
                            correlation=correlation(residual, added),
                            recent_correlation=correlation(residual[-52:], added[-52:]) if len(dates)>=104 else None,
                            versus_hold=future-budget*baseline, versus_cash=future-budget*cash_factor))
    # 所有合格方案均保留。先排查共同损失，再看相同周样本下的组合波动。
    choices.sort(key=lambda p: (p["risk"]["worst"], p["risk"]["volatility"], -p["versus_cash"]))
    # 仅用于复核顺序。未确认严格卖出时，替代还要优于继续持有。
    exit_confirmed = state == EXIT
    shortlist = [p["plan"] for p in choices if p["versus_cash"] > 1e-10
                 and (exit_confirmed or p["versus_hold"] > 1e-10)]
    return dict(trigger=state, common_weeks=len(dates), group_before=original, cash_risk=before,
                review_first=shortlist, hold_risk=hold_risk,
                cash_vs_hold=budget*(cash_factor-baseline), eligible=choices, excluded=excluded)


if __name__ == "__main__":
    try:
        print(json.dumps(compare(**json.load(sys.stdin)), ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        sys.exit(f"资料不完整，无法比较：{error}")
