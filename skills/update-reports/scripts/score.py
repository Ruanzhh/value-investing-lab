"""按信息截止日核对证据附录中的事前预测。只读，Python 3.9+ 标准库。"""
import argparse
from collections import defaultdict
from datetime import date
from math import isfinite
from pathlib import Path
from statistics import mean
import subprocess

ROOT = Path(__file__).resolve().parents[3]
HEADER = "| 冻结日 | 目标期末 | 指标与单位 | 提前期组 | 类型 | 本方 | 外部 | 简单 | 首披日 | 实绩 |"
PAIRED_HEADER = HEADER.replace("| 首披日 |", "| 主估初值 | 复核初值 | 首披日 |")


def rows(content):
    """同一提前期组的首次预测只计一次，后续修订在表外说明。"""
    lines = content.splitlines()
    headers = [line for line in lines if "冻结日" in line and "目标期末" in line and "|" in line]
    if not headers:
        return {}
    if len(headers) != 1 or headers[0] not in (HEADER, PAIRED_HEADER):
        raise ValueError("重复预测表或表头不一致，请按更新技能核对")
    header = headers[0]
    start = lines.index(header) + 1
    width = header.count("|") - 1
    if start >= len(lines) or lines[start] != "|" + " --- |" * width:
        raise ValueError("预测表缺少标准分隔行")
    records = {}
    for line in lines[start + 1:]:
        if not line.strip():
            break
        if not (line.startswith("|") and line.endswith("|")):
            raise ValueError(f"无效表格行 {line}")
        fields = [part.strip() for part in line[1:-1].split("|")]
        if len(fields) != width:
            raise ValueError(f"预测表列数与表头不一致 {line}")
        if header == HEADER:
            fields[8:8] = ["-", "-"]
        frozen, end, metric, horizon, kind, own, ext, naive, first, review, release, actual = fields
        if (first == "-") != (review == "-"):
            raise ValueError(f"双方初值须成对登记或同时留缺 {line}")
        for stamp in (frozen, end, release):
            if stamp != "-" and date.fromisoformat(stamp).isoformat() != stamp:
                raise ValueError(f"日期应为 YYYY-MM-DD {line}")
        key = end, metric, horizon
        if key in records or not metric or not horizon or kind not in ("数值", "事件"):
            raise ValueError(f"重复目标或字段无效 {line}")
        if date.fromisoformat(frozen) >= date.fromisoformat(end):
            raise ValueError(f"冻结日须早于目标期末 {line}")
        if (release == "-") != (actual == "-"):
            raise ValueError(f"实绩和首披日须同时提供 {line}")
        if release != "-" and date.fromisoformat(release) <= date.fromisoformat(end):
            raise ValueError(f"需核对结果可知时间 {line}")
        values = [None if s == "-" else float(s) for s in (own, ext, naive, first, review, actual)]
        if values[0] is None or any(not isfinite(x) for x in values if x is not None):
            raise ValueError(f"本方缺失或无效数字 {line}")
        if kind == "事件" and (any(not 0 <= x <= 1 for x in values if x is not None)
                             or values[-1] not in (None, 0, 1)):
            raise ValueError(f"概率或事件结果无效 {line}")
        records[key] = (date.fromisoformat(frozen), kind, *values[:-1],
                        None if release == "-" else date.fromisoformat(release), values[-1])
    if not records:
        raise ValueError("预测表为空")
    return records


def check_history(old, new, as_of):
    for key in new.keys() - old.keys():
        if not new[key][0] <= as_of < date.fromisoformat(key[0]):
            raise ValueError(f"新增预测须在冻结日至目标期末前登记 {key}")
        if new[key][-2] is not None:
            raise ValueError(f"对照版本尚未冻结该预测，请检查是否事后补录 {key}")
    for key, before in old.items():
        after = new.get(key)
        if not after or before[:-2] != after[:-2] or (before[-2] and before != after):
            raise ValueError(f"已冻结的预测或首次实绩被覆盖 {key}")


def score(data, as_of):
    groups = defaultdict(list)
    for (end, metric, horizon), record in sorted(data.items()):
        frozen, kind, own, ext, naive, first, review, release, y = record
        if frozen > as_of:
            continue
        if not release or release > as_of:
            print(end, metric, horizon, "未到期" if date.fromisoformat(end) > as_of else "待核实")
            continue
        groups[metric, horizon, kind].append((own, ext, naive, first, review, y))
    for (metric, horizon, kind), sample in groups.items():
        print(metric, horizon, kind, "已核验", len(sample))
        if kind == "事件":
            for probability in sorted({row[0] for row in sample}):
                outcomes = [row[-1] for row in sample if row[0] == probability]
                print("本方概率", probability, "n", len(outcomes), "发生率", round(mean(outcomes), 6))
        power = 2 if kind == "事件" else 1
        loss_name = "Brier" if power == 2 else "平均绝对误差"
        for i, label in enumerate(("本方", "外部", "简单")):
            paired = [row for row in sample if row[i] is not None]
            if not paired:
                print(label, "无可比样本")
                continue
            errors = [row[i] - row[-1] for row in paired]
            loss = mean(abs(e)**power for e in errors)
            ours = mean(abs(row[0]-row[-1])**power for row in paired)
            comparison = ["本方减该项（同样本）", round(ours-loss, 6)] if i else []
            print(label, "n", len(paired), "平均偏差", round(mean(errors), 6),
                  loss_name, round(loss, 6), *comparison)
        # 两份初值与正式预测共享同一结果，只比较三者都有记录的行。
        matched = [row for row in sample if row[3] is not None and row[4] is not None]
        if matched:
            main, review, final = (
                mean(abs(row[i] - row[-1])**power for row in matched) for i in (3, 4, 0))
            print("双方初估配对样本", len(matched), "/", len(sample), loss_name,
                  "主估初值", round(main, 6), "复核初值", round(review, 6),
                  "本方", round(final, 6), "本方减主估初值", round(final-main, 6),
                  "本方减复核初值", round(final-review, 6))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--base", help="与指定 Git 提交中的冻结记录核对")
    args = parser.parse_args()
    if not args.base:
        print("仅按所填日期评分，未核验 Git 冻结历史")
    paths = {p.relative_to(ROOT) for p in ROOT.glob("reports/*/evidence/README.md")}
    previous = set()
    if args.base:
        def git(*argv):
            return subprocess.check_output(["git", *argv], cwd=ROOT).decode()
        base = git("rev-parse", "--verify", "--end-of-options", args.base + "^{commit}").strip()
        previous = {Path(p) for p in git("ls-tree", "-rz", "--name-only", base, "reports").split("\0")
                    if p.endswith("/evidence/README.md")}
    covered = archived = 0
    for path in sorted(paths | previous):
        try:
            data = rows((ROOT/path).read_text(encoding="utf-8")) if path in paths else {}
            if args.base:
                old = rows(git("show", f"{base}:{path}")) if path in previous else {}
                check_history(old, data, args.as_of)
            # 先核对冻结行，防止用停用研究的方式抹掉预测。不要把旧验证日列为待办。
            if path in paths and (ROOT / path.parents[1] / "valuation/historical.json").exists():
                archived += 1
                continue
            if any(record[0] <= args.as_of for record in data.values()):
                print(path.parts[1])
                score(data, args.as_of)
                covered += 1
        except ValueError as exc:
            raise SystemExit(f"{path}: {exc}") from exc
    print("有预测记录的公司", covered, "现行证据索引", len(paths) - archived, "历史研究", archived)
