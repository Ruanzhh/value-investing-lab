"""仅供四份 2026-12-15 历史报告在原日期重现计算。无筛选或现行定价入口。"""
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


def path_cash(path, start, end):
    """先在路径内除以该路径的期末股本，再按原股东每股加权。"""
    shares = number(path, "shares_yi", positive=True)
    equity = number(path, "exit_yi")
    pay = {}
    if not isinstance(path.get("dividends"), list):
        raise ValueError("请逐路径给出剩余每股分配，无分配填 []")
    for day, amount in path["dividends"]:
        if not start < dated({"day":day}, "day") <= end:
            raise ValueError("分配须在计价日之后且不晚于原终点")
        pay[day] = pay.get(day, 0.) + number({"amount":amount}, "amount")
    owner = number(path, "owner_yi") if path.get("owner_yi") is not None else None
    return dict(pay=pay, terminal=equity/shares, owner_yi=owner,
                owner_terminal=owner/shares if owner is not None else None)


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


def reproduce(cfg):
    """保留原报告的输入、输出与敏感性试算，拒绝更换日期或启用买点。"""
    origin, start, end = (dated(cfg, key) for key in ("origin", "as_of", "end"))
    if (origin != start or start != date(2026, 12, 15) or end != date(2027, 12, 15)
            or cfg.get("event") != "pending" or cfg.get("grade") != "C"):
        raise ValueError("仅支持原研究时点的历史复算")
    header = dict(strategy=cfg["strategy"], origin=str(origin), as_of=str(start), end=str(end))

    def stop(reason):
        return dict(**header, pricing_paused=True, reason=reason)

    if cfg.get("pricing_paused"):
        return stop("暂停定价或评级否决")
    review = dated(cfg, "next_review")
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
                  next_review=str(review), event=cfg["event"], horizon_target=(1+RATES[0])**years-1,
                  net_return=fsum(p["weight"]*p["net_return"][0] for p in cases),
                  loss_weight=fsum(p["weight"] for p in cases if p["net_return"][0]<0))
    output["entry_restriction"] = "经营未确认，买点未启用"
    if not cfg.get("reviewed"):
        return dict(**stop("未完成独立复核，仅试算"), diagnostic=output)
    return output
