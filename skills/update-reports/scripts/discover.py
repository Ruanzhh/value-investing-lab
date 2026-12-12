"""公开 A 股初筛。只向两家公开行情源发送固定查询及公开代码，不读取任何持仓。"""
import argparse
from collections import Counter
from datetime import date
import json
import math
import re
from statistics import median
import subprocess
from urllib.parse import urlencode

FIELDS = ("SECURITY_CODE,SECURITY_NAME_ABBR,SECUCODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE,"
          "WEIGHTAVG_ROE,DEDUCT_BASIC_EPS,PARENT_NETPROFIT,MGJYXJJE,BPS,PUBLISHNAME,SJLTZ")
API = "https://datacenter-web.eastmoney.com/api/data/v1/get?"
QUOTES = "https://qt.gtimg.cn/q="


def get(url):
    return subprocess.check_output(["curl", "-q", "-fsS", "--max-time", "30",
                                    "--retry", "2", url])


def statements(end, cutoff):
    data = {}
    pages = page = 1
    total = None
    while page <= pages:
        params = dict(sortColumns="SECURITY_CODE", sortTypes=1, pageSize=500, pageNumber=page,
                      reportName="RPT_LICO_FN_CPD", columns=FIELDS, source="WEB", client="WEB",
                      filter=f"""(REPORTDATE='{end}')(SECURITY_TYPE_CODE="058001001")""")
        result = json.loads(get(API + urlencode(params, safe=",")))["result"]
        if not result or not result["data"]:
            raise ValueError(f"{end} 缺财报数据")
        if total is not None and total != result["count"]:
            raise ValueError("分页期间样本变化，请重跑")
        pages, total = result["pages"], result["count"]
        for row in result["data"]:
            code = row["SECURITY_CODE"]
            if (code in data or not re.fullmatch(r"[0-9]{6}", code)
                    or row["REPORTDATE"][:10] != str(end)):
                raise ValueError(f"{end} 重复代码或报表期错误 {code}")
            dates = [row[k] for k in ("NOTICE_DATE", "UPDATE_DATE")]
            data[code] = row if all(t and date.fromisoformat(t[:10]) <= cutoff for t in dates) else None
        page += 1
    if len(data) != total:
        raise ValueError(f"{end} 分页不完整")
    return data


def quotes(symbols, close):
    out = {}
    for i in range(0, len(symbols), 40):
        batch = symbols[i:i+40]
        raw = get(QUOTES + ",".join(batch)).decode("gb18030")
        for symbol, body in re.findall(r'v_(\w+)="([^"]*)"', raw):
            f = body.split("~")
            if (symbol not in batch or len(f) <= 45 or f[2] != symbol[2:]
                    or not re.fullmatch(close.strftime("%Y%m%d") + r"[0-9]{6}", f[30])
                    or f[30][8:] < "150000" or "ST" in f[1].upper() or "退" in f[1]):
                continue
            try:
                price, volume, cap = map(float, (f[3], f[6], f[45]))
            except ValueError:
                continue
            if all(math.isfinite(x) and x > 0 for x in (price, volume, cap)):
                out[f[2]] = price, cap * 1e8
    return out


def quality(history, latest, roe):
    if not latest or not all(history):
        return "缺历史或披露日期"
    if not latest["PUBLISHNAME"] or re.search("银行|保险|证券|多元金融", latest["PUBLISHNAME"]):
        return "行业另评"
    # 季报汇总通常没有扣非基本 EPS，不能用缺值推断亏损。只在年报使用。
    keys = ("PARENT_NETPROFIT", "BPS")
    annual = ("WEIGHTAVG_ROE", "DEDUCT_BASIC_EPS", "MGJYXJJE")
    if any(r[k] is None or not math.isfinite(r[k]) for r in history for k in annual):
        return "年报指标缺失"
    if any(r[k] is None or not math.isfinite(r[k]) for r in history + [latest] for k in keys):
        return "指标缺失"
    if (any(min(r["PARENT_NETPROFIT"], r["BPS"]) <= 0 for r in history + [latest])
            or any(r["DEDUCT_BASIC_EPS"] <= 0 for r in history)):
        return "盈利或净资产"
    if median(r["WEIGHTAVG_ROE"] for r in history) < roe:
        return "历史ROE"
    if sum(r["MGJYXJJE"] > 0 for r in history) < 2:
        return "经营现金流"
    return None


def check_comparative(now, prior):
    """汇总表同期数可能未经追溯，差异只提示查原件。"""
    reported = now["SJLTZ"]
    if not prior or prior <= 0 or reported is None or not math.isfinite(reported):
        return True
    return abs((now["PARENT_NETPROFIT"]/prior - 1)*100 - reported) > .1


def scan(year, period, as_of, close, roe):
    if not (period <= close <= as_of and math.isfinite(roe) and
            (period == date(year, 12, 31) or (period.year == year + 1 and
             (period.month, period.day) in ((3, 31), (6, 30), (9, 30))))):
        raise ValueError("请指定最新年报或其次年一季报、半年报或三季报，检查日期先后")
    years = [statements(date(y, 12, 31), as_of) for y in range(year-2, year+1)]
    annual = period.year == year
    prev = years[-2] if annual else statements(period.replace(year=year), as_of)
    curr = years[-1] if annual else statements(period, as_of)
    omitted = Counter()
    candidates = {}
    for code in sorted(set().union(*years, curr, prev)):
        rows = [table.get(code) for table in years]
        now = curr.get(code)
        reason = quality(rows, now, roe)
        if reason:
            omitted[reason] += 1
            continue
        market = now["SECUCODE"].split(".")[-1].lower()
        if market not in ("sz", "sh", "bj") or not prev.get(code) or prev[code]["PARENT_NETPROFIT"] is None:
            omitted["缺可比同期或市场"] += 1
            continue
        earnings = [r["PARENT_NETPROFIT"] for r in rows]
        ttm = earnings[-1] if annual else earnings[-1] + now["PARENT_NETPROFIT"] - prev[code]["PARENT_NETPROFIT"]
        if not math.isfinite(ttm) or ttm <= 0:
            omitted["滚动亏损或缺失"] += 1
            continue
        candidates[market+code] = (rows, now, median(earnings), ttm)
    prices = quotes(list(candidates), close)
    output = []
    for symbol, (rows, now, normal, ttm) in candidates.items():
        code = symbol[2:]
        if code not in prices:
            omitted["报价缺失、过期、风险警示或无成交"] += 1
            continue
        price, cap = prices[code]
        output.append(dict(code=code, name=now["SECURITY_NAME_ABBR"], industry=now["PUBLISHNAME"],
                           close=price, cap_yi=cap/1e8, check_comparative=check_comparative(
                               now, prev[code]["PARENT_NETPROFIT"]),
                           roe=[r["WEIGHTAVG_ROE"] for r in rows],
                           positive_cfo_years=sum(r["MGJYXJJE"] > 0 for r in rows),
                           profit_yoy_pct=now["SJLTZ"], ttm_pe=cap/ttm, median_profit_pe=cap/normal,
                           screen_pe=cap/min(ttm, normal)))
    return dict(year=year, period=str(period), as_of=str(as_of), close=str(close), roe_min=roe,
                report_counts=[len(t) for t in (years if annual else years+[prev, curr])], excluded=omitted,
                leads=sorted(output, key=lambda r: (r["screen_pe"], r["code"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True)
    for name in ("period", "as-of", "close"):
        parser.add_argument("--"+name, type=date.fromisoformat, required=True)
    parser.add_argument("--roe", type=float, default=12.)
    args = parser.parse_args()
    print(json.dumps(scan(**vars(args)), ensure_ascii=False, allow_nan=False))
