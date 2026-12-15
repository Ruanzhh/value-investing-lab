import json
import unittest
from datetime import date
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
                result = d.scan(2025, period, date(2026,12,12), date(2026,12,11), 12)
                self.assertNotIn("turnaround", result)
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
            normal = d.scan(*args)
            full = d.scan(*args, all_profiles=True)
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
                       include=["000001","000002"])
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
            archived = root / "reports/000007-历史"
            (archived / "valuation").mkdir(parents=True)
            (archived / "README.md").write_text("历史研究")
            (archived / "valuation/historical.json").write_text("{}")
            self.assertEqual({p.parent.name[:6] for p in d.current_reports(root)},
                             {"000001", "000002", "000003", "000004"})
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


if __name__ == "__main__":
    unittest.main()
