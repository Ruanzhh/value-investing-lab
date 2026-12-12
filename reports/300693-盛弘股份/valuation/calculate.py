from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'skills/deep-valuation/scripts'))
from owner import run

# 金额亿元。路径依次是承压、基准、同经营高成本、扩张。
# 各行给出三年收入、经营净利率、增收资金率、过渡增速、成熟增长与回报、剩余盈利份额。
model = {'shares': 3.12795823,
 'quote': 31.55,
 'cost': 0.11,
 'rate': 0.1,
 'premium': 0.025,
 'sales': 42.71,
 'open': 6.1,
 'owed': 1.65,
 'mid': 0.4,
 'pay': 0.46,
 'extra': 0.005,
 'weights': [0.22, 0.44, 0.14, 0.2],
 'hit': 0.02,
 'shock': 1.6,
 'states': [([42, 43, 45], 0.091, 0.34, [0.025, 0.02, 0.02], 0.015, 0.115, 1),
            ([49, 55, 62], 0.134, 0.34, [0.085, 0.065, 0.05, 0.04, 0.03], 0.03, 0.15, 1),
            ([49, 55, 62], 0.134, 0.34, [0.085, 0.065, 0.05, 0.04, 0.03], 0.03, 0.15, 1),
            ([55, 69, 83], 0.152, 0.22, [0.13, 0.1, 0.075, 0.05, 0.035], 0.03, 0.18, 1)],
 'outside': ([52.38, 62.83, 73], 0.145),
 'tests': {'delivery': {'shock': 3},
           'flat': {'margin': -0.008, 'fade': 0.5},
           'surge': {'external': True, 'dk': -0.01},
           'long': {'dr': 0.08},
           'dilute': {'grant': (0.028288, 31.89, 0.028288)},
           'reuse': {'capital': -0.08}},
 'dates': ('2026-12-13', '2029-12-13')}

if __name__ == '__main__':
    run(model)
