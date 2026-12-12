"""人民币 A 股按路径加权。模型传入逐日每股分配和除息终值，所有金额为名义数。"""
from datetime import date
from math import isclose
from collections import defaultdict
import json

START, END = '2026-12-12', '2029-12-12'
BUY, SELL = .0003, .0008
RATES = (.18, .04, .02)


def years(day):
    return (date.fromisoformat(day) - date.fromisoformat(START)).days / 365.25


def present(cash, rate, net=True):
    return sum(x * (1 - SELL if net and t == END else 1) / (1 + rate)**years(t)
               for t, x in cash.items())


def irr(cash, cost):
    lo, hi = -.99, 10.
    assert present(cash, lo) > cost > present(cash, hi) > 0
    for _ in range(80):
        m = (lo + hi) / 2
        if present(cash, m) > cost:
            lo = m
        else:
            hi = m
    assert isclose(present(cash, m), cost)
    return m


def analyze(cash, quote, k, shares):
    cash = dict(sorted(cash.items()))
    assert all(START < day <= END and x >= 0 for day, x in cash.items())
    pv = present(cash, k, False)
    prices = [present(cash, r) / (1 + BUY if r == .18 else 1 - SELL) for r in RATES]
    for i, r in enumerate(RATES):
        assert abs(irr(cash, prices[i] * (1 + BUY if not i else 1 - SELL)) - r) < 1e-9
    checks = {}
    for tag, p in [('quote', quote), ('limit', prices[0])]:
        cost = p * (1 + BUY)
        checks[tag] = dict(discount=1-p/pv, gain=present(cash, 0)-cost,
                           irr=irr(cash, cost), hold=irr(cash, p*(1-SELL)))
        for label, r in [('target', .18), ('flat', 0), ('equity', k), ('lower', k-.015)]:
            net = label in ('target','flat')
            gap = (cost if net else p) - present(cash, r, net)
            t = max(0, cash[END] + gap * (1+r)**years(END) / (1-SELL if net else 1))
            checks[tag][label] = [t, 1-t/cash[END]]
    return dict(cash=cash, div=sum(cash.values())-cash[END], value=pv, prices=prices,
                caps=[x*shares for x in prices], checks=checks,
                k_range=[present(cash, k+d, False) for d in (-.015,.015)])


def run(model, weights, quote, k, shares, variants):
    def mix(paths, w):
        assert isclose(sum(w), 1) and min(w) >= 0 and len(paths)==len(w)
        cash = defaultdict(float)
        for path, p in zip(paths, w):
            for day, x in path['cash'].items():
                cash[day] += x*p
        a = analyze(cash, quote, k, shares)
        for key in ('earnings','total'):
            a[key] = sum(p*x[key] for p,x in zip(w,paths))
        return a
    paths = [model(i) for i in range(len(weights))]
    base = mix(paths, weights)
    limit = base['prices'][0]
    def compare(a):
        c = a['cash']
        a['limit_irr'] = irr(c, limit*(1+BUY))
        a['limit_gain'] = present(c,0)-limit*(1+BUY)
        return a
    for p in paths:
        p.update(compare(analyze(p['cash'],quote,k,shares)))
    tests = {}
    for key, args in variants.items():
        opts = args.copy()
        w = opts.pop('weights',weights)
        tests[key] = compare(mix([model(i,**opts) for i in range(len(w))],w))
    tests['delay'] = compare(analyze({**base['cash'],END:base['cash'][END]/(1+k)},quote,k,shares))
    flips = []
    for j,rate in enumerate(RATES):
        source,dest = (0,3) if base['prices'][j] < quote else (1,0)
        change = paths[dest]['prices'][j]-paths[source]['prices'][j]
        move = min(weights[source], (quote-base['prices'][j])/change)
        assert move >= 0
        w = list(weights)
        w[source] -= move
        w[dest] += move
        a = mix(paths,w)
        flips.append([source,dest,move,a['checks']['quote']['hold' if j else 'irr']])
    print(json.dumps(dict(base=base,paths=paths,tests=tests,flips=flips),ensure_ascii=False,indent=2))
