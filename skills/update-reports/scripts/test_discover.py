import json
import unittest
from datetime import date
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
        with patch.object(d, "statements", statements), patch.object(
                d, "quotes", return_value={"000001":(10,800)}):
            for period, pe in [(date(2026,9,30),10), (date(2025,12,31),8)]:
                result = d.scan(2025, period, date(2026,12,12), date(2026,12,11), 12)
                self.assertEqual(result["leads"][0]["screen_pe"], pe)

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


if __name__ == "__main__":
    unittest.main()
