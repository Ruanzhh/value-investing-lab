"""只读复算普通股的价值、买入上限与期末兑现偏差。输入格式见量化原则。"""
from datetime import date
import json
from math import isfinite
import sys


def calculate(*, as_of, end, quote, terminal, dividends, target=.18, equity_cost=None,
              buy_fee=0., sell_fee=0., dividend_tax=0.):
    """同币种每股报价，现金流为已按路径加权的税前分配和除息后期末价值。"""
    start, finish = map(date.fromisoformat, (as_of, end))
    period = (finish - start).days / 365.25
    amounts = [quote, terminal, target, buy_fee, sell_fee, dividend_tax]
    if equity_cost is not None:
        amounts.append(equity_cost)
    if not all(type(x) in (float, int) and isfinite(x) for x in amounts):
        raise ValueError("参数须为有限数值")
    if period <= 0 or quote <= 0 or terminal < 0 or target < 0:
        raise ValueError("检查日期、报价、期末价值与目标回报")
    if not all(0 <= x < 1 for x in (buy_fee, sell_fee, dividend_tax)):
        raise ValueError("税费率用小数，须在 [0,1) 内")
    if equity_cost is not None and equity_cost <= 0:
        raise ValueError("股权成本须为正，缺少依据时省略")
    if not isinstance(dividends, (list, tuple)):
        raise ValueError("分配须为日期与金额组成的列表，无分配请传空列表")
    flows = []
    for day, amount in dividends:
        t = (date.fromisoformat(day) - start).days / 365.25
        if not 0 < t <= period or type(amount) not in (float, int) or not isfinite(amount) or amount < 0:
            raise ValueError("只接受计价日后至期末可收到的非负分配")
        flows.append((t, amount))

    def dividends_pv(rate):
        return sum(v / (1 + rate)**t for t, v in flows)

    def net_dividends(rate):
        return dividends_pv(rate) * (1 - dividend_tax)

    def terminal_needed(price, rate):
        cost = price * (1 + buy_fee)
        return (cost - net_dividends(rate)) * (1 + rate)**period / (1 - sell_fee)

    limit = (net_dividends(target) + terminal * (1 - sell_fee) / (1 + target)**period) / (1 + buy_fee)
    if limit <= 0:
        raise ValueError("不存在正的买入上限")
    fair = None
    if equity_cost is not None:
        fair = dividends_pv(equity_cost) + terminal / (1 + equity_cost)**period

    def threshold(price, rate):
        required = terminal_needed(price, rate)
        # 分配已覆盖门槛时无需负的期末价，零终值没有可定义的相对跌幅。
        minimum = max(0., required)
        if abs(minimum - terminal) <= 1e-12 * terminal:
            minimum = terminal
        return dict(minimum_terminal=minimum,
                    tolerable_decline=1 - minimum / terminal if terminal else None)

    def at(price):
        return dict(price=price, discount_to_value=1 - price / fair if fair else None,
                    target=threshold(price, target), breakeven=threshold(price, 0.))

    return dict(current_value=fair, quote=at(quote), buy_limit=at(limit))


if __name__ == "__main__":
    try:
        print(json.dumps(calculate(**json.load(sys.stdin)), indent=2, allow_nan=False))
    except (TypeError, ValueError, OverflowError) as error:
        sys.exit(f"无法复算：{error}")
