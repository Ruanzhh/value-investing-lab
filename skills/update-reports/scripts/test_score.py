"""事前预测的格式兼容、历史保护与同样本比较。"""
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import unittest

from score import HEADER, PAIRED_HEADER, check_history, rows, score


def table(*lines, header=PAIRED_HEADER):
    return "\n".join([header, "|" + " --- |" * (header.count("|") - 1), *lines])


class ForecastTests(unittest.TestCase):
    today = date(2025, 3, 31)
    prior = "| 2023-12-10 | 2023-12-31 | 收入 | 月内 | 数值 | 90 | 98 | 95 | 2024-03-20 | 100 |"
    paired = "| 2024-12-10 | 2024-12-31 | 收入 | 月内 | 数值 | 101 | - | 95 | 104 | 97 | 2025-03-20 | 100 |"

    def output(self, text, day=None):
        buf = StringIO()
        with redirect_stdout(buf):
            score(rows(text), day or self.today)
        return buf.getvalue()

    def test_upgrade_preserves_history(self):
        old = table(self.prior, header=HEADER)
        upgraded = table(self.prior.replace("95 |", "95 | - | - |"))
        check_history(rows(old), rows(upgraded), self.today)
        self.assertEqual(self.output(old), self.output(upgraded))
        with self.assertRaises(ValueError):
            check_history(rows(old), rows(upgraded.replace("- | -", "91 | 96")), self.today)

    def test_frozen_inputs_and_result(self):
        actual = rows(table(self.paired))
        frozen = rows(table(self.paired.replace("2025-03-20 | 100", "- | -")))
        check_history(frozen, actual, self.today)
        for field in ("104", "97", "101"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_history(frozen, rows(table(self.paired.replace(field, "99"))), self.today)
        with self.assertRaises(ValueError):
            check_history(actual, frozen, self.today)
        with self.assertRaises(ValueError):
            check_history({}, actual, date(2024, 12, 11))

    def test_same_sample(self):
        text = table(self.prior.replace("95 |", "95 | - | - |"), self.paired)
        result = self.output(text)
        self.assertIn("本方 n 2 平均偏差 -4.5 平均绝对误差 5.5", result)
        self.assertIn("配对样本 1 / 2 平均绝对误差 主估初值 4.0 复核初值 3.0 本方 1.0", result)
        self.assertNotIn("配对样本", self.output(text, date(2025, 3, 19)))

    def test_event(self):
        text = table("| 2024-12-10 | 2024-12-31 | 回款 | 月内 | 事件 | 0.8 | - | - | 0.5 | 0.9 | 2025-03-20 | 1 |")
        result = self.output(text)
        self.assertIn("Brier 主估初值 0.25 复核初值 0.01 本方 0.04", result)
        self.assertIn("本方减主估初值 -0.21 本方减复核初值 0.03", result)
        with self.assertRaises(ValueError):
            rows(text.replace("0.9", "1.1"))

    def test_incomplete_and_duplicate_tables(self):
        for text in (table(self.paired.replace("104", "-")), table(self.prior),
                     table(self.paired) + "\n\n" + table(self.prior, header=HEADER)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                rows(text)


if __name__ == "__main__":
    unittest.main()
