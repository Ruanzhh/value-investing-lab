"""公开 A 股初筛。只向公开数据源发送固定查询及公开代码，不读取任何持仓。"""
import argparse
from collections import Counter
from datetime import date, timedelta
import json
import math
import re
from statistics import median
from pathlib import Path
import subprocess
from urllib.parse import urlencode

FIELDS = ("SECURITY_CODE,SECURITY_NAME_ABBR,SECUCODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE,"
          "WEIGHTAVG_ROE,DEDUCT_BASIC_EPS,PARENT_NETPROFIT,MGJYXJJE,BPS,PUBLISHNAME,SJLTZ"
          ",YSTZ,TOTAL_OPERATE_INCOME,XSMLL,BASIC_EPS")
API = "https://datacenter-web.eastmoney.com/api/data/v1/get?"
QUOTES = "https://qt.gtimg.cn/q="


def get(url):
    return subprocess.check_output(["curl", "-q", "-fsS", "--max-time", "30",
                                    "--retry", "2", url])


INDEX_SIZE = {"930713": 50, "000922": 100}


def constituents(index, close):
    try:
        import xlrd
    except ImportError as error:
        raise SystemExit("指数核查需要 xlrd，未读取任何指数。可另行运行不含 --indices 的财务初筛。") from error
    url = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/"
    sheet = xlrd.open_workbook(file_contents=get(url+index+"cons.xls")).sheet_by_index(0)
    return parse_index(index, close, sheet.get_rows())


def parse_index(index, close, rows):
    rows = iter(rows)
    headers = [str(cell.value).split()[0] for cell in next(rows)]
    if not headers[4].startswith("成份券代码"):
        raise ValueError("中证样本列发生变化")
    result = {}
    for row in rows:
        day, actual, _, _, code, name = [str(cell.value) for cell in row[:6]]
        if (day != close.strftime("%Y%m%d") or actual != index or code in result
                or not re.fullmatch("[0-9]{6}", code)):
            raise ValueError("指数样本日、指数代码或成份券代码不符")
        result[code] = name
    if len(result) != INDEX_SIZE[index]:
        raise ValueError("指数样本数量不符，核对编制规则")
    return result


def pages(report, fields, condition, order):
    page, count, seen = 1, None, 0
    while True:
        params = dict(sortColumns=order, sortTypes=",".join("1" for _ in order.split(",")),
                      pageSize=500, pageNumber=page, reportName=report, columns=fields,
                      source="WEB", client="WEB", filter=condition)
        response = json.loads(get(API + urlencode(params, safe=",")))
        result = response.get("result")
        if not result or not result["data"]:
            raise ValueError(f"{report} 缺数据，请核对接口和期间")
        if count is not None and count != result["count"]:
            raise ValueError("分页期间样本变化，请重跑")
        count = result["count"]
        seen += len(result["data"])
        yield from result["data"]
        if page >= result["pages"]:
            if seen != count:
                raise ValueError(f"{report} 分页不完整")
            return
        page += 1


def statements(end, cutoff):
    data = {}
    condition = f"""(REPORTDATE='{end}')(SECURITY_TYPE_CODE="058001001")"""
    for row in pages("RPT_LICO_FN_CPD", FIELDS, condition, "SECURITY_CODE"):
        code = row["SECURITY_CODE"]
        if (code in data or not re.fullmatch(r"[0-9]{6}", code)
                or row["REPORTDATE"][:10] != str(end)):
            raise ValueError(f"{end} 重复代码或报表期错误 {code}")
        dates = [row[k] for k in ("NOTICE_DATE", "UPDATE_DATE")]
        data[code] = row if all(t and date.fromisoformat(t[:10]) <= cutoff for t in dates) else None
    return data


def dividends(close):
    """最近两个365天窗口按除息日归集。送转时不把不同股份基准的金额直接相加。"""
    fields = ("SECURITY_CODE,EX_DIVIDEND_DATE,REPORT_DATE,NOTICE_DATE,ASSIGN_PROGRESS,"
              "PRETAX_BONUS_RMB,BONUS_IT_RATIO")
    condition = f"(EX_DIVIDEND_DATE>'{close-timedelta(days=730)}')(EX_DIVIDEND_DATE<='{close}')"
    payouts, seen, uncertain = {}, set(), set()
    for row in pages("RPT_SHAREBONUS_DET", fields, condition, "SECURITY_CODE,EX_DIVIDEND_DATE,REPORT_DATE"):
        code = row["SECURITY_CODE"]
        day = date.fromisoformat(row["EX_DIVIDEND_DATE"][:10])
        age = (close-day).days
        key = code, day, row["REPORT_DATE"]
        if key in seen or not 0 <= age < 730:
            raise ValueError("重复或越界分红记录")
        seen.add(key)
        if (row["ASSIGN_PROGRESS"] != "实施分配" or row["BONUS_IT_RATIO"]
                or not row["NOTICE_DATE"] or date.fromisoformat(row["NOTICE_DATE"][:10]) > close):
            uncertain.add(code)
            continue
        cash = row["PRETAX_BONUS_RMB"]
        if cash and cash > 0:
            payouts.setdefault(code, [0., 0.])[age//365] += cash/10
    return payouts, uncertain


def financials(period, codes):
    if not codes:
        return {}
    # 该公开接口批量请求受限，按双代码核对返回的公司与报告期。
    if len(codes) > 2:
        keys = sorted(codes)
        return {c: r for i in range(0, len(keys), 2)
                for c, r in financials(period, keys[i:i+2]).items()}
    values = ",".join(f'"{code}"' for code in sorted(codes))
    condition = f"(REPORT_DATE='{period}')(SECURITY_CODE in ({values}))"
    out = {}
    params = dict(reportName="RPT_F10_FINANCE_MAINFINADATA", columns="ALL", pageSize=2,
                  filter=condition, source="WEB", client="WEB")
    result = json.loads(get(API + urlencode(params).replace("+", "%20")))["result"]
    if not result or result["count"] != len(result["data"]):
        raise ValueError("金融专项指标响应不完整")
    for row in result["data"]:
        code = row["SECURITY_CODE"]
        if code not in codes or code in out or row["REPORT_DATE"][:10] != str(period):
            raise ValueError("金融指标代码或报告期不符")
        out[code] = row
    return out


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


ROUTES = ("成长创新", "消费品牌", "制造与其他盈利企业", "银行", "保险", "公用事业与红利", "能源与周期资源")
CONSUMER = re.compile("食品|白酒|饮料|调味|白色家电|黑色家电|小家电|厨卫电器|家居|服装|化妆品|个护|酒店|旅游|饰品|零售|乳品")
RESOURCES = re.compile("煤炭|油气|炼化|油服|焦炭|工业金属|能源金属|贵金属|小金属|冶钢|普钢|特钢|水泥")
UTILITIES = re.compile("电力|燃气|铁路公路|通信服务|环境治理|航运港口")
BANK = {"nim_pct":"NET_INTEREST_MARGIN", "npl_pct":"NONPERLOAN",
        "coverage_pct":"BLDKBBL", "cet1_pct":"HXYJBCZL"}
INSURANCE = {"life_nbv_cny":"NBV_LIFE", "nbv_margin_pct":"NBV_RATE", "net_roi_pct":"NET_ROI"}


def valid(n):
    return type(n) in (float, int) and math.isfinite(n)


def series(rows, key):
    values = [r.get(key) if r else None for r in rows]
    return values if all(valid(x) for x in values) else []


def metrics(rows, now, prior, quote, annual, cash, uncertain, extra):
    price, cap = quote
    profits = series(rows, "PARENT_NETPROFIT")
    history = series(rows[-3:], "PARENT_NETPROFIT")
    roe = series(rows[-3:], "WEIGHTAVG_ROE")
    ops = series(rows[-3:], "MGJYXJJE")
    eps = series(rows[-3:], "BASIC_EPS")
    bps, profit = now["BPS"], now["PARENT_NETPROFIT"]
    previous = prior and prior["PARENT_NETPROFIT"]
    ttm = profit if annual else None
    if not annual and series([rows[-1], now, prior], "PARENT_NETPROFIT"):
        ttm = rows[-1]["PARENT_NETPROFIT"] + profit - previous
    pe = cap/ttm if valid(ttm) and ttm > 0 else None
    normal = cap/median(history) if history and median(history) > 0 else None
    five = median(profits) if profits else None
    comparable = valid(previous) and valid(profit) and not check_comparative(now, previous)
    industry = now["PUBLISHNAME"] or ""
    data = dict(code=now["SECURITY_CODE"], name=now["SECURITY_NAME_ABBR"], industry=industry,
                close=price, cap_yi=cap/1e8, check_comparative=not comparable,
                roe=roe, deduct_eps=series(rows[-3:], "DEDUCT_BASIC_EPS"),
                positive_cfo_years=sum(v > 0 for v in ops) if ops else None,
                profit_yoy_pct=now["SJLTZ"], sales_yoy_pct=now.get("YSTZ"),
                gross_margin_pct=now.get("XSMLL"), ttm_pe=pe, median_profit_pe=normal,
                screen_pe=max(pe, normal) if pe and normal else None,
                pb=price/bps if valid(bps) and bps > 0 else None,
                cycle_pe=cap/five if five and five > 0 else None,
                dividend_check=uncertain, dps=None if uncertain else cash,
                yield_pct=100*cash[0]/price if cash and not uncertain and cash[0] else None,
                eps_median=median(eps) if eps else None, routes=[])
    fields = BANK if "银行" in industry else INSURANCE if "保险" in industry else {}
    data.update({k:extra.get(v) for k, v in fields.items()})
    if fields:
        data["missing_fields"] = [k for k in fields if not valid(data[k])]
    if valid(now.get("TOTAL_OPERATE_INCOME")) and now["TOTAL_OPERATE_INCOME"] > 0:
        data["net_margin_pct"] = 100*profit/now["TOTAL_OPERATE_INCOME"] if valid(profit) else None
    return data


def classify(x, classic):
    """各入口独立判断，不能先通过成熟企业筛选才有资格走专项入口。"""
    industry, routes = x["industry"], x["routes"]
    if "银行" in industry or "保险" in industry:
        routes.append("银行" if "银行" in industry else "保险")
        return
    if not industry or re.search("证券|多元金融", industry):
        return
    if RESOURCES.search(industry):
        routes.append("能源与周期资源")
    sales, growth = x["sales_yoy_pct"], x["profit_yoy_pct"]
    if valid(sales) and sales >= 20 and valid(growth) and growth >= 20:
        routes.append("成长创新")
    if classic and not RESOURCES.search(industry) and not UTILITIES.search(industry):
        routes.append("消费品牌" if CONSUMER.search(industry) else "制造与其他盈利企业")
    cash = x["dps"]
    if UTILITIES.search(industry) or (cash and min(cash) > 0 and x["yield_pct"] >= 3):
        routes.append("公用事业与红利")


def priority(route, x):
    """同一路径内的核查顺序，缺关键量时只留线索。"""
    if not x["pb"]:
        return None
    if route in ("银行", "保险"):
        if not x["roe"] or min(x["roe"]) <= 0:
            return None
        if route == "银行" and not all(valid(x[k]) for k in ("npl_pct", "coverage_pct", "cet1_pct")):
            return None
        if route == "保险" and not any(valid(x[k]) for k in INSURANCE):
            return None
        return x["pb"] / (median(x["roe"])/100)
    if route == "公用事业与红利":
        cash = x["dps"]
        if (not cash or min(cash) <= 0 or not x["ttm_pe"] or x["check_comparative"]
                or not x["positive_cfo_years"]
                or x["positive_cfo_years"] < 2 or not x["eps_median"]
                or x["eps_median"] < min(cash)):
            return None
        return x["close"]/min(cash)
    if route == "能源与周期资源":
        return x["cycle_pe"]
    if x["check_comparative"] or not x["ttm_pe"]:
        return None
    if route == "成长创新":
        return x["ttm_pe"]
    return x["screen_pe"]


# 只用于分散核查样本。行业名不能证明公司来自 AI 的收入。
SEGMENTS = {
    "成长创新": {"芯片与计算": "半导体|计算机设备", "互联与元件": "通信设备|元件|光学光电子",
             "软件服务": "软件开发|IT服务", "制造与配套": "消费电子|专用设备|电网设备|自动化设备"},
    "公用事业与红利": {"电力": "电力", "公共服务": "燃气|铁路公路|通信服务|环境治理|航运港口"},
    "能源与周期资源": {"煤炭": "煤炭|焦炭", "油气": "油气|炼化|油服", "金属": "金属|冶钢|普钢|特钢"},
}


def sample_order(route, ranked, pool):
    """让不同经营机制先各有一次核查机会，组内保持价格顺序。"""
    if route == "银行" and ranked:
        keys = ("npl_pct", "coverage_pct", "cet1_pct")
        npl, coverage, capital = (median(pool[c][k] for c in ranked) for k in keys)

        def weaker(c):
            x = pool[c]
            return x["npl_pct"] > npl or x["coverage_pct"] < coverage or x["cet1_pct"] < capital

        return sorted(ranked, key=weaker)
    groups = SEGMENTS.get(route)
    if not groups:
        return ranked

    def segment(code):
        industry = pool[code]["industry"]
        return next((g for g, pattern in groups.items() if re.search(pattern, industry)), "其他")

    return interleave(ranked, segment)


def interleave(ranked, group):
    """每组的第一家先于任何组的第二家，轮内沿用原顺序。"""
    buckets, round_number = Counter(), {}
    for code in ranked:
        label = group(code)
        buckets[label] += 1
        round_number[code] = buckets[label]
    return sorted(ranked, key=round_number.get)


def summarize(pool, tracked, include, reasons, reported=(), retired=()):
    by_route, coverage, shortlist = {}, {}, []
    used = set(tracked).union(reported, retired)
    for route in ROUTES:
        members = [x for x in pool.values() if route in x["routes"]]
        ranked = sorted((key, x["code"]) for x in members if (key := priority(route, x)) is not None)
        by_route[route] = [code for _, code in ranked]
        available = [c for c in by_route[route] if c not in used]
        counts = Counter()
        for code in sample_order(route, available, pool):
            industry = pool[code]["industry"]
            if route not in ("银行", "保险") and counts[industry] >= 2:
                continue
            shortlist.append(dict(code=code, name=pool[code]["name"], route=route))
            used.add(code)
            counts[industry] += 1
            if sum(counts.values()) == 6:
                break
        coverage[route] = dict(found=len(members), ranked=len(ranked), selected=sum(counts.values()))
    focus = {}
    for code in include:
        x = pool.get(code)
        ranked_in = [k for k in ROUTES if code in by_route[k]]
        status = reasons.get(code, "已覆盖" if ranked_in else "缺可比指标，待补查")
        focus[code] = dict(tracked=code in tracked, reported=code in reported,
                           revisit=code not in tracked and (code in reported or code in retired),
                           routes=x["routes"] if x else [],
                           ranked_in=ranked_in, status=status)
    return dict(coverage=coverage, by_route=by_route, shortlist=shortlist, focus=focus)


def crosscheck(indices, pool, leads, reasons, summary, tracked):
    """用外部样本查漏。保留每家缺口，只有可比较的池外遗漏才进入补查。"""
    old = {x["code"] for x in leads}
    used = set(tracked) | {x["code"] for x in summary["shortlist"]}
    checks = {}
    for index, members in indices.items():
        misses, candidates = {}, []
        for code, name in members.items():
            x = pool.get(code)
            if not x or not x["routes"]:
                misses[code] = dict(name=name, reason=reasons.get(code, "不在当期样本"))
                if (not x or not x["pb"] or not x["ttm_pe"] or x["check_comparative"]
                        or not x["industry"] or re.search("证券|多元金融", x["industry"])):
                    continue
                if index == "930713":
                    candidates.append((x["ttm_pe"], code))
                elif x["dps"] and min(x["dps"]) > 0:
                    candidates.append((x["close"]/min(x["dps"]), code))
        chosen = []
        for _, code in sorted(candidates):
            if code not in used:
                chosen.append(code)
                used.add(code)
                summary["shortlist"].append(dict(code=code, name=members[code], route=index+"补查"))
                if len(chosen) == 2:
                    break
        checks[index] = dict(size=len(members), classic=len(old.intersection(members)),
                             matched=len(members)-len(misses), missed=misses, selected=chosen)
    return checks


# 困境反转是跨行业线索，独立于七类入口和滚动市盈率。
INCOME = "DEDUCT_PARENT_NETPROFIT,PARENT_NETPROFIT,TOTAL_OPERATE_INCOME"
CFO = "NETCASH_OPERATE"
RECOVERY = ("三项改善", "扣非与一项改善")


def recovery_data(end, cutoff, base):
    """业绩表约束公告与更新日期，再核利润表和现金流量表的代码、期间、公告日。"""
    data = {}
    condition = f"""(REPORT_DATE='{end}')(SECURITY_TYPE_CODE="058001001")"""
    for report, fields in (("RPT_DMSK_FN_INCOME", INCOME), ("RPT_DMSK_FN_CASHFLOW", CFO)):
        seen = set()
        for row in pages(report, "SECURITY_CODE,REPORT_DATE,NOTICE_DATE,"+fields,
                         condition, "SECURITY_CODE"):
            code = row["SECURITY_CODE"]
            if (code in seen or not re.fullmatch("[0-9]{6}", code)
                    or row["REPORT_DATE"][:10] != str(end)):
                raise ValueError(f"{report} {end} 代码重复或期间不符")
            seen.add(code)
            ref = base.get(code)
            if not ref or not row["NOTICE_DATE"] or date.fromisoformat(row["NOTICE_DATE"][:10]) > cutoff:
                continue
            if fields == INCOME:
                # 不能拿追溯调整后的扣非配旧的收入、归母数据。
                if not all(valid(ref.get(k)) and valid(row[k]) and
                           math.isclose(ref[k], row[k], rel_tol=0, abs_tol=.01)
                           for k in ("TOTAL_OPERATE_INCOME", "PARENT_NETPROFIT")):
                    continue
                data[code] = dict(sales=row["TOTAL_OPERATE_INCOME"], core=row["DEDUCT_PARENT_NETPROFIT"],
                                  profit=row["PARENT_NETPROFIT"], sales_pct=ref.get("YSTZ"),
                                  profit_pct=ref.get("SJLTZ"),
                                  known_from=max(ref.get("NOTICE_DATE") or "", ref.get("UPDATE_DATE") or "",
                                                 row["NOTICE_DATE"])[:10])
            elif code in data:
                data[code]["cash"] = row[CFO]
                data[code]["known_from"] = max(data[code]["known_from"], row["NOTICE_DATE"][:10])
    return data


def comparable_pair(pair, *, require_cash=True):
    """顺序为上年、本年。核实扣非受挫可单查利润表，拆季和排序必须有现金流量表。"""
    old, new = pair
    keys = ("sales", "core", "profit", "cash") if require_cash else ("sales", "core", "profit")
    if not all(series(pair, key) for key in keys):
        return False
    for key in ("sales", "profit"):
        rate = new.get(key+"_pct")
        if not old[key] or not valid(rate) or abs(100*(new[key]-old[key])/abs(old[key])-rate) > .1:
            return False
    return True


def quarter_change(current, preceding):
    """同口径累计表还原单季。跨年时先单独取上年全年与前三季。"""
    if not comparable_pair(current) or (preceding and not comparable_pair(preceding)):
        return None
    values = {k: [r[k]-(preceding[i][k] if preceding else 0) for i, r in enumerate(current)]
              for k in ("sales", "core", "cash")}
    return values if min(values["sales"]) > 0 else None


def improving_items(values):
    return {k for k, (previous, current) in values.items() if current > max(0, previous)}


def positive_recovery(values):
    return improving_items(values) == {"sales", "core", "cash"}


def core_setback(pair):
    if not pair or not comparable_pair(pair, require_cash=False):
        return False
    old, new = series(pair, "core")
    return new < 0 or (old > 0 and new <= .8*old)


def recovery_signal(baseline, last, current, preceding):
    """只用本季开始前的压力判断能否谈修复。本期才受挫的公司留待下轮。"""
    pressure = []
    if last <= .8*baseline:
        pressure.append("上年归母低于历史中位数至少两成")
    prior_setback = core_setback(preceding)
    if prior_setback:
        pressure.append("季前累计扣非亏损或同比下降至少两成")
    if not comparable_pair(current) or (preceding and not comparable_pair(preceding)):
        pending = dict(stage="同期缺项或口径待核", pressure=pressure)
        if prior_setback:
            pending["preceding_core_yuan"] = series(preceding, "core")
        if core_setback(current):
            pending["ytd_core_yuan"] = series(current, "core")
        return pending
    if not pressure:
        if core_setback(current):
            return dict(stage="本期受挫待跟踪", ytd_core_yuan=series(current, "core"))
        return dict(stage="未见受挫")
    quarter = quarter_change(current, preceding)
    if not quarter:
        return dict(stage="同期缺项或口径待核", pressure=pressure)
    sales, core, cash = (quarter[k] for k in ("sales", "core", "cash"))
    demand = sales[1] > sales[0]
    earnings = core[1] > core[0]
    collection = cash[1] > max(0, cash[0])
    if earnings and (demand or collection):
        stage = RECOVERY[0 if demand and collection else 1]
    else:
        stage = "信号分化" if demand or earnings or collection else "未见改善"
    return dict(stage=stage, pressure=pressure, preceding_core_yuan=series(preceding, "core"),
                quarter_yuan=quarter)


def beijing_closes(symbol, close, count):
    """北交所缺前复权日线时，用新浪原始收盘和除权日因子还原至报价日。"""
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={symbol}&scale=240&ma=no&datalen={max(80, count)}")
    bars = json.loads(get(url))
    rows = [(date.fromisoformat(b["day"]), b) for b in bars]
    rows = [(day, b) for day, b in rows if day <= close][-count:]
    url = f"https://finance.sina.com.cn/realstock/company/{symbol}/qfq.js"
    # 只解析首行指定代码的 JSON，不执行脚本。
    name, _, data = get(url).splitlines()[0].decode("ascii").partition("=")
    if name != f"var {symbol}qfq":
        raise ValueError("复权因子代码不符")
    doc = json.loads(data.rstrip(";"))
    factors = [(date.fromisoformat(r["d"]), float(r["f"])) for r in doc["data"]]
    if (not factors or doc["total"] != len(factors) or factors[0][1] != 1
            or any(a[0] <= b[0] for a, b in zip(factors, factors[1:]))
            or not all(math.isfinite(f) and f > 0 for _, f in factors)):
        raise ValueError("复权因子缺失或顺序异常")

    def factor(day):
        for start, value in factors:
            if start <= day:
                return value
        raise ValueError("复权因子未覆盖交易日")

    end = factor(close)
    return [(day, float(b["close"]) * end / factor(day), float(b["volume"])) for day, b in rows]


def adjusted_closes(symbol, close, count=61):
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,{close},{count},qfq"
    beijing = re.fullmatch(r"bj[0-9]{6}", symbol)
    try:
        bars = json.loads(get(url))["data"][symbol]["qfqday"]
    except (KeyError, subprocess.CalledProcessError):
        if not beijing:
            raise
        bars = []
    if beijing and bars in (None, []):
        rows = beijing_closes(symbol, close, count)
    else:
        rows = [(date.fromisoformat(r[0]), float(r[2]), float(r[5])) for r in bars]
    days, prices, volumes = map(list, zip(*rows))
    if (not 61 <= len(days) <= count or days[-1] != close or sorted(set(days)) != days
            or not all(math.isfinite(p) and p > 0 for p in prices + volumes)):
        raise ValueError("前复权行情日期或收盘不完整")
    return days, prices


def after_disclosure(days, etf, calendar, prices, known_from):
    """最晚可知日过后首个收盘起算。短序列不能冒充覆盖整段。"""
    if not known_from or known_from < str(max(days[0], calendar[0])):
        return dict(status="披露窗口待核")
    start = next((i for i, day in enumerate(days) if str(day) > known_from), len(days))
    if start >= len(days) - 1:
        return dict(status="披露后不足两个收盘")
    n = len(days) - start
    # 两边独立取首个可交易日。仅比同样长的尾段，会漏掉基准缺首日的情况。
    if [day for day in calendar if str(day) > known_from] != days[start:]:
        return dict(status="披露窗口待核")
    stock = prices[-1] / prices[-n] - 1
    market = etf[-1] / etf[start] - 1
    return dict(status="走强" if stock > max(0, market) else "未满足",
                start=str(days[start]), sessions=len(days)-1-start, stock_pct=100*stock,
                etf_pct=100*market, excess_pp=100*(stock-market))


def price_signals(symbols, close, events=None, spot=None):
    """先锁定核查名单，后标行情。缺失、停牌错期、无前复权数据均不作负信号。"""
    signals = {}
    if not symbols:
        return signals
    errors = (subprocess.CalledProcessError, KeyError, IndexError, TypeError, ValueError)
    # 跨季时披露日可能在最近 61 个收盘之前。按自然日数给交易日条数留足空间。
    counts = {c: max(61, (close - date.fromisoformat(day)).days + 1)
              for c, day in (events or {}).items() if day and c in symbols}

    def history(symbol, count):
        if count > 61:
            try:
                return adjusted_closes(symbol, close, count)
            except errors:
                pass  # 长窗口缺失仍可独立核对最近 20 和 60 日。
        return adjusted_closes(symbol, close)

    try:
        days, etf = history("sh510300", max(counts.values(), default=61))
    except errors:
        return {code: dict(status="基准行情待核") for code in symbols}
    market = etf[-1]/etf[-61]-1
    for code, symbol in symbols.items():
        try:
            calendar, prices = history(symbol, counts.get(code, 61))
            if calendar[-61:] != days[-61:]:
                raise ValueError("交易日错位")
            if (spot and spot.get(code) is not None and
                    not math.isclose(prices[-1], spot[code], rel_tol=0, abs_tol=1e-8)):
                raise ValueError("末日复权价与报价不符")
        except errors:
            signals[code] = dict(status="个股行情待核")
            continue
        short = prices[-1]/prices[-21]-1
        long = prices[-1]/prices[-61]-1
        strong = short > 0 and long > max(0, market)
        signals[code] = dict(status="走强" if strong else "未满足", start=str(days[-61]),
                             stock_20_pct=100*short, stock_60_pct=100*long, etf_60_pct=100*market)
        if events is not None:
            signals[code]["post"] = after_disclosure(days, etf, calendar, prices, events.get(code))
    return signals


def recovery_queues(ranked, cases, trend, excluded):
    """先按经营与两段可比行情分组，再给早期和持续修复分配核查顺序。"""
    windows = {("未满足", "未满足"): "quiet", ("未满足", "走强"): "post_only",
               ("走强", "未满足"): "rolling_only", ("走强", "走强"): "both"}
    groups = {key: {"recent": [], "two_quarters": []} for key in (*windows.values(), "unknown")}
    other = []

    def cash_only(c):
        # 只补上现金这一项，可能是旧款到账。不能因行业不同排到收入或扣非刚改善者前面。
        return cases[c]["newly_improved"] == ["cash"]

    def key(c):
        # 扣非净利率是否守住只决定查证顺序。涨跌幅不参加排序。
        pe = trend[c]["comparable_pe"]
        return (RECOVERY.index(cases[c]["stage"]), cash_only(c), cases[c]["core_margin_change_pp"] < 0,
                pe if pe is not None and pe > 0 else math.inf, c)

    for c in sorted(ranked, key=key):
        case = cases[c]
        if case["two_quarters"] is None or not positive_recovery(case["quarter_yuan"]):
            other.append(c)
            continue
        signal = trend[c]
        pair = signal["status"], signal.get("post", {}).get("status")
        stage = "two_quarters" if case["two_quarters"] else "recent"
        groups[windows.get(pair, "unknown")][stage].append(c)

    def order(group, skip):
        # 去重后各阶段先查不同行业，再轮流取两组，避免少数完整样本挤掉早期线索。
        batches = []
        for codes in group.values():
            for only_cash in (False, True):
                items = [c for c in codes if c not in skip and cash_only(c) == only_cash]
                batches.extend(interleave(items, lambda c: cases[c]["industry"]))
        return interleave(batches, lambda c: cases[c]["two_quarters"])

    ordered = [c for group in groups.values() for c in order(group, ())]
    selected, counts = [], Counter()
    for c in order(groups["quiet"], excluded):
        industry = cases[c]["industry"]
        if counts[industry] >= 2:
            continue
        selected.append(c)
        counts[industry] += 1
        if len(selected) == 6:
            break
    return ordered + other, groups, selected


def turnaround_screen(period, as_of, close, roe, years, prev, curr, pool, summary, known, tracked):
    """在所有有效报价中独立检查，已有报告、退出记录和常规名单均不重复占名额。"""
    def pair(end, tables=None):
        dates = (end.replace(year=end.year-1), end)
        if tables is None:
            tables = [statements(t, as_of) for t in dates]
        return [recovery_data(t, as_of, table) for t, table in zip(dates, tables)]

    before = date(period.year, period.month-2, 1)-timedelta(days=1) if period.month != 3 else None
    current = pair(period, (prev, curr))
    preceding = pair(before) if before else []
    history = years[:4] if period.month == 12 else years[-4:]
    # 一季度的上一季是上年四季度，不能拿两年全年直接比较。只缺补充表时仍保留初筛。
    prior_end = before or date(period.year-1, 12, 31)
    prior_base = (date(prior_end.year, prior_end.month-2, 1)-timedelta(days=1)
                  if prior_end.month != 3 else None)
    try:
        prior = preceding or pair(prior_end, years[-2:])
        base = pair(prior_base) if prior_base else []
    except subprocess.CalledProcessError:
        prior, base = [], []
    cases, counts, ranked, pending = {}, Counter(), [], {}
    for code, now in curr.items():
        if not now:
            continue
        profile = pool.get(code)
        sector = now["PUBLISHNAME"] or ""
        rows = [table.get(code) for table in history]
        last = rows[-1] and rows[-1]["PARENT_NETPROFIT"]
        if not sector or re.search("银行|保险|证券|多元金融", sector):
            result = dict(stage="行业另核")
        elif not valid(last) or not valid(now["BPS"]) or now["BPS"] <= 0:
            result = dict(stage="上年利润或当前净资产待核")
        elif quality(rows[:3], rows[2], roe):
            result = dict(stage="缺历史或未过历史质量筛选")
        else:
            baseline = median(r["PARENT_NETPROFIT"] for r in rows[:3])
            result = recovery_signal(baseline, last, [t.get(code) for t in current],
                                     [t.get(code) for t in preceding])
            result.update(median_profit_yuan=baseline, last_profit_yuan=last)
        stage = result["stage"]
        if code in summary["focus"]:
            summary["focus"][code]["turnaround"] = stage
        if profile is not None:
            counts[stage] += 1
        distressed = result.get("pressure") or "ytd_core_yuan" in result
        if profile is None or stage == "同期缺项或口径待核":
            # 受挫证据不因停牌或本期表缺项而消失。风险警示、无价或口径冲突者不得晋级。
            if distressed:
                reason = "缺有效报价、风险警示或无成交" if profile is None else stage
                pending[code] = dict(name=now["SECURITY_NAME_ABBR"], reason=reason, **result)
            continue
        if distressed or code in summary["focus"]:
            cases[code] = dict(name=now["SECURITY_NAME_ABBR"], industry=sector,
                               routes=profile["routes"], **result)
        if stage in RECOVERY:
            previous = (quarter_change([r.get(code) for r in prior], [r.get(code) for r in base])
                        if prior else None)
            sustained = (positive_recovery(previous) and positive_recovery(result["quarter_yuan"])
                         if previous else None)
            # 时点取所用报表较晚者。字段晚于收盘则本期尚不能观察披露后走势。
            dates = [r.get("known_from") for table in current + (preceding or prior) + base
                     if (r := table.get(code))]
            dates.extend(r[k][:10] for r in rows for k in ("NOTICE_DATE", "UPDATE_DATE") if r.get(k))
            quarter = result["quarter_yuan"]
            old_margin, new_margin = (v / s for v, s in zip(quarter["core"], quarter["sales"]))
            new_items = sorted(improving_items(quarter) - improving_items(previous)) if previous else None
            cases[code].update(previous_quarter_yuan=previous, two_quarters=sustained,
                               newly_improved=new_items, core_margin_change_pp=100 * (new_margin - old_margin),
                               ytd_yuan={k: series([r[code] for r in current], k) for k in quarter},
                               known_from=max(filter(None, dates), default=None))
            ranked.append(code)

    # 先取完整信号再去重。现有研究、退出记录、常规名单与反转线索可以同时命中。
    standard = {r["code"] for r in summary["shortlist"]}
    watch = {c for c, x in cases.items() if "pressure" in x or x["stage"] == "本期受挫待跟踪"}
    review = watch.intersection(known)
    sample = review.union(ranked, summary["focus"]).intersection(cases)
    symbols = {c: curr[c]["SECUCODE"].split(".")[-1].lower()+c for c in sorted(sample)}
    trend = price_signals(symbols, close, {c: cases[c]["known_from"] for c in ranked},
                          {c: pool[c].get("close") for c in sample})

    # 行情与经营明细分开。仅当滚动利润可比时显示其倍数，不用历史高利润替代。
    for c in sample:
        p = pool[c]
        trend[c].update(close=p.get("close"), cap_yi=p.get("cap_yi"),
                        comparable_pe=None if p.get("check_comparative") else p.get("ttm_pe"))

    ranked, groups, new = recovery_queues(ranked, cases, trend, known | standard)
    consecutive = [c for c in ranked if cases[c]["two_quarters"]]
    recent = [c for c in ranked if cases[c]["two_quarters"] is False
              and positive_recovery(cases[c]["quarter_yuan"])]
    # 保留旧右侧口径供同批对照，不拿它填补未走强组的空位。
    aligned = [c for c in consecutive if trend[c]["status"] == "走强"]
    post = [c for c in aligned if trend[c].get("post", {}).get("status") == "走强"]
    for c in new:
        summary["shortlist"].append(dict(code=c, name=cases[c]["name"], route="困境反转"))
    return dict(status="已初筛", history_years=list(range(period.year-4, period.year-1)),
                preceding=str(before) if before else None, counts=counts, ranked=ranked,
                outside_routes=sum(not cases[c]["routes"] for c in ranked),
                monitoring=sorted(watch.difference(ranked)), pending=pending,
                recent=recent, two_quarters=consecutive, price_groups=groups,
                aligned=aligned, post_confirmed=post, selected=new,
                coverage=dict(improved=len(ranked), watching=len(watch)-len(ranked),
                              pending=Counter(x["reason"] for x in pending.values()),
                              previous_unknown=sum(cases[c]["two_quarters"] is None for c in ranked),
                              trend=Counter(trend[c]["status"] for c in ranked),
                              post=Counter(trend[c].get("post", {}).get("status", "行情待核") for c in ranked)),
                overlap=[c for c in ranked if c in standard], revisit=sorted(review-set(tracked)),
                tracked=sorted(review.intersection(tracked)), cases=cases, trend=trend)


def scan(year, period, as_of, close, roe, include=(), tracked=(), indices=(), reported=(), retired=(),
         all_profiles=False, turnaround=True, turnaround_only=False):
    if turnaround_only and (not turnaround or indices or all_profiles):
        raise ValueError("反转独立模式不兼容跳过反转、指定指数或全量常规财务明细")
    if not (period <= close <= as_of and math.isfinite(roe) and
            (period == date(year, 12, 31) or (period.year == year + 1 and
             (period.month, period.day) in ((3, 31), (6, 30), (9, 30))))):
        raise ValueError("请指定最新年报或其次年一季报、半年报或三季报，检查日期先后")
    if any(not re.fullmatch(r"[0-9]{6}", code) for code in include):
        raise ValueError("定向补查只接受六位公开代码")
    if not set(indices) <= INDEX_SIZE.keys():
        raise ValueError("暂只支持中证人工智能主题和中证红利")
    samples = {index: constituents(index, close) for index in sorted(set(indices))}
    requested = set(include).union(*samples.values())
    years = [statements(date(y, 12, 31), as_of) for y in range(year-4, year+1)]
    annual = period.year == year
    prev = years[-2] if annual else statements(period.replace(year=year), as_of)
    curr = years[-1] if annual else statements(period, as_of)
    tables = years if annual else years+[prev, curr]
    codes = sorted(set().union(*tables))
    symbols, finance = [], []
    for code, now in sorted(curr.items()):
        if not now:
            continue
        market = now["SECUCODE"].split(".")[-1].lower()
        if market in ("sz", "sh", "bj"):
            symbols.append(market+code)
        if re.search("银行|保险", now["PUBLISHNAME"] or ""):
            finance.append(code)
    extras = {} if turnaround_only else financials(period, finance)
    cash, uncertain = ({}, set()) if turnaround_only else dividends(close)
    prices = quotes(symbols, close)
    if not prices or len(prices) < len(symbols)*.8:
        raise ValueError("同日有效报价不足八成，停止排序并核对行情")
    pool, reasons, leads = {}, {}, []
    for code in codes:
        now = curr.get(code)
        if not now:
            reasons[code] = "缺本期披露或日期不符"
            continue
        if code not in prices:
            reasons[code] = "缺有效报价、风险警示或无成交"
            continue
        rows = [table.get(code) for table in years]
        extra = extras.get(code, {})
        if any(not extra.get(k) or date.fromisoformat(extra[k][:10]) > as_of
               for k in ("NOTICE_DATE", "UPDATE_DATE")):
            extra = {}
        x = metrics(rows, now, prev.get(code), prices[code], annual, cash.get(code),
                    code in uncertain, extra)
        pool[code] = x
        if turnaround_only:
            continue
        passed = not quality(rows[-3:], now, roe) and bool(x["screen_pe"])
        if passed:
            leads.append(x)
        classify(x, passed)
        if not x["routes"]:
            reasons[code] = ("证券或多元金融待专项核查" if re.search("证券|多元金融", x["industry"])
                             else "未命中七类入口")
    for code in set(include)-set(codes):
        reasons[code] = "不在本次样本"
    known = set(tracked).union(reported, retired)
    if turnaround_only:
        focus = {c: dict(status=reasons.get(c, "已覆盖"), tracked=c in tracked,
                         reported=c in reported, revisit=c in known and c not in tracked) for c in include}
        summary = dict(shortlist=[], focus=focus)
        recovery = turnaround_screen(period, as_of, close, roe, years, prev, curr, pool,
                                     summary, known, tracked)
        # 单独扫描不请求分红、金融专项或指数，不把未查的常规入口报告为零命中。
        recovery.pop("outside_routes")
        recovery.pop("overlap")
        for case in recovery["cases"].values():
            case.pop("routes")
        return dict(strategy="turnaround", year=year, period=str(period), as_of=str(as_of),
                    close=str(close), roe_min=roe, universe=len(codes), quotes=len(prices),
                    tracked_count=len(set(tracked)), excluded=Counter(reasons[c] for c in codes if c in reasons),
                    turnaround=recovery, **summary)
    summary = summarize(pool, tracked, include, reasons, reported, retired)
    checks = crosscheck(samples, pool, leads, reasons, summary, known)
    recovery = dict(status="已跳过")
    if turnaround:
        recovery = turnaround_screen(period, as_of, close, roe, years, prev, curr, pool,
                                     summary, known, tracked)
    if not all_profiles:
        requested.update(recovery.get("selected", []))
        pool = {c: x for c, x in pool.items() if x["routes"] or c in requested}
    return dict(indices=checks, turnaround=recovery, year=year, period=str(period), as_of=str(as_of), close=str(close),
                roe_min=roe, tracked_count=len(set(tracked)), classic_count=len(leads),
                rankable=len(set().union(*summary["by_route"].values())),
                report_counts=[len(t) for t in tables], universe=len(codes), quotes=len(prices),
                excluded=Counter(reasons[c] for c in codes if c in reasons),
                matched=sum(bool(x["routes"]) for x in pool.values()), profiles=pool,
                leads=sorted(leads, key=lambda x: (x["screen_pe"], x["code"])), **summary)


def tracked_companies(root):
    # 已有报告未分层时仍占位。报告移出后保留研究历史，停止占用维护名额。
    codes = {p.parent.name[:6] for p in (root/"reports").glob("??????-*/README.md")
             if not re.search(r"^\*\*研究池｜池外 · [0-9]{4}-[0-9]{2}-[0-9]{2}\*\*", p.read_text(), re.M)}
    section = (root/"README.md").read_text().split("\n## 观察池\n", 1)
    if len(section) == 2:
        codes.update(re.findall(r"^\| [^|]+ · ([0-9]{6}) *\|", section[1].split("\n## ", 1)[0], re.M))
    return codes


def previous_observations(root):
    # 复用已登记的退出理由。即使数值仍满足旧筛选，也须先查重看条件。
    path = root/"CHANGELOG.md"
    if not path.exists():
        return set()
    return set(re.findall(r"^- \*\*观察转池外｜[^\n]+ · ([0-9]{6})\*\*", path.read_text(), re.M))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True)
    for name in ("period", "as-of", "close"):
        parser.add_argument("--"+name, type=date.fromisoformat, required=True)
    parser.add_argument("--roe", type=float, default=12.)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--skip-turnaround", dest="turnaround", action="store_false",
                      help="仅跑原七类与指数补查，输出标记困境反转未查")
    mode.add_argument("--turnaround-only", action="store_true",
                      help="独立挖掘困境反转，不查七类或指数")
    parser.add_argument("--include", nargs="*", default=[], help="定向补查公开代码，不占观察名额")
    detail = parser.add_mutually_exclusive_group()
    detail.add_argument("--all-profiles", action="store_true", help="保留全部有效报价的财务明细，不改变常规排序")
    detail.add_argument("--brief", action="store_true", help="仅输出覆盖、补查、核查名单及点名公司")
    parser.add_argument("--indices", nargs="+", choices=INDEX_SIZE, help="中证指数样本交叉检查，需 xlrd")
    args = parser.parse_args()
    args.indices = args.indices or ()
    root = Path(__file__).resolve().parents[3]
    args.tracked = tracked_companies(root)
    args.retired = previous_observations(root)
    args.reported = {p.parent.name[:6] for p in (root/"reports").glob("??????-*/README.md")}
    brief = vars(args).pop("brief")
    if args.turnaround_only and (args.indices or args.all_profiles):
        parser.error("--turnaround-only 不与 --indices 或 --all-profiles 并用")
    result = scan(**vars(args))
    if brief:
        if "profiles" in result:
            result.pop("leads")
            result.pop("by_route")
            result["profiles"] = {c: result["profiles"][c] for c in args.include if c in result["profiles"]}
        recovery = result["turnaround"]
        if "cases" in recovery:
            keep = set(args.include).union(*(recovery.get(k, []) for k in
                       ("two_quarters", "selected", "overlap", "tracked", "revisit")))
            for key in ("ranked", "monitoring"):
                recovery.pop(key)
            for key in ("cases", "trend"):
                recovery[key] = {c:x for c,x in recovery[key].items() if c in keep}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
