"""重估前审查：原时点压力复算，不覆盖正式估值。"""
import copy
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# 现行模型已改用自然年度，旧压力复算仅读对应历史版本。
REVISION = '5c7c55d997e8036dd48b595be5bad0a3395b9ea9'


def historical(name):
    return subprocess.check_output(
        ['git', 'show', f'{REVISION}:./{name}'], cwd=ROOT, text=True)


m = {'__file__': str(ROOT / 'calculate.py'), '__name__': 'frozen_model'}
exec(compile(historical('calculate.py'), 'calculate.py', 'exec'), m)
x = json.loads(historical('inputs.json'))
# 固定原时点及储备口径，避免以新行情覆写历史复核。
x['research_date']='2026-11-07'
x['market']['a_price']=105.01
x['liquidity']['variable_reserve']=0
old = json.loads((ROOT / 'review-20261117.json').read_text())['original']

def evaluate(data):
    z = m['run'](data)['expected']
    return dict(buy=z['a_buy_price'], sell=z['reasonable_sell']['price'],
                irr_at_original_price=z['a_price_irr'], terminal_equity=z['terminal_value'],
                annual_total_profit=[row['total_np'] for row in z['years']])

out = {'status': '原时点条件压力测试，不是新正式估值；金额亿元，每股元',
       'original_pricing_date': x['research_date'], 'original_price': x['market']['a_price'],
       'original': evaluate(x), 'tests': {}}
assert abs(out['original']['buy'] - old['buy']) < 1e-9
assert abs(out['original']['sell'] - old['sell']) < 1e-9
for shift in [.02, .04]:
    y = copy.deepcopy(x)
    for case in y['business_cases'].values():
        case['selling_ratio'] = [v + shift for v in case['selling_ratio']]
    out['tests'][f'all_selling_ratio_plus_{shift}'] = evaluate(y)
y = copy.deepcopy(x)
y['business_cases']['recovery']['selling_ratio'] = [.33, .33, .33]
out['tests']['ordinary_recovery_selling_ratio_stays33pct'] = evaluate(y)
for profit in [23.1, 20]:
    y = copy.deepcopy(x)
    y['fy2026_profit_estimate'] = profit
    out['tests'][f'fy2026_profit_only_{profit}'] = evaluate(y)
    # 原模型此字段只控制分红。再用同额归母现金损失检查一次性冲击，
    # 不能把单改分红基数的微小影响说成经营下滑没有影响。
    y['liquidity']['sep30_to_research_net_change_assumption'] -= x['fy2026_profit_estimate'] - profit
    out['tests'][f'fy2026_profit_and_equal_cash_loss_{profit}'] = evaluate(y)
for key, delta in [('nwc_increase', 5), ('growth_capex', 5)]:
    y = copy.deepcopy(x)
    for case in y['business_cases'].values():
        case[key] = [v + delta for v in case[key]]
    out['tests'][f'all_annual_{key}_plus5'] = evaluate(y)
y = copy.deepcopy(x)
y['initial_dividend']['date'] = '2027-03-31'
out['tests']['interim_dividend_delayed_90days'] = evaluate(y)
out['broker_2026_2028_parent_profit'] = {
    'guotai_haitong_eps_times_shares': [v*x['shares'] for v in [4.37, 5.99, 7.03]],
    'china_merchants_eps_times_shares': [v*x['shares'] for v in [4.37, 4.96, 5.2]],
    'soochow': [24.3, 26.5, 29.6]}
out['time_passage_only_buy_nov17'] = out['original']['buy'] * 1.18**(10/365.25)
assert out == json.loads((ROOT / 'review-20261117.json').read_text())
print(json.dumps(out, ensure_ascii=False, indent=2))
