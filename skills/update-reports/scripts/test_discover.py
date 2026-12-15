import json
import subprocess
import unittest
from datetime import date, timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

import discover as d


def row(profit=100, **changes):
    data = dict(SECURITY_CODE="000001", SECURITY_NAME_ABBR="样本", SECUCODE="000001.SZ",
                PUBLISHNAME="家电", WEIGHTAVG_ROE=12, DEDUCT_BASIC_EPS=1, PARENT_NETPROFIT=profit,
                BPS=2, MGJYXJJE=2, SJLTZ=0)
    return dict(data, **changes)


class Discovery(unittest.TestCase):
    def test_quality(self):
        self.assertIsNone(d.quality([row()]*3, row(DEDUCT_BASIC_EPS=None), 12))
        for issue in (dict(DEDUCT_BASIC_EPS=None), dict(BPS=-1), dict(MGJYXJJE=0),
                      dict(WEIGHTAVG_ROE=11), dict(DEDUCT_BASIC_EPS=-1)):
            self.assertTrue(d.quality([row(**issue)]*3, row(), 12))
        self.assertTrue(d.quality([row()]*3, row(PUBLISHNAME="银行"), 12))

    def test_comparative(self):
        self.assertTrue(d.check_comparative(row(12.709, SJLTZ=-6.54), 13.495))
        self.assertFalse(d.check_comparative(row(12.709, SJLTZ=-6.54), 13.599))

    def test_rolling_and_annual(self):
        def statements(end, _):
            p = 100 if end.month == 12 else {2025:80, 2026:60}[end.year]
            return {"000001":row(p)}
        with patch.object(d,"dividends",return_value=({}, set())), patch.object(
                d, "statements", statements), patch.object(
                d, "quotes", return_value={"000001":(10,800)}):
            for period, pe in [(date(2026,9,30),10), (date(2025,12,31),8)]:
                result = d.scan(2025, period, date(2026,12,12), date(2026,12,11), 12, turnaround=False)
                self.assertEqual(result["turnaround"]["status"], "已跳过")
                self.assertEqual(result["leads"][0]["screen_pe"], pe)

    def test_all_profiles_preserves_shortlist_and_missing_data(self):
        def statements(end, _):
            return {"000001": row(), "000002": row(
                SECURITY_CODE="000002", SECUCODE="000002.SZ",
                DEDUCT_BASIC_EPS=None if end.year == 2024 else 1)}
        with patch.object(d, "dividends", return_value=({}, set())), patch.object(
                d, "statements", statements), patch.object(
                d, "quotes", return_value={"000001": (10, 800), "000002": (5, 300)}):
            args = (2025, date(2026, 9, 30), date(2026, 12, 12), date(2026, 12, 11), 12)
            normal = d.scan(*args, turnaround=False)
            full = d.scan(*args, all_profiles=True, turnaround=False)
        self.assertNotIn("000002", normal["profiles"])
        self.assertEqual(full["profiles"]["000002"]["deduct_eps"], [])
        self.assertEqual(full["profiles"]["000001"]["deduct_eps"], [1, 1, 1])
        self.assertEqual(len(full["profiles"]), full["quotes"])
        for field in ("matched", "rankable", "shortlist", "excluded", "by_route", "focus"):
            self.assertEqual(normal[field], full[field])

    def test_disclosures(self):
        data = row(REPORTDATE="2025-12-31", NOTICE_DATE="2026-03-12", UPDATE_DATE="2026-06-12")
        result = dict(count=1, pages=1, data=[data])
        with patch.object(d, "get", return_value=json.dumps(dict(result=result))):
            self.assertIsNone(d.statements(date(2025,12,31), date(2026,4,1))["000001"])
            result["count"] = 2
            with patch.object(d, "get", return_value=json.dumps(dict(result=result))):
                with self.assertRaises(ValueError):
                    d.statements(date(2025,12,31), date(2026,8,1))

    def test_close(self):
        f = [""]*46
        f[1:4] = ["样本","000001","10"]
        f[6], f[45] = "1","5"
        for time, valid in [("20261211150000",True), ("20261211145959",False),
                            ("20261210150000",False)]:
            f[30] = time
            response = ('v_sz000001="'+"~".join(f)+'"').encode("gb18030")
            with patch.object(d, "get", return_value=response):
                found = d.quotes(["sz000001"], date(2026,12,11))
                self.assertEqual(found, {"000001":(10,5e8)} if valid else {})

    def test_growth_does_not_require_past_profit(self):
        now = row(200, PUBLISHNAME="半导体", YSTZ=60, SJLTZ=100)
        prior = row(100)
        history = [row(-100)]*4 + [row()]
        x = d.metrics(history, now, prior, (10, 1200), False, None, False, {})
        d.classify(x, False)
        self.assertIn("成长创新", x["routes"])
        self.assertEqual(d.priority("成长创新", x), 6)
        self.assertIsNone(x["screen_pe"])
        x["check_comparative"] = True
        self.assertIsNone(d.priority("成长创新", x))

    def test_financials(self):
        for sector, raw in [("银行", dict(NONPERLOAN=.94, BLDKBBL=389.39, HXYJBCZL=14.39)),
                            ("保险", dict(NBV_LIFE=1000))]:
            r = row(PUBLISHNAME=sector+"Ⅱ", MGJYXJJE=-1, WEIGHTAVG_ROE=10)
            for extra in (raw, {}):
                x = d.metrics([r]*5, r, r, (2,100), True, [1,1], False, extra)
                d.classify(x, False)
                self.assertEqual(x["routes"], [sector])
                self.assertEqual(d.priority(sector,x), 10 if extra else None)
                self.assertTrue(x["missing_fields"])

    def test_financial_dates_and_focus(self):
        r = row(PUBLISHNAME="银行Ⅱ")
        a = dict(NOTICE_DATE="2026-10-31", UPDATE_DATE="2026-12-13",
                 NONPERLOAN=1, BLDKBBL=300, HXYJBCZL=12)
        with patch.object(d,"statements",return_value={"000001":r}), patch.object(
                d,"quotes",return_value={"000001":(10,800)}), patch.object(
                d,"financials",return_value={"000001":a}), patch.object(
                d,"dividends",return_value=({}, set())):
            z = d.scan(2025,date(2026,9,30),date(2026,12,12),date(2026,12,11),12,
                       include=["000001","000002"],turnaround=False)
            self.assertEqual(z["coverage"]["银行"]["found"],1)
            self.assertFalse(z["by_route"]["银行"])
            self.assertIn("待补查",z["focus"]["000001"]["status"])
            self.assertIn("不在",z["focus"]["000002"]["status"])

    def test_dividends(self):
        def event(day, cash, split=None):
            return dict(SECURITY_CODE="600900", EX_DIVIDEND_DATE=day, REPORT_DATE=day,
                        NOTICE_DATE=day, ASSIGN_PROGRESS="实施分配", BONUS_IT_RATIO=split,
                        PRETAX_BONUS_RMB=cash)
        rows = [event("2026-07-17",7.9),event("2026-01-15",2.1),event("2025-12-11",9.43)]
        with patch.object(d,"pages",return_value=rows):
            paid, flags = d.dividends(date(2026,12,11))
            self.assertFalse(flags)
            self.assertAlmostEqual(paid["600900"][0],1)
            self.assertAlmostEqual(paid["600900"][1],.943)
            rows.append(event("2026-11-30",1,2))
            self.assertIn("600900",d.dividends(date(2026,12,11))[1])
            rows.append(rows[0])
            with self.assertRaises(ValueError):
                d.dividends(date(2026,12,11))

    def test_cycle_and_income(self):
        r = row(PUBLISHNAME="煤炭开采", BASIC_EPS=1.5)
        history = [dict(r,PARENT_NETPROFIT=p) for p in (100,100,200,300,900)]
        x = d.metrics(history,r,r,(20,2000),True,[1.2,1],False,{})
        d.classify(x,True)
        self.assertEqual(set(x["routes"]),{"能源与周期资源","公用事业与红利"})
        self.assertEqual(d.priority("能源与周期资源",x),10)
        self.assertEqual(d.priority("公用事业与红利",x),20)
        x["dps"] = None
        self.assertIsNone(d.priority("公用事业与红利",x))
        self.assertEqual(d.priority("能源与周期资源",x),10)

    def test_pool_exit_keeps_report_without_using_a_slot(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for code, status in (("000001","核心"), ("000002","观察"), ("000003","池外"),
                                 ("000004","待评")):
                report = root / "reports" / (code+"-样本") / "README.md"
                report.parent.mkdir(parents=True)
                report.write_text(f"**研究池｜{status} · 2026-12-12**" if status != "待评" else "")
            (root/"README.md").write_text("# 首页\n## 观察池\n| 新样本 · 000005 | 资料 |\n")
            (root/"CHANGELOG.md").write_text("- **观察转池外｜企业 · 000006**　触发条件")
            self.assertEqual(d.previous_observations(root), {"000006"})
            self.assertEqual(d.tracked_companies(root), {"000001","000002","000004","000005"})

    def test_tracking_and_duplicates(self):
        samples = {}
        for i in range(10):
            r = row(SECURITY_CODE=str(i), PUBLISHNAME="半导体" if i<9 else "元件",
                    YSTZ=25, SJLTZ=25)
            x = d.metrics([r]*5,r,row(80),(10,800+i),True,None,False,{})
            d.classify(x,True)
            samples[str(i)] = x
        s = d.summarize(samples,["0"],["0"],{})
        selected = [x["code"] for x in s["shortlist"]]
        self.assertNotIn("0",selected)
        self.assertEqual(len(selected),len(set(selected)))
        self.assertEqual(selected[:2],["1","9"])
        self.assertTrue(s["focus"]["0"]["tracked"])
        z = d.summarize(samples, ["0"], ["1"], {}, reported={"0","1"})
        self.assertFalse(z["focus"]["1"]["tracked"])
        self.assertTrue(z["focus"]["1"]["reported"])
        self.assertNotIn("1", [x["code"] for x in z["shortlist"]])
        y = d.summarize(samples, [], ["1"], {}, retired={"1"})
        self.assertTrue(y["focus"]["1"]["revisit"])
        self.assertFalse(y["focus"]["1"]["reported"])
        self.assertNotIn("1", [x["code"] for x in y["shortlist"]])

    def test_index_and_misses(self):
        from types import SimpleNamespace
        def records():
            yield [SimpleNamespace(value=v) for v in ("日期","代码","简称","名称","成份券代码","名称")]
            for i in range(50):
                yield [SimpleNamespace(value=v) for v in ("20261211","930713","","",f"{i:06}","样本")]
        index = d.parse_index("930713",date(2026,12,11),records())
        self.assertIn("000001",index)
        with self.assertRaises(ValueError):
            d.parse_index("930713",date(2026,12,12),records())
        x = d.metrics([row()]*5,row(),row(),(10,800),True,None,False,{})
        summary = {"shortlist":[]}
        result = d.crosscheck({"930713":index},{"000001":x},[],{},summary,set())
        self.assertEqual(result["930713"]["selected"],["000001"])
        self.assertFalse(x["routes"])
        self.assertEqual(result["930713"]["matched"],0)


def cumulative(sales, core, cash, profit=100, sales_pct=0, profit_pct=0):
    return dict(sales=sales, core=core, cash=cash, profit=profit,
                sales_pct=sales_pct, profit_pct=profit_pct)


class Turnaround(unittest.TestCase):
    def test_quarter_not_ytd(self):
        # 两年累计都在增长，但本季扣非从30降到20。不能认定经营改善。
        current = [cumulative(200, 80, 70), cumulative(220, 90, 100, sales_pct=10)]
        preceding = [cumulative(100, 50, 60), cumulative(100, 70, 60)]
        r = d.recovery_signal(100, 80, current, preceding)
        self.assertEqual(r["quarter_yuan"], dict(sales=[100,120], core=[30,20], cash=[10,40]))
        self.assertEqual(r["stage"], "信号分化")
        # 季前业绩恶化，当季扣非仍亏损但在减亏，滚动市盈率不是前置条件。
        preceding[1]["core"] = -10
        current[0]["core"], current[1]["core"] = 20, -15
        r = d.recovery_signal(100, 110, current, preceding)
        self.assertEqual(r["quarter_yuan"]["core"], [-30,-5])
        self.assertEqual(r["stage"], "三项改善")
        current[1]["cash"] = 51
        self.assertEqual(d.recovery_signal(100,110,current,preceding)["stage"], "扣非与一项改善")
        current[1].update(sales=200, sales_pct=0)
        self.assertEqual(d.recovery_signal(100,110,current,preceding)["stage"], "信号分化")

    def test_distress_must_precede_recovery(self):
        pair = [cumulative(100,10,-10), cumulative(110,12,1,sales_pct=10)]
        self.assertEqual(d.recovery_signal(100,81,pair,[])["stage"], "未见受挫")
        self.assertEqual(d.recovery_signal(100,80,pair,[])["stage"], "三项改善")
        pair[1]["core"] = 8
        self.assertEqual(d.recovery_signal(100,81,pair,[])["stage"], "本期受挫待跟踪")
        pair[1]["cash"] = -2
        self.assertEqual(d.recovery_signal(100,50,pair,[])["stage"], "信号分化")
        pair[1].update(sales=98,sales_pct=-2)
        self.assertEqual(d.recovery_signal(100,50,pair,[])["stage"], "未见改善")

    def test_comparative_and_missing(self):
        pair = [cumulative(100,-10,-30,-10), cumulative(110,5,4,5,10,150)]
        self.assertTrue(d.comparable_pair(pair))
        for change in (dict(cash=None),dict(core=None),dict(sales_pct=None),dict(profit_pct=140)):
            wrong = [pair[0],dict(pair[1],**change)]
            for current, pre in ((wrong,[]), (pair,wrong), (pair,[None,pair[1]])):
                self.assertIn("待核",d.recovery_signal(100,50,current,pre)["stage"])

    def test_incomplete_cash_preserves_only_verified_profit_pressure(self):
        prior = [cumulative(100, 10, 4), cumulative(110, 7, None, sales_pct=10)]
        current = [cumulative(150, 12, 5), cumulative(180, 13, 9, sales_pct=20)]
        pending = d.recovery_signal(100, 95, current, prior)
        self.assertEqual(pending["stage"], "同期缺项或口径待核")
        self.assertTrue(pending["pressure"])
        self.assertEqual(pending["preceding_core_yuan"], [10, 7])
        self.assertNotIn("quarter_yuan", pending)
        first = d.recovery_signal(100, 95, prior, [])
        self.assertEqual(first["ytd_core_yuan"], [10, 7])
        self.assertFalse(first["pressure"])
        prior[1].update(sales_pct=1)
        self.assertFalse(d.recovery_signal(100, 95, current, prior)["pressure"])
        self.assertNotIn("ytd_core_yuan", d.recovery_signal(100, 95, prior, []))

    def test_disclosure_versions(self):
        end, cutoff = date(2026,9,30), date(2026,12,14)
        base = {"000001":row(TOTAL_OPERATE_INCOME=250, YSTZ=10)}
        income = dict(SECURITY_CODE="000001",REPORT_DATE=str(end), NOTICE_DATE="2026-10-28",
                      DEDUCT_PARENT_NETPROFIT=70,PARENT_NETPROFIT=100,TOTAL_OPERATE_INCOME=250)
        cash = dict(income, NETCASH_OPERATE=35)
        with patch.object(d,"pages",side_effect=[[income],[cash]]):
            self.assertEqual(d.recovery_data(end,cutoff,base)["000001"]["cash"],35)
        for change in (dict(NOTICE_DATE="2026-12-15"),dict(PARENT_NETPROFIT=90)):
            with patch.object(d,"pages",side_effect=[[dict(income,**change)],[cash]]):
                self.assertFalse(d.recovery_data(end,cutoff,base))
        with patch.object(d,"pages",side_effect=[[income],[dict(cash,NOTICE_DATE=None)]]):
            self.assertNotIn("cash",d.recovery_data(end,cutoff,base)["000001"])
        with patch.object(d,"pages",side_effect=[[income,income]]):
            with self.assertRaises(ValueError):
                d.recovery_data(end,cutoff,base)

    def test_trend_needs_matched_adjusted_prices(self):
        close = date(2026,12,14)
        def prices(symbol, last, adjusted=True, skip=0):
            bars = [[str(close-timedelta(days=i)), "0", str(100 if i else last), "0", "0", "1"]
                    for i in reversed(range(61)) if i != skip or not skip]
            return json.dumps({"data":{symbol:{"qfqday" if adjusted else "day": bars}}})
        for last, adjusted, skip, status in ((112,True,0,"走强"),(106,True,0,"未满足"),
                                            (120,False,0,"个股行情待核"),(120,True,7,"个股行情待核")):
            with patch.object(d,"get",side_effect=[prices("sh510300",108),
                                                  prices("sz000001",last,adjusted,skip)]):
                result = d.price_signals({"000001":"sz000001"},close)["000001"]
                self.assertEqual(result["status"],status)
        with patch.object(d,"get",return_value="{}"):
            self.assertEqual(d.price_signals({"000001":"sz000001"},close)["000001"]["status"],"基准行情待核")

    def test_beijing_dividend_and_asof(self):
        # 除息前 28.03 元，每股分红 0.10 元。同一日开始用新因子。
        close = date(2026,11,6)
        days = [str(close - timedelta(days=i)) for i in range(61,-2,-1)]
        bars = [dict(day=day,close=28.03 if day < str(close) else 26.50,volume=10) for day in days]
        factors = [dict(d=days[-1],f=1),dict(d=str(close),f=1.2),
                   dict(d=days[0],f=1.2*28.03/27.93)]
        data = b'var bj920779qfq=' + json.dumps(dict(total=3,data=factors)).encode() + b'\n/* ... */'
        for primary in ({"day":[]},{"qfqday":[]},None):
            first = (json.dumps({"data":{"bj920779":primary}}) if primary is not None
                     else subprocess.CalledProcessError(22,"curl"))
            with patch.object(d,"get",side_effect=[first,json.dumps(bars),data]):
                dates, prices = d.adjusted_closes("bj920779", close)
                self.assertEqual(len(dates),61)
                self.assertEqual(dates[-1],close)
                self.assertAlmostEqual(prices[-2],27.93)
                self.assertAlmostEqual(prices[-1],26.50)

    def test_beijing_gaps_remain_unknown(self):
        close = date(2026,12,15)
        days = [str(close-timedelta(days=i)) for i in range(60,-1,-1)]
        etf = json.dumps({"data":{"sh510300":{"qfqday":[[s,0,10,0,0,1] for s in days]}}})
        bars = [dict(day=day,close=10,volume=1) for day in days]
        def lookup(raw=bars, factors=None, spot=10, total=None, name="bj920950"):
            if factors is None:
                factors = [dict(d=days[0],f=1)]
            doc = dict(total=len(factors) if total is None else total,data=factors)
            js = ("var "+name+"qfq="+json.dumps(doc)).encode()
            with patch.object(d,"get",side_effect=[etf,"{}",json.dumps(raw),js]):
                return d.price_signals({"x":"bj920950"},close,{"x":days[8]},{"x":spot})["x"]
        self.assertEqual(lookup()["post"]["status"],"未满足")
        failures = [lookup(raw=bars[1:]),lookup(spot=10.01),lookup(total=2),
                    lookup(raw=[dict(bars[0],volume=0)]+bars[1:]),lookup(name="bj920779"),
                    lookup(raw=[dict(bars[0],day="2025-12-15")]+bars[1:])]
        for factors in ([],[dict(d=days[1],f=1)],[dict(d=days[0],f=0)],
                        [dict(d=days[0],f=1),dict(d=days[0],f=1.2)],
                        [dict(d=days[2],f=1),dict(d=days[0],f="NaN")]):
            failures.append(lookup(factors=factors))
        for result in failures:
            self.assertEqual(result,{"status":"个股行情待核"})

    def test_bad_existing_series_is_not_replaced(self):
        primary = json.dumps({"data":{"bj920950":{"qfqday":[["2026-12-14",0,10,0,0,1]]}}})
        with patch.object(d,"get",return_value=primary) as get:
            with self.assertRaises(ValueError):
                d.adjusted_closes("bj920950",date(2026,12,15))
            get.assert_called_once()

    def test_strong_long_window_does_not_override_recent_fall_or_stale_quote(self):
        days = list(range(61))
        prices = [100]*40 + [130]*20 + [115]
        for calendar, status in [(days,"未满足"), (list(range(1,62)),"个股行情待核")]:
            with patch.object(d,"adjusted_closes",side_effect=[(days,[100]*61),(calendar,prices)]):
                result = d.price_signals({"000001":"sz000001"},date(2026,12,14))
                self.assertEqual(result["000001"]["status"],status)

    def test_sampling_keeps_room_for_missed_and_partial_recoveries(self):
        labels = [(3,True),(3,True),(3,False),(2,False),(2,False),(2,True)]
        self.assertEqual(d.interleave(list(range(6)),labels.__getitem__),[0,2,3,5,1,4])

    def test_all_quarters_exits_and_loss_making_company(self):
        codes = [f"{i:06}" for i in range(1,8)]
        cutoff = date(2026,12,14)
        def quotes(symbols, close):
            return {s[2:]:(10,800+i) for i,s in enumerate(symbols)}
        def signals(symbols, close, events, spot):
            return {c:dict(status="未满足") for c in symbols}
        for month, day, prev_end in [(3,31,None),(6,30,"2026-03-31"),
                                      (9,30,"2026-06-30"),(12,31,"2025-09-30")]:
            end = date(2025 if month==12 else 2026,month,day)
            def reports(t, _):
                p = -30 if t == end else 50 if t.year==end.year-1 else 100
                return {c:row(p, SECURITY_CODE=c, SECUCODE=c+".SZ") for c in codes}
            def data(t, _, base):
                return {c:(cumulative(110,-2,3,sales_pct=10) if t == end else
                           cumulative(100,-10,-5) if t.month == end.month else cumulative(50,0,0))
                        for c in codes}
            with patch.object(d,"statements",reports),patch.object(d,"quotes",quotes), \
                    patch.object(d,"dividends",return_value=({},set())), \
                    patch.object(d,"recovery_data",data),patch.object(d,"price_signals",signals):
                r = d.scan(2025,end,cutoff,cutoff,12,tracked=codes[:1],reported=codes[:2],
                           retired=codes[2:3],include=codes[:3])
            recovery = r["turnaround"]
            self.assertEqual(recovery["history_years"],list(range(end.year-4,end.year-1)))
            self.assertEqual(recovery["preceding"],prev_end)
            self.assertEqual(recovery["ranked"], codes)  # 减亏仍可跟踪，不能冒充持续盈利。
            self.assertEqual(set(recovery["trend"]), set(codes))
            self.assertFalse(recovery["selected"])
            self.assertFalse(recovery["two_quarters"])
            self.assertEqual(recovery["tracked"], codes[:1])
            self.assertEqual(recovery["revisit"],codes[1:3])
            self.assertEqual(recovery["trend"][codes[3]]["status"],"未满足")
            self.assertNotIn("trend",recovery["cases"][codes[3]])
            self.assertEqual(recovery["outside_routes"],len(codes))
            self.assertFalse(r["matched"])
            self.assertEqual(r["focus"][codes[0]]["turnaround"],"三项改善")
            self.assertFalse(r["shortlist"])
            self.assertIn(codes[3],recovery["cases"])

    def test_separate_financials_and_no_duplicate(self):
        codes = ("600001","600002","600003")
        table = {c:row(70,SECURITY_CODE=c,SECUCODE=c+".SH",PUBLISHNAME=s)
                 for c,s in zip(codes,("银行","食品","保险"))}
        profiles = {c:dict(cap_yi=10,routes=[]) for c in codes}
        summary = dict(shortlist=[dict(code=codes[1],route="指数补查")],focus={c:{} for c in codes})
        prior = {c:cumulative(100,10,2) for c in codes}
        current = {c:cumulative(110,11,3,sales_pct=10) for c in codes}
        # Q1 本季，上一季各用对应全年减前三季。
        ytd = {c:cumulative(60,7,1) for c in codes}
        with patch.object(d,"statements",return_value={}), \
                patch.object(d,"recovery_data",side_effect=[prior,current,prior,current,ytd,ytd]), \
                patch.object(d,"price_signals",return_value={c:dict(status="走强") for c in codes}):
            z = d.turnaround_screen(date(2026,3,31),None,None,12,[{c:row() for c in codes}]*4+[table],
                                    table,table,profiles,summary,set(),set())
        self.assertEqual(z["counts"]["行业另核"],2)
        self.assertEqual(z["aligned"],["600002"])
        self.assertEqual(z["cases"]["600002"]["previous_quarter_yuan"],
                         {"sales":[40,50], "core":[3,4], "cash":[1,2]})
        self.assertEqual(z["overlap"],["600002"])
        self.assertFalse(z["selected"])
        self.assertEqual(len(summary["shortlist"]),1)

    def test_post_event_prices_no_pre_announcement_move(self):
        end = date(2026, 12, 14)
        days = [end - timedelta(days=i) for i in reversed(range(61))]
        p = [100]*42 + [130]*18 + [110]
        ref = [100]*61
        def check(known, spot=110):
            with patch.object(d,"adjusted_closes",side_effect=[(days,ref),(days,p)]):
                return d.price_signals({"a":"sza"},end,{"a":str(known)},{"a":spot})["a"]
        result = check(days[41])
        self.assertEqual(result["status"], "走强")
        self.assertEqual(result["post"]["start"],str(days[42]))
        self.assertEqual(result["post"]["status"], "未满足")
        self.assertAlmostEqual(result["post"]["stock_pct"],100*(110/130-1))
        self.assertIn("待核",check(days[0]-timedelta(days=1))["post"]["status"])
        self.assertIn("不足",check(end)["post"]["status"])
        self.assertIn("待核",check(days[41],109)["status"])
        self.assertIn("待核",check(days[41],109.99)["status"])
        self.assertEqual(check(days[41],110+1e-12)["status"],"走强")
        self.assertEqual(check(days[30])["post"]["status"],"走强")

    def test_disclosure_can_precede_rolling_window(self):
        end = date(2026,12,14)
        days = [end-timedelta(days=i) for i in reversed(range(100))]
        etf = [90]*39+[100]*61
        prices = [60]*39+[100]*60+[96]
        events = {"a":str(days[0]),"b":str(days[-5])}
        with patch.object(d,"adjusted_closes",side_effect=[
                (days,etf),(days,prices),(days[-61:],prices[-61:])]) as fetch:
            a,b = d.price_signals({"a":"sza","b":"szb"},end,events).values()
        self.assertEqual(fetch.call_args_list[0].args[-1],100)
        self.assertEqual(fetch.call_args_list[1].args[-1],100)
        self.assertEqual(len(fetch.call_args_list[2].args),2)
        self.assertEqual(a["start"], str(days[-61]))
        self.assertAlmostEqual(a["stock_60_pct"],-4.)
        self.assertEqual(a["etf_60_pct"],0.)
        self.assertEqual(a["status"],"未满足")
        self.assertEqual(a["post"]["status"],"走强")
        self.assertEqual(a["post"]["sessions"],98)
        self.assertAlmostEqual(a["post"]["stock_pct"],60.)
        self.assertEqual(b["post"]["status"],"未满足")

        # 披露至滚动起点之间有停牌，或长序列不可得，均不能冒充未走强。
        for series in ([(days[:3]+days[4:],prices[:3]+prices[4:])],
                       [ValueError("无长序列"),(days[-61:],prices[-61:])]):
            with patch.object(d,"adjusted_closes",side_effect=[(days,etf)]+series):
                result=d.price_signals({"a":"sza"},end,events)["a"]
            self.assertEqual(result["status"],"未满足")
            self.assertIn("待核", result["post"]["status"])

    def test_missing_first_benchmark_day_cannot_shift_entry(self):
        end = date(2026,12,14)
        days = [end-timedelta(days=i) for i in reversed(range(90))]
        prices = [10,8,12]+[10]*87
        short = days[:1]+days[2:]
        with patch.object(d,"adjusted_closes",side_effect=[(short,[10]*89),(days,prices)]):
            a=d.price_signals({"a":"sza"},end,{"a":str(days[0])})["a"]
        self.assertEqual(a["status"],"未满足")
        self.assertIn("待核", a["post"]["status"])
        normal = d.after_disclosure(days,[10]*90,days,prices,str(days[0]))
        self.assertAlmostEqual(normal["stock_pct"],25.)
        self.assertEqual(normal["status"],"走强")

    def test_all_names_before_limit_and_missing_comparatives(self):
        codes = ["60000"+str(i) for i in range(1,10)]
        now = {c: row(70,SECURITY_CODE=c,SECUCODE=c+".SH") for c in codes}
        pool = {c:dict(routes=[],ttm_pe=10+i) for i,c in enumerate(codes)}
        prev = {c:cumulative(200,50,30) for c in codes}
        curr = {c:cumulative(240,70,50,sales_pct=20) for c in codes}
        q1 = {c:cumulative(100,20,10) for c in codes}
        q1now = {c:cumulative(115,25,15,sales_pct=15) for c in codes}
        base = {c:cumulative(40,5,4) for c in codes}
        new_base = {c:dict(base[c]) for c in codes}
        new_base[codes[0]]["core"] = 27
        new_base[codes[1]]["cash"] = None
        sig = {c:dict(status="走强",post={"status":"未满足"}) for c in codes}
        sig[codes[-1]]["post"]["status"] = "走强"
        sig[codes[2]] = dict(status="个股行情待核")
        case = dict(shortlist=[],focus={})
        with patch.object(d,"statements",return_value={}), \
                patch.object(d,"recovery_data",side_effect=[prev,curr,q1,q1now,base,new_base]), \
                patch.object(d,"price_signals",return_value=sig) as p:
            z=d.turnaround_screen(date(2026,9,30),None,None,12,[{c:row()for c in codes}]*4+[now],
                                  now,now,pool,case,{codes[3]},set())
        self.assertEqual(set(p.call_args.args[0]),set(codes))
        self.assertEqual(z["post_confirmed"],[codes[-1]])
        self.assertIn(codes[3],z["aligned"])
        self.assertIn(codes[2],z["two_quarters"])
        self.assertNotIn(codes[2],z["aligned"])
        self.assertFalse(z["selected"])  # 已走强和缺行情都不能占用新一轮名额。
        self.assertIn(codes[2],z["price_groups"]["unknown"]["two_quarters"])
        self.assertIn(codes[-1],z["price_groups"]["both"]["two_quarters"])
        self.assertFalse(z["cases"][codes[0]]["two_quarters"])
        self.assertEqual(z["cases"][codes[0]]["newly_improved"],["core"])
        self.assertEqual(z["cases"][codes[0]]["ytd_yuan"]["cash"],[30,50])
        self.assertEqual(z["cases"][codes[-1]]["newly_improved"],[])
        self.assertIsNone(z["cases"][codes[1]]["newly_improved"])
        self.assertIsNone(z["cases"][codes[1]]["two_quarters"])
        self.assertEqual(z["coverage"]["previous_unknown"],1)

    def test_early_and_sustained_before_strength(self):
        # 早期与持续交替取样，已跟踪项不挤占名额。即使跌幅更大也不能越过更好的经营信号。
        codes = [str(i) for i in range(12)]
        cases = {c: dict(stage="三项改善", two_quarters=bool(i%2), industry=str(i//2),
                         newly_improved=[] if i%2 else ["sales"],
                         core_margin_change_pp=.5, quarter_yuan=dict(sales=[10,15], core=[1,2], cash=[1,2]))
                 for i,c in enumerate(codes)}
        signals = {c: dict(comparable_pe=10+i, status="未满足", post=dict(status="未满足"))
                   for i,c in enumerate(codes)}
        cases["0"]["core_margin_change_pp"] = -1.
        signals["0"]["stock_60_pct"] = -90.
        signals["11"]["comparable_pe"] = None
        ranked, groups, new = d.recovery_queues(codes[::-1],cases,signals,{"1","2"})
        self.assertEqual(len(ranked),len(set(ranked)))
        self.assertEqual(set(ranked),set(codes))
        self.assertEqual(set(groups["quiet"]["recent"]),set(codes[::2]))
        self.assertEqual(set(groups["quiet"]["two_quarters"]),set(codes[1::2]))
        self.assertEqual(new,["4","3","6","5","8","7"])
        self.assertIn("11",groups["quiet"]["two_quarters"])
        cases["4"]["newly_improved"] = ["cash"]
        later = d.recovery_queues(codes,cases,signals,{"1","2"})[1]["quiet"]["recent"]
        self.assertEqual(later[-1],"4")
        cases["4"]["newly_improved"] = ["cash","core"]
        for row in cases.values():
            row["industry"] = "同一行业"
        self.assertEqual(d.recovery_queues(codes,cases,signals,{"1","2"})[2],["4","3"])

    def test_no_trend_shortcut_or_filling_slots(self):
        codes = list("abcdefghij")
        cases = {c: dict(stage="三项改善", two_quarters=False, industry=c, core_margin_change_pp=0,
                         newly_improved=["core"],
                         quarter_yuan=dict(sales=[1,2], core=[1,2], cash=[1,2])) for c in codes}
        signals = {c: dict(comparable_pe=9, status="未满足", post=dict(status="未满足")) for c in codes}
        signals["b"]["post"]["status"] = "走强"
        signals["c"]["status"] = "走强"
        signals["d"].update(status="走强", post=dict(status="走强"))
        signals["e"]["status"] = "个股行情待核"
        signals["f"]["post"]["status"] = "披露后不足两个收盘"
        del signals["g"]["post"]
        cases["h"]["two_quarters"] = None
        cases["i"]["quarter_yuan"]["core"] = [-3,-1]
        cases["j"]["quarter_yuan"]["cash"] = [3,2]
        ranked, groups, new = d.recovery_queues(codes,cases,signals,set())
        self.assertEqual([g["recent"] for g in groups.values()],
                         [["a"],["b"],["c"],["d"],list("efg")])
        self.assertEqual(set(ranked),set(codes))
        self.assertEqual(new,["a"])
        self.assertFalse(d.recovery_queues(codes,cases,signals,{"a"})[2])

    def test_industry_rotation_does_not_hide_operating_change(self):
        codes = list("abcd")
        cases = {c:dict(stage="三项改善", industry="甲" if c in "ab" else c,
                        two_quarters=False, core_margin_change_pp=0,
                        newly_improved=["sales"] if c in "ab" else ["cash"],
                        quarter_yuan=dict(sales=[1,2], core=[1,2], cash=[1,2])) for c in codes}
        signals = {c:dict(comparable_pe=10, status="未满足",post=dict(status="未满足")) for c in codes}
        _, _, selected = d.recovery_queues(codes,cases,signals,set())
        self.assertEqual(selected, codes)

    def test_pressure_retained_without_price_or_comparable_period(self):
        codes=["000001","000002","000003"]
        raw={c:row(70,SECURITY_CODE=c) for c in codes}
        pool={c:dict(routes=[]) for c in codes[1:]}
        old={c:cumulative(100,10,1) for c in codes}
        new={c:cumulative(110,15,2,sales_pct=10) for c in (codes[0],codes[2])}
        first={c:cumulative(50,4,.5) for c in codes}
        summary=dict(shortlist=[],focus={})
        with patch.object(d,"statements",return_value={}), \
                patch.object(d,"recovery_data",side_effect=[old,new,first,first]), \
                patch.object(d,"price_signals",return_value={codes[2]:{"status":"走强"}}):
            t=d.turnaround_screen(date(2026,6,30),None,None,12,
                                  [{c:row() for c in codes}]*4+[raw],raw,raw,pool,summary,set(),set())
        self.assertEqual(sum(t["counts"].values()),2)
        self.assertEqual(set(t["pending"]),set(codes[:2]))
        self.assertIn("无成交",t["pending"][codes[0]]["reason"])
        self.assertIn("待核",t["pending"][codes[1]]["reason"])
        self.assertNotIn(codes[0],t["ranked"])
        self.assertNotIn(codes[1],t["selected"])
        self.assertEqual(t["recent"],[codes[2]])

    def test_supplement_outage_keeps_late_announcement(self):
        c="000001"
        raw={c:row(60)}
        pool={c:dict(routes=[])}
        old={c:cumulative(200,35,20)}
        new={c:dict(cumulative(220,50,40,sales_pct=10),known_from="2026-10-29")}
        base={c:dict(cumulative(100,10,5),known_from="2026-11-13")}
        summary=dict(shortlist=[],focus={})
        with patch.object(d,"statements",return_value={}), \
                patch.object(d,"recovery_data",side_effect=[old,new,base,base,subprocess.CalledProcessError(1,"curl")]), \
                patch.object(d,"price_signals",return_value={c:{"status":"走强"}}) as signals:
            t=d.turnaround_screen(date(2026,9,30),None,None,12,
                                  [{c:row()}]*4+[raw],raw,raw,pool,summary,set(),set())
        self.assertEqual(t["ranked"],[c])
        self.assertEqual(t["coverage"]["previous_unknown"],1)
        self.assertFalse(t["aligned"])
        self.assertFalse(t["recent"])
        self.assertEqual(signals.call_args.args[2][c],"2026-11-13")

    def test_standalone_without_other_routes(self):
        end = date(2026,6,30)
        def reports(t, _):
            return {"000001":row(70 if t.year==2025 else 100)}
        def data(t, _, base):
            scale = 2 if t.month==6 else 1
            return {"000001": (cumulative(110*scale,20*scale,3*scale,sales_pct=10)
                              if t.year==2026 else cumulative(100*scale,10*scale,scale))}
        with patch.object(d,"statements",reports),patch.object(d,"recovery_data",data), \
                patch.object(d,"financials",side_effect=AssertionError), \
                patch.object(d,"dividends",side_effect=AssertionError), \
                patch.object(d,"quotes",return_value={"000001":(10,800)}), \
                patch.object(d,"price_signals",return_value={"000001":dict(status="走强")}):
            out=d.scan(2025,end,end,end,12,turnaround_only=True)
        self.assertEqual(out["strategy"],"turnaround")
        self.assertNotIn("coverage",out)
        self.assertNotIn("outside_routes",out["turnaround"])
        self.assertEqual(out["turnaround"]["aligned"],["000001"])
        self.assertEqual(out["turnaround"]["trend"]["000001"]["close"],10)
        self.assertNotIn("close",out["turnaround"]["cases"]["000001"])
        with self.assertRaises(ValueError):
            d.scan(2025,end,end,end,12,turnaround_only=True,indices=["000922"])

if __name__ == "__main__":
    unittest.main()
