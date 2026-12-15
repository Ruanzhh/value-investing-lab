# 反转测算口径

[反转计算器](../../deep-valuation/scripts/turnaround.py)与[长期模型](../../deep-valuation/scripts/revalue.py)共用逐日折现和价格回代。两种模式都只读标准输入。先为候选做反推，正式研究要另行独立估算。所有数字须由原件与明确假设推导，下面是虚构数据。

## 先做反推

在仓库根执行 `python3 -B skills/deep-valuation/scripts/turnaround.py --screen < input.json`。使用下文同格式输入，初筛允许只给一条或多条待核的经营解释，省略权重、评级、复核字段和内在价值。保留策略、日期、报价、股数、税费及各路径的名称、分配与退出测算。不能对不同路径的最好部分拼接求和。

- `market` 以有独立依据的股权回报率 `cost` 反推价格可能要求的结果，不扣个人费用。缺少依据则留空。这只是一种市场解释，可替换回报率、盈利分母和倍数重算。
- `target` 回答为满足个人年化门槛需要什么。设现价 P、买卖费率 b、s，剩余年数 H，净分配 dₜ，年化 r。所需期末每股报价为 `max(0, [P × (1+b) − Σ dₜ/(1+r)^t] × (1+r)^H / (1−s))`。即使报告期只剩半年，也按实际日期计算。
- 乘路径内终点普通股亿股数，得到所需股权金额 `required_equity_yi`。在指定倍数下扣除未重复计价的额外净资产再除以 PE，得到 `required_earnings_yi`，最低按零。直接估权益时不反推盈利。`headroom_yi` 为该路径的期末股权估计减所需金额，负数表示缺口。转成单价、销量、吨利或现金回收要求，与公司、客户及同业证据比对。工具不输出初筛买点。

## 四类路径共用一个终点

在仓库根执行 `python3 -B skills/deep-valuation/scripts/turnaround.py < input.json`。临时试算放仓外。正式公司在唯一的 `valuation/reassessment.json` 保留当前策略输入，主报告和附录交代证据。执行 `python3 -B skills/deep-valuation/scripts/revalue.py 六位代码` 按策略复算。原三年模型的 `initial` 和 `revision` 不应混入反转输入。需要换策略时单独重建，重新记录报价时点。

```json
{
  "strategy": "turnaround", "grade": "C", "event": "confirmed", "reviewed": false,
  "origin": "2026-12-14", "as_of": "2026-12-14",
  "next_review": "2027-04-30", "end": "2027-12-14",
  "quote": 10, "shares_yi": 10, "cost": 0.09,
  "buy_fee": 0.0003, "sell_fee": 0.0008, "dividend_tax": 0.10,
  "paths": [
    {"state":"upside",  "weight":0.2, "shares_yi":10, "earnings_yi":12, "pe":14, "extra_yi":2, "owner_yi":155, "dividends":[["2027-06-30",0.3]]},
    {"state":"normal",  "weight":0.4, "shares_yi":10, "earnings_yi":10, "pe":12, "extra_yi":0, "owner_yi":125, "dividends":[["2027-06-30",0.2]]},
    {"state":"delay",   "weight":0.3, "shares_yi":11, "exit_yi":88, "owner_yi":99, "dividends":[]},
    {"state":"failure", "weight":0.1, "shares_yi":12, "exit_yi":24, "owner_yi":24, "dividends":[]}
  ]
}
```

- `origin` 为本次事件估值首次计价日。`end` 事先固定。后续在原终点复算，只更新 `as_of`、最新未复权报价 `quote`、剩余可得现金和有证据变化的假设。对照上期底稿核验原日期，程序无法自行证明初始输入未被重写。`next_review` 取下一次证据检查、失效条件和到期日中最早的日期。另注明报价时间 `quote_time`、币种和股份类别。
- `event` 的 `pending` 表示经营证据尚待确认，保留有依据的测算，`entry_restriction` 注明买点未启用。`confirmed` 表示经营确认，仍需独立判断预期差和风险。`realized`、`invalidated`、达到验证或到期日、评级 D、`pricing_paused: true` 均停止沿用旧报价。此时仍须分析持有风险。未通过[独立复核](../../valuation-review/SKILL.md)时保留 `reviewed: false`，结果仅在 `diagnostic` 下，不能计入持有触线。复核后按实际范围记录，程序不认证审查质量。
- `weight` 是经营和定价的联合概率，四类 `upside / normal / delay / failure` 允许重复拆分，合计为 1。零权重须有排除依据。若无法估计权重，先用反推模式。每条路径的金额单位为亿元，分配与每股报价为元，股本为亿股。首次估算的分配、份额和股东剩余权益须能分别追溯。
- 正盈利时，退出股权金额为 `earnings_yi × pe + extra_yi`。写明盈利所属期间及终点可知程度，`extra_yi` 只含已扣相关义务且未进入利润的独立净资产。其他情形用 `exit_yi` 直接输入有依据的归母普通股权益市场金额，不再加资产。各路径均先按其 `shares_yi` 摊薄，再加权。顶层 `shares_yi` 仅用于将当前三档报价换算成等价市值。配股出资、拆并股等先换算到原持一股的口径。
- `owner_yi` 为同日除息后独立估计的归母普通股内在权益。按股本逐条计算得到 `owner_terminal`，再与毛分配用独立股权成本折至今天。任一正权重路径缺少依据则当前合理价值 `value` 留空，缺 `cost` 同样处理。`equity` 是整体内在权益的加权值，用于报告摘要。未来市场报价 `terminal` 仅用于计算回报，不能填入内在权益字段。
- `dividends` 为原持一股可得的未来税前分配，按实际到账日列示。税费必填小数。示例按每次分配净额简化，A 股自然人须核[持股期限及股息税](https://czj.beijing.gov.cn/zwxx/2024zcwj/2024qtwj/202406/t20240621_3723545.html)，不可直接沿用长期免税。费率、扣税时点、已取得权利、买入与持有税基不同且影响结论，或提前现金退出、分笔出售、增资追缴、最低佣金、换汇等无法由共同终点和比例费率表达时，另按原股东实际有权取得的逐日现金重算并回代。延迟路径按原终点尚未恢复的权益估算，不能把未来好转搬到今天。
- `prices / caps` 顺序为买入、参考卖出、严格卖出，新增按含费成本，续持按今天卖出的净所得。`irr / hold` 是期望现金流各自对应的年化。`horizon_target` 是无分配时年化目标对应的累计要求。`net_return` 是新增后分配不再投资的累计净回报。存在提前分配时用逐日回报等式检验达标，勿直接比两个累计数。`loss_weight` 是现价下名义亏损的情景权重，不代表永久损失概率。剩余期极短时若年化无法可靠回代，相应字段为空。保留已核实的价值和价格，改查净回收、折现差额和持有反证，不凭触线自动退出。
- `need` 的两行依次为现价与买入上限，各列为达到目标与保本所需的期末每股报价。`cases` 中各路径的 `net_return` 依次采用现价与上限。`hold_needed` 按 4%、2% 分列。按[价格容错](../../value-investing/references/quantitative-principles.md#再检验价格容错)另测联动不利情形和可信完整反例。输入不包含个人约束，程序不判断是否可以下单。

示例中，期末每股市场报价加权为 10.80 元，独立内在权益为 11.00 元，期间毛分配 0.14 元。按示例报价，累计净回报约 9.14%，试算未达到年化要求。没有审查结论，这些数不能用作公司估值。
