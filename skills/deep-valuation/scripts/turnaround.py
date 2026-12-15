"""困境反转的剩余期复算。标准输入为单个 JSON，口径及虚构示例见 skills/turnaround/SKILL.md。"""
import json
import sys
from datetime import date
from math import fsum, isclose, isfinite

from revalue import RATES, price


def number(record, key, *, positive=False):
    value = record.get(key)
    if (type(value) not in (int, float) or not isfinite(value)
            or value < 0 or positive and not value):
        raise ValueError(f"{key} 缺失或数值无效")
    return value


def dated(record, key):
    raw = record.get(key)
    if not isinstance(raw, str) or date.fromisoformat(raw).isoformat() != raw:
        raise ValueError(f"{key} 请使用 YYYY-MM-DD")
    return date.fromisoformat(raw)


def path_cash(path, start, end, *, screen=False):
    """先在路径内除以该路径的期末股本，再按原股东每股加权。"""
    shares = number(path, "shares_yi", positive=True)
    if "exit_yi" in path:
        if {"earnings_yi", "pe", "extra_yi"}.intersection(path):
            raise ValueError("直接估计股权金额和盈利倍数法不能叠加")
        equity = number(path, "exit_yi")
    else:
        earnings = number(path, "earnings_yi", positive=True)
        extra = number(path, "extra_yi")
        # 初筛可只问现价要求几倍，不能用今天的股价反过来给退出金额定锚。
        equity = None if screen and "pe" not in path else earnings * number(path, "pe", positive=True) + extra
    if equity is not None and not isfinite(equity):
        raise ValueError("期末股权金额越界")
    pay = {}
    if not isinstance(path.get("dividends"), list):
        raise ValueError("请逐路径给出剩余每股分配，无分配填 []")
    for day, amount in path["dividends"]:
        if not start < dated({"day":day}, "day") <= end:
            raise ValueError("分配须在计价日之后且不晚于原终点")
        pay[day] = pay.get(day, 0.) + number({"amount":amount}, "amount")
    owner = number(path, "owner_yi") if path.get("owner_yi") is not None else None
    return dict(pay=pay, terminal=equity/shares if equity is not None else None, owner_yi=owner,
                owner_terminal=owner/shares if owner is not None else None)


def window(cfg):
    if not isinstance(cfg, dict) or cfg.get("strategy") != "turnaround":
        raise ValueError("需明确指定 turnaround 策略")
    if "initial" in cfg or "revision" in cfg:
        raise ValueError("反转路径不能混用原三年估值输入，请单独重建")
    origin, start, end = (dated(cfg, key) for key in ("origin", "as_of", "end"))
    try:
        anniversary = origin.replace(year=origin.year+1)
    except ValueError:  # 闰年 2 月 29 日
        anniversary = date(origin.year+1, 2, 28)
    if start < origin or not origin < end <= anniversary:
        raise ValueError("须保留原起点及不超过一年的原终点，不能滚动延长")
    return origin, start, end


def terms(cfg, end):
    quote = number(cfg, "quote", positive=True)
    if cfg.get("cost") is not None:
        number(cfg, "cost", positive=True)
    buy, sell, tax = (number(cfg, k) for k in ("buy_fee", "sell_fee", "dividend_tax"))
    if max(buy, sell, tax) >= 1:
        raise ValueError("税费率须为小于 1 的小数")
    data = dict(buy=buy, sell=sell, tax=tax, n=number(cfg,"shares_yi",positive=True),
                end=str(end), days=365.25)
    return quote, data


def screen_gap(cfg):
    """先反推现价的要求，不给初筛结果附上可交易的价格。"""
    _, start, end = window(cfg)
    if start >= end:
        raise ValueError("窗口已到期")
    if "next_review" in cfg and not start < dated(cfg,"next_review") <= end:
        raise ValueError("先检查原验证日期和到期证据")
    if cfg.get("pricing_paused") or cfg.get("grade") == "D" or cfg.get("event") in ("invalidated","realized"):
        raise ValueError("先处理评级、暂停或事件失效条件")
    quote, data = terms(cfg, end)
    rows = cfg.get("paths")
    if not isinstance(rows, list) or not rows:
        raise ValueError("缺核查路径")
    years = (end-start).days/data["days"]
    impact = []
    for p in rows:
        if not isinstance(p, dict) or not isinstance(p.get("state"),str) or not p["state"].strip():
            raise ValueError("标明待核假设")
        case = path_cash(p, start, end, screen=True)

        def required(rate, buy, sell, tax):
            gross = quote*(1+buy)*(1+rate)**years
            payout = fsum(a*(1-tax)*(1+rate)**((end-date.fromisoformat(day)).days/data["days"])
                          for day,a in case["pay"].items())
            equity = max(0.,gross-payout)/(1-sell)*p["shares_yi"]
            result = dict(required_equity_yi=equity)
            if case["terminal"] is not None:
                result["headroom_yi"] = case["terminal"]*p["shares_yi"]-equity
            if "earnings_yi" in p:
                operating = max(0., equity-p["extra_yi"])
                result["required_pe"] = operating/p["earnings_yi"]
                if "pe" in p:
                    result["required_earnings_yi"] = operating/p["pe"]
            return result

        # 市场解释按独立股权回报假设，不带个人税费或个人目标。
        market = required(cfg["cost"],0,0,0) if cfg.get("cost") is not None else None
        impact.append(dict(state=p["state"], market=market,
                           target=required(RATES[0],data["buy"],data["sell"],data["tax"])))
    return dict(end=str(end), screen_only=True, gaps=impact)


def evaluate_turnaround(cfg):
    """计算不替代取证与复核。未审核的价格只供试算，失效后不能继续引用。"""
    origin, start, end = window(cfg)
    header = dict(strategy="turnaround", origin=str(origin), as_of=str(start), end=str(end))

    def stop(reason):
        return dict(**header, pricing_paused=True, reason=reason)

    if start >= end:
        return stop("已到期，重评事件和剩余权益")
    for key in ("reviewed", "pricing_paused"):
        if type(cfg.get(key, False)) is not bool:
            raise ValueError(f"{key} 必须是布尔值")
    if cfg.get("pricing_paused") or cfg.get("grade") == "D":
        return stop("暂停定价或评级否决")
    phase = cfg.get("event")
    if phase in ("invalidated", "realized"):
        return stop("事件证伪或兑现，停止沿用原价并复核退出")
    if phase not in ("pending", "confirmed") or cfg.get("grade") not in ("A","B","C"):
        raise ValueError("核对事件状态和公司评级")
    review = dated(cfg, "next_review")
    if review > end:
        raise ValueError("复核不能晚于策略终点")
    if review <= start:
        return stop("已到验证日，先核对证据")
    quote, data = terms(cfg, end)
    buy, sell, tax = data["buy"], data["sell"], data["tax"]
    paths = cfg.get("paths")
    if not isinstance(paths, list) or not all(isinstance(p, dict) for p in paths):
        raise ValueError("请提供经营与市场定价的联合路径")
    if {p.get("state") for p in paths} != {"upside", "normal", "delay", "failure"}:
        raise ValueError("须覆盖超额、正常、延迟、失败四类，可按定价反应继续拆分")
    cases = [dict(**path_cash(p, start, end), state=p["state"], weight=number(p, "weight")) for p in paths]
    if not isclose(fsum(p["weight"] for p in cases), 1., abs_tol=1e-10, rel_tol=0):
        raise ValueError("联合概率之和须为 1")
    cases = [p for p in cases if p["weight"] > 0]

    def average(key):
        if any(p[key] is None for p in cases):
            return None
        return fsum(p["weight"]*p[key] for p in cases)

    dates = sorted({day for p in cases for day in p["pay"]})
    pay = {day:fsum(p["weight"]*p["pay"].get(day, 0.) for p in cases) for day in dates}
    flows = dict(pay=pay, terminal=average("terminal"), owner_terminal=average("owner_terminal"))
    if not flows["terminal"] and not sum(pay.values()):
        return stop("无正的每股回收，不能给出正的买入上限")
    output = price(data, cfg, flows)
    if output["irr"] is None or output["hold"] is None:
        # 现价仅影响回报测算。即将到期的年化数值失真时，不能把触线样本删掉。
        output["annualization_warning"] = "部分年化无法可靠回代，改核累计回报和原期限折现差额"
    limit = output["prices"][0]
    years = (end-start).days / data["days"]
    for p in cases:
        proceeds = sum(p["pay"].values())*(1-tax) + p["terminal"]*(1-sell)
        # 只消除保本等式在浮点运算中的舍入误差，不按分取整，不免除实际费用。
        p["net_return"] = [0. if isclose(proceeds, cost, rel_tol=1e-14) else proceeds/cost-1
                           for cost in (quote*(1+buy), limit*(1+buy))]
    output.update(**header, **flows, inputs=data, equity=average("owner_yi"), cases=cases,
                  next_review=str(review), event=phase, horizon_target=(1+RATES[0])**years-1,
                  net_return=fsum(p["weight"]*p["net_return"][0] for p in cases),
                  loss_weight=fsum(p["weight"] for p in cases if p["net_return"][0]<0))
    if phase == "pending":
        output["entry_restriction"] = "经营未确认，买点未启用"
    if not cfg.get("reviewed"):
        return dict(**stop("未完成独立复核，仅试算"), diagnostic=output)
    return output


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--screen"]):
            raise ValueError("可指定 --screen 作反推，省略时作概率估值")
        compute = screen_gap if sys.argv[1:] else evaluate_turnaround
        print(json.dumps(compute(json.load(sys.stdin)), indent=2,
                         ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError, OverflowError, KeyError) as exc:
        sys.exit(f"无法复算困境反转估值，{exc}")
