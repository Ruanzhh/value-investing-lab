from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'skills/deep-valuation/scripts'))
from owner import run

# 金额亿元。路径依次是承压、基准、同经营高成本、扩张。
# 各行给出三年收入、经营净利率、增收资金率、过渡增速、成熟增长与回报、剩余盈利份额。
model = {'shares': 4.62525,
 'quote': 16.94,
 'cost': 0.12,
 'rate': 0.11,
 'premium': 0.025,
 'sales': 73.02,
 'open': 8.93,
 'owed': 3.3,
 'mid': 0,
 'pay': 0.4,
 'extra': 0.003,
 'weights': [0.25, 0.43, 0.14, 0.18],
 'hit': 0.02,
 'shock': 2,
 'states': [([62, 61, 64], 0.078, 0.46, [0.025, 0.02, 0.015], 0.01, 0.105, 1),
            ([77, 81, 85], 0.116, 0.4, [0.045, 0.035, 0.03, 0.025], 0.02, 0.14, 1),
            ([77, 81, 85], 0.116, 0.4, [0.045, 0.035, 0.03, 0.025], 0.02, 0.14, 1),
            ([85, 97, 110], 0.135, 0.3, [0.07, 0.05, 0.04, 0.03], 0.025, 0.17, 1)],
 'outside': ([79.09, 87.91, 96], 0.13),
 'tests': {'credit': {'loss': 3.1},
           'weak': {'margin': -0.013, 'capital': 0.08, 'dk': 0.01, 'loss': 1.2},
           'mix': {'margin': 0.004, 'capital': -0.02}},
 'dates': ('2026-12-13', '2029-12-13')}

if __name__ == '__main__':
    run(model)
