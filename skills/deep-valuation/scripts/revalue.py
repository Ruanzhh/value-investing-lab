"""沿用各报告的逐期经营账，重算原股东现金与预测期后价值。货币为人民币。
python3 -B revalue.py [--holding-review] [六位代码 ...]。仅执行本仓已审查的公司脚本，在临时目录中复算。
"""
import contextlib
import io
import json
import runpy
import shutil
import sys
import tempfile
from datetime import date
from math import isclose
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TODAY = '2026-12-13'
RATES = (.18, .04, .02)


def source(d, adjust=False):
    """保留计价切换前的基准结果，绝不改写已冻结的报告。"""
    src = d / 'valuation'
    script = next(f for f in src.glob('*.py') if f.stem in ('model', 'calculate'))
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)/'reports'/d.name/'valuation'
        tmp.mkdir(parents=True)
        for f in (script, src/'inputs.json'):
            if f.exists():
                shutil.copy(f, tmp)
        if adjust and d.name[:6] in ('600690','300760'):
            p=tmp/'inputs.json'
            args=json.loads(p.read_text())
            for state in args['scenarios'][:2]:
                if d.name.startswith('600690'):
                    state.update(revenue=[2950,3030,3110],profit=[170,180,189],profit_2026=170)
                else:
                    state.update(revenue=[380,410,445],margin=[.26,.265,.27])
            p.write_text(json.dumps(args))
        # 模型引用本仓共享模块，在独立进程入口执行。
        with contextlib.redirect_stdout(io.StringIO()) as output:
            ns = runpy.run_path(str(tmp/script.name), run_name='__main__')
        def read(name):
            p = tmp/name
            return json.loads(p.read_text()) if p.exists() else {}
        j = read('results.json')
        if (not adjust or d.name.startswith('600660')) and (src/'results.json').exists():
            stored = json.loads((src/'results.json').read_text())
            assert (j or json.loads(output.getvalue())) == stored, d
            j = stored
        return ns, j, read('inputs.json'), output.getvalue()


def extract(d, adjust=False):
    c = d.name[:6]
    ns, j, x, out = source(d,adjust)
    paths = []
    buy, sell, tax = .0003, .0008, .1 if c == '300760' else 0
    days = 365 if c in '002415 002487 300274 300760 600031 600406 600519 600660 600690'.split() else 365.25
    if 'BUY_FEE' in ns:
        buy, sell = ns['BUY_FEE'], ns['SELL_FEE']
    if c in ('000333','300308','300750'):
        buy = sell = .001

    def add(w, pay, end, equity, price, earn=0, pe=0, conversion=None):
        # 同一天的分红另列，避免把末期分红计入卖出费用。
        paths.append(dict(w=w, pay={str(t):a for t,a in pay.items()}, end=str(end),
                          equity=equity, price=price, profit=earn, pe=pe, fc=conversion))
    components = []
    if c == '000333':
        n = x['a_ex_treasury'] + x['h_ex_treasury']
        for f in j['expected']['cases']:
            a=f['rows'][-1]
            add(f['p'],f['flows'],x['end'],f['terminal_equity'],f['terminal_per_share'],
                f['operating'],f['pe'],a['fcfe']/f['operating'])
    elif c == '002027':
        n=x['shares']
        for f in j['paths']:
            a=f['annual'][-1]
            add(f['weight'],dict(zip(x['payment_dates'],[y['dps'] for y in f['annual']])),
                x['end_date'],f['terminal_equity'],f['terminal_price'],a['profit'],f['pe'],a['fcfe']/a['profit'])
    elif c == '002415':
        n=ns['SHARES']
        for _,w,s,m,pe,extra,divs in ns['PATHS']:
            flows=[v*b for v in divs for b in (.6,.4)]
            if adjust and s==1225:
                m=.16
            eq=s*m*pe+extra
            add(w,dict(zip(ns['DATES'],flows)),ns['END'],eq,eq/n,s*m,pe,1-(.55+.225)*max(0,s-1008)/3/(s*m) if adjust else divs[-1]*n/(s*m))
    elif c == '002487':
        n=ns['SHARES']
        for state,_,w,pe in ns['PATHS']:
            ledger,eq,divs=ns['project'](state,pe)
            a=ledger[-1]
            add(w,dict(zip(ns['PAY'],divs)),ns['END'],eq,eq/n,a['earnings'],pe,a['fcfe']/a['earnings'])
    elif c == '300274':
        n=ns['OUT']
        for s in ns['STATES']:
            e,eq,divs,a=ns['path'](s)
            add(s.weight,dict(zip(ns['TIMES'],divs)),ns['END'],eq,eq/ns['REGISTERED'],e,s.pe,a[-1][2]/e)
    elif c == '300308':
        n=x['facts']['registered_shares']-x['facts']['treasury_shares']
        for f in j['cases']:
            a=f['rows'][-1]
            add(f['probability'],{y['date']:y['dps'] for y in f['rows']},f['terminal_date'],
                f['terminal_equity'],f['terminal_price'],f['terminal_operating_profit'],
                f['pe'],a['fcfe']/a['parent_operating_profit'])
    elif c == '300760':
        n=x['shares']
        for f in j['scenarios']:
            a=f['bridge'][-1]
            add(f['p'],dict(zip(x['dates'],[v/(1-tax) for v in f['dividends']])),x['dates'][-1],
                f['value'],f['terminal_price'],f['profit'],f['pe'],(a['fcfe']-a['interest'])/f['profit'])
    elif c == '600031':
        n=ns['CURRENT']
        for s in ns['states']:
            if adjust and s.name.startswith('常态'):
                s=ns['replace'](s,overseas_growth=.06,burden=.17)
            a,pe,eq,flows=ns['project'](s)
            add(s.prob,dict(zip(ns['DATES'][:-1],flows)),ns['END'],eq,eq/ns['ISSUED'],
                a[-1][1],pe,a[-1][2]/a[-1][1])
    elif c == '600406':
        n=ns['REGISTERED']
        for s in ns['STATES']:
            f=ns['path'](s)
            a=f['ledger'][-1]
            add(s.weight,dict(zip(ns['PAY_DATES'],f['divs'])),ns['END'],f['value'],f['quote'],
                a[1]/f['bridge'],f['pe'],(a[3]-(a[2]-a[1]))/a[1])
    elif c == '600519':
        n=ns['SHARES']
        for s in ns['SCENARIOS'].values():
            flows,(revenue,e,_,_,eq)=ns['project'](s)
            add(s[0],dict(zip(ns['DATES'][:-1],flows)),ns['DATES'][-1],eq,eq/n,e,s[4],1-(s[5]+s[6]-1+316*(1-1/((1+s[1])*(1+s[2])))*revenue/1715)/e)
    elif c == '600660':
        n=ns['SHARES']
        for i,f in enumerate(j['paths']):
            if adjust and i<2:
                spec=dict(ns['SCENARIOS'][i],revenue=[490,515,540],margin=[.19,.19,.191],
                          capex=[60,60,60],wc=[8,9,10],payout=.55)
                f=ns['path'](spec)
            a=f['years'][-1]
            add(f['p'],{str(t):v for t,v in f['flows'][:-1]},str(f['flows'][-1][0]),f['equity'],f['terminal_price'],
                a['operating_profit'],f['pe'],(a['fcfe']-a['surplus_interest'])/a['operating_profit'])
    elif c == '600690':
        n=x['current_shares']/1e8
        for f,s in zip(j['paths'],x['scenarios'],strict=True):
            e=f['profit_2029']
            add(f['p'],dict(zip(x['distribution_dates'],f['dividend_ps'])),x['terminal_date'],
                f['value'],f['terminal_price'],e,s['pe'],f['fcfe'][-1]/e)
    elif c == '600887':
        n=x['issued_shares_100m']
        for f,s in zip(j['paths'],x['scenarios'],strict=True):
            e=f['profits'][-1]
            add(f['probability'],dict(f['cash'][:-1]),x['terminal_date'],
                f['terminal_value'],f['terminal_price'],e,s['pe'],f['fcfe'][-1]/e)
    elif adjust and c in ('605098','688578','920599'):
        from owner import build
        import cashflows as cf
        from copy import deepcopy
        model=deepcopy(ns['model'])
        n=model['shares']
        start,finish=cf.START,cf.END
        cf.START,cf.END=model['dates']
        try:
            for i,w in enumerate(model['weights']):
                sales,m,b,growth,g,r,cliff=model['states'][i]
                if c=='605098' and i in (1,2):
                    model['states'][i]=([9.7,10.2,10.7],.35,.50,[.045,.035,.025,.02],g,.18,1)
                if c=='688578':
                    share=(.05,.15,.15,.40)[i]
                    factor=(7+5*share)/12
                    model['states'][i]=(sales,m,b,growth[:-1]+[factor-1],g,r,share/factor)
                path=build(model,i)
                flows=path['cash']
                equity=path['total']
                if c=='688578':
                    # 只释放此前随扩张实际新增、到2035年不再需要的经营备付。
                    pre=path['tail'][-2][0]
                    paid=max(0,pre-model['sales'])*.14
                    release=min(paid,.14*pre*(1-share))
                    equity+=release/(1+path['rate'])**6
                if c=='920599':
                    flows['2027-06-15']*=n/4.47544552
                flows.pop(cf.END)
                add(w,flows,cf.END,equity,equity/n,path['earnings'])
        finally:
            cf.START,cf.END=start,finish
    elif c == '300750':
        n=45.72771347
        f=j['probability_weighted_forecast']
        for case in f['cases']:
            bounds = j['scenarios'][case['scenario']]['bounds']
            chosen = next(p for p in bounds if isclose(p['terminal_equity'], case['terminal_equity']))
            components.append(({a['date']: a['dividend_per_share'] for a in chosen['rows']},
                               chosen['terminal_per_share']))
        add(1,{y['date']:y['dividend_per_share'] for y in f['rows']},f['terminal_date'],
            f['terminal_equity'],f['terminal_per_share'])
    elif c == '000596':
        n=x['shares']
        components = [(dict(p['dividends']), p['terminal_value']/n) for p in j['joint_scenarios']]
        f=j['expected']
        add(1,dict(f['weighted_net_cashflows'][:-1]),x['terminal_date'],f['terminal_value'],f['terminal_value']/n)
    else:
        ledger = json.loads(out)
        f = ledger['base']
        for p in ledger['paths']:
            cash = dict(p['cash'])
            terminal = cash.pop(max(cash))
            components.append((cash, terminal))
        n=ns['N'] if 'N' in ns else ns['model']['shares']
        end=max(f['cash'])
        price=f['cash'].pop(end)
        add(1,f['cash'],end,f['total'],price)
    assert isclose(sum(a['w'] for a in paths),1) and len({a['end'] for a in paths})==1
    data = dict(paths=paths,n=n,days=days,buy=buy,sell=sell,tax=tax,end=paths[0]['end'])
    if components:
        data['components'] = components
    return data


def multiple(spec, fc, dk=0, slower=0, mature_at_cost=False):
    """把末年经营盈利归一为1。净投入约束逐步过渡，成熟段不延续超常增长。"""
    k,growth,r,g,years=spec
    k=k/100+dk
    g,growth,r=g/100,growth/100,r/100
    years=int(years)
    assert k>g and r>max(growth,g)
    income=1
    pv=0
    for i in range(1,years+1):
        step=g+(growth-g)*(years-i)/max(years-1,1)
        income*=1+step
        ratio=min(1-step/r,fc+(1-g/r-fc)*i/(years+slower))
        pv+=income*ratio/(1+k)**i
    # 只换成熟段的新增回报。过渡期仍沿用原投入与现金恢复过程。
    mature_r = k if mature_at_cost else r
    return pv+income*(1+g)*(1-g/mature_r)/(k-g)/(1+k)**years


def evaluate(data, cfg, dk=0, slower=0, base=False, weights=None, mature_at_cost=False):
    paths=data['paths']
    specs=cfg['tail']
    if specs:
        assert len(specs)==len(paths)
    weights=weights or [a['w'] for a in paths]
    assert isclose(sum(weights),1) and min(weights)>=0
    pay={}
    terminal=equity=0
    details=[]
    for i,(w,a) in enumerate(zip(weights,paths,strict=True)):
        pe=a['pe']
        if specs and not base:
            pe=multiple(specs[i],min(a['fc'],1),dk,slower,mature_at_cost)
        eq=a['equity']+(pe-a['pe'])*a['profit']
        price=a['price']*eq/a['equity']
        equity+=w*eq
        terminal+=w*price
        for t,v in a['pay'].items():
            pay[t]=pay.get(t,0)+w*v
        details.append([pe,price,eq])
    return dict(equity=equity,terminal=terminal,pay=pay,details=details)


def price(data, cfg, result, start=None):
    start = start or cfg.get('as_of', TODAY)
    end,days=data['end'],data['days']
    b,s,tax=data['buy'],data['sell'],data['tax']
    def t(d):
        return (date.fromisoformat(d)-date.fromisoformat(start)).days/days
    assert all(0<t(d)<=t(end) for d in result['pay'])
    terminal=result['terminal']
    def div(k):
        return sum(v/(1+k)**t(d) for d,v in result['pay'].items())
    def net(k):
        return (1-tax)*div(k)+terminal*(1-s)/(1+k)**t(end)
    def irr(cost):
        lo,hi=-.95,5
        for _ in range(80):
            r=(lo+hi)/2
            if net(r)>cost:
                lo=r
            else:
                hi=r
        assert isclose(net(r),cost,rel_tol=1e-9)
        return r
    prices=[net(r)/(1+b if i==0 else 1-s) for i,r in enumerate(RATES)]
    for i,(p,r) in enumerate(zip(prices,RATES)):
        assert abs(irr(p*(1+b if i==0 else 1-s))-r)<1e-9
    q=cfg['quote']
    k=cfg['cost']
    def need(p,r):
        return max(0,(p*(1+b)-div(r)*(1-tax))*(1+r)**t(end)/(1-s))
    def implied(r):
        return (q-div(r))*(1+r)**t(end)
    return dict(value=div(k)+terminal/(1+k)**t(end),prices=prices,
                caps=[v*data['n'] for v in prices],irr=irr(q*(1+b)),hold=irr(q*(1-s)),
                need=[[need(p,r) for r in (.18,0)] for p in (q,prices[0])],
                implied=[implied(r) for r in (k,k-.015)],
                hold_needed=[max(0,(q*(1-s)-div(r)*(1-tax))*(1+r)**t(end)/(1-s)) for r in (.04,.02)])


def protection(data, cfg, result):
    """沿用原经营路径，比较不同入场成本的累计净回报。分配不再投资。"""
    def proceeds(pay, terminal):
        return sum(pay.values())*(1-data['tax']) + terminal*(1-data['sell'])

    # 部分底稿在传入重估模型前已加权，仍要回到原路径联测分红与终值。
    cases = data.get('components') or [(p['pay'], detail[1]) for p, detail in
                                       zip(data['paths'], result['details'], strict=True)]
    totals = [proceeds(pay, end) for pay, end in cases]
    index = min(range(len(totals)), key=totals.__getitem__)
    mean = proceeds(result['pay'], result['terminal'])
    assert mean >= min(totals) or isclose(mean, min(totals))
    assert mean <= max(totals) or isclose(mean, max(totals))
    weak = totals[index]
    def room(required):
        terminal = result['terminal']
        if terminal <= 0:
            return None
        return 0.0 if isclose(required, terminal, rel_tol=1e-12) else 1-required/terminal

    def at(p, required):
        paid = p*(1+data['buy'])
        return dict(paid=paid, expected_return=mean/paid-1, weak_return=weak/paid-1,
                    target_room=room(required[0]), breakeven_room=room(required[1]))

    return dict(weak_path=index+1, weak_cash=weak, expected_cash=mean,
                quote=at(cfg['quote'], result['need'][0]),
                buy_limit=at(result['prices'][0], result['need'][1]))


def run(d):
    cfg=json.loads((d/'valuation/reassessment.json').read_text())
    before=extract(d)
    data=extract(d,True) if d.name[:6] in ('600690','600660','600031','002415','605098','688578','920599','300760') else before
    def calc(**kw):
        row=evaluate(data,cfg,**kw)
        return {**row,**price(data,cfg,row)}
    out=calc()
    out['protection'] = protection(data, cfg, out)
    out['operating']=calc(base=True)
    baseline=evaluate(before,cfg,base=True)
    out['prior']={**baseline,**price(before,cfg,baseline)}
    reprice=evaluate(before,cfg)
    out['tail_only']=price(before,cfg,reprice)
    out['inputs']=data
    if cfg['tail']:
        out['higher_cost']=calc(dk=.01)
        out['slower']=calc(slower=2)
        out['both']=calc(dk=.01,slower=2)
        out['lower_cost']=calc(dk=-.01)
        w=[p['w'] for p in data['paths']]
        worst=min(range(len(w)),key=lambda i:out['details'][i][1])
        i=max(range(len(w)),key=w.__getitem__)
        w[i]-=.1
        w[worst]+=.1
        out['shift']=calc(weights=w)
    elif d.name.startswith('000596') and cfg.get('as_of'):
        # 公司模型已经逐情景计算衰减和旧版替换。source 已核验存盘结果。
        v = d / 'valuation'
        x = json.loads((v / 'inputs.json').read_text())
        j = json.loads((v / 'results.json').read_text())
        assert cfg['as_of'] == x['research_date'] == x['market']['date']
        assert cfg['quote'] == x['market']['a_price'] and cfg['cost'] == x['equity_cost']
        assert isclose(out['value'], j['expected']['value'])
        for key in ('prior','operating','tail_only','lower_cost','mature_at_cost'):
            values = j['comparisons'] if key in j['comparisons'] else j['sensitivity']
            raw = values[key]
            trial = {k: raw[k] for k in ('pay','terminal')}
            out[key] = {**trial, **price(data,cfg,trial)}
            assert isclose(out[key]['hold'], raw['hold'])
            assert isclose(out[key]['prices'][0], raw['buy'])
    alt=cfg.get('independent')
    if alt:
        assert max(alt)==data['end']
        out['independent']=price(data,cfg,dict(pay={t:v for t,v in alt.items() if t!=data['end']},
                                             terminal=alt[data['end']]))
    return out


def holding_review(d):
    """同日、同报价的归因和反证，不能据此确认退出。"""
    cfg = json.loads((d/'valuation/reassessment.json').read_text())
    out = run(d)
    q, terminal = cfg['quote'], out['terminal']
    trials = {key: out[key] for key in ('prior', 'operating', 'tail_only')}
    trials['current'] = out
    if cfg['tail']:
        trials['lower_cost'] = out['lower_cost']
        data = out['inputs']
        trials['mature_at_cost'] = price(data, cfg, evaluate(data, cfg, mature_at_cost=True))
    elif 'mature_at_cost' in out:
        trials.update({k: out[k] for k in ('lower_cost', 'mature_at_cost')})
    if 'independent' in out:
        trials['independent'] = out['independent']

    # 用未舍入报价比较，避免求根误差把恰好触线判到另一侧。
    def status(result):
        ref, strict = result['prices'][1:]
        assert 0 < ref < strict
        return dict(hold=result['hold'], at_4=q >= ref, at_2=q >= strict)

    return dict(company=d.name, as_of=cfg.get('as_of', TODAY), quote=q, end=out['inputs']['end'],
                terminal_change=[v/terminal-1 if terminal > 0 else None for v in out['hold_needed']],
                trials={key: status(result) for key, result in trials.items()})


def summarize_holds(rows):
    """不支持某一试算时不计入该试算分母。与现行模型的比较只用配对样本。"""
    dates = sorted({r.get('as_of', TODAY) for r in rows.values()})
    if len(dates) > 1:
        return dict(as_of=None, by_date={
            day: summarize_holds({c:r for c,r in rows.items() if r.get('as_of', TODAY)==day})
            for day in dates})
    summary = {}
    for key in sorted({k for row in rows.values() for k in row['trials']}):
        paired = {code: r['trials'] for code, r in rows.items() if key in r['trials']}
        item = dict(n=len(paired))
        for line in ('at_4', 'at_2'):
            now = {c for c, t in paired.items() if t['current'][line]}
            trial = {c for c, t in paired.items() if t[key][line]}
            item[line] = dict(current=len(now), trial=len(trial),
                              current_only=sorted(now-trial), trial_only=sorted(trial-now))
        summary[key] = item
    return dict(as_of=dates[0] if dates else None, summary=summary, companies=rows)


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    selected=set(sys.argv[1:])
    review = '--holding-review' in selected
    selected.discard('--holding-review')
    covered = {p.parents[1].name[:6]: p.parents[1]
               for p in sorted((ROOT/'reports').glob('??????-*/valuation/reassessment.json'))}
    missing = selected.difference(covered)
    if missing:
        raise SystemExit('未找到重估输入 ' + ', '.join(sorted(missing)))
    compute = holding_review if review else run
    rows = {code: compute(d) for code, d in covered.items() if not selected or code in selected}
    print(json.dumps(summarize_holds(rows) if review else rows, ensure_ascii=False, indent=2))
