"""按年度记录归母经营、净投入、分配及期末留存。金额亿元，股数亿股。"""
import cashflows as cf


def build(cfg, i, margin=0, capital=0, dk=0, dr=0, external=False,
          freeze=False, loss=0, fade=1, exposure=1, shock=0, grant=None):
    n = cfg['shares']
    sales, m, b, growth, g, r, cliff = cfg['states'][i]
    if external:
        sales, m = cfg['outside']
    s0 = cfg['sales']
    rate = cfg['rate'] + dk + (cfg['premium'] if i == 2 else 0)
    assert rate > g >= 0 and r + dr > g
    reserve = cfg['open'] - loss
    cash, ledger, tail = {}, [], []
    # 2026 年已支付部分不再计入，次年结清剩余年度分红。
    balance = cfg['owed']
    mid = cfg['mid']
    for t, s in enumerate(sales, 2027):
        payout = min(balance, max(0, reserve))
        cash[f'{t}-06-15'] = payout/n
        reserve -= payout
        income = s*(m+margin)
        invest = max(s-s0, 0)*(b+capital) + s*cfg['extra'] + (shock if t == 2027 else 0)
        free = income-invest
        reserve += free
        target = min(income*cfg['pay'], max(0, reserve))
        interim = target*mid
        if interim:
            cash[f'{t}-09-15'] = interim/n
        reserve -= interim
        balance = target-interim
        ledger.append([s, income, invest, free, payout+interim, reserve])
        s0 = s
    # 2029年末尚未派发部分已经在留存中。接续期按可分配额计价。
    continuation = 0
    if exposure != 1:
        # 专利切换当年按月份加权，次年起使用完整的新比例。
        assert cliff < 1 and fade == 1
        share = (1+growth[-1])*cliff*exposure
        factor = (7+5*share)/12
        growth = growth[:-1]+[factor-1]
        cliff = share/factor
    for j, step in enumerate(growth, 1):
        new = s0*(1+step*fade)
        e = new*(m+margin)
        reinvest = max(0, new-s0)*(b+capital) + new*cfg['extra']
        continuation += (e-reinvest)/(1+rate)**j
        tail.append([new, e, reinvest, e-reinvest])
        s0 = new
    ratio = min(1-g/(r+dr), 1-cfg['extra']/(m+margin)-g/(1+g)*(b+capital)/(m+margin))
    if freeze:
        ratio = min(ratio, ledger[-1][3]/income)
    assert 0 < ratio <= 1
    # cliff 是过渡期后仍能留存的正常化利润份额，普通企业为 1。
    mature = e*cliff
    residual = mature*(1+g)*ratio/(rate-g)
    operating = continuation+residual/(1+rate)**j
    total = operating+reserve
    end_shares = n
    if grant:
        units, strike, new_shares = grant
        if total*new_shares > units*strike*n:
            total += units*strike
            end_shares += new_shares
    cash[cf.END] = total/end_shares
    return dict(cash=cash, earnings=income, total=total, ledger=ledger,
                tail=tail, mature=mature, ratio=ratio, pe=operating/income,
                terminal_pv=residual/(1+rate)**j, rate=rate)


def run(cfg):
    """独立命令行入口，回代三档价格后恢复其他研究使用的默认日期。"""
    prior = cf.START, cf.END
    cf.START, cf.END = cfg['dates']
    try:
        w = cfg['weights']
        delta = cfg['hit']
        tests = dict(pressure=dict(margin=-delta), funds=dict(capital=.10),
                     joint=dict(margin=-delta, capital=.10, shock=cfg['shock']),
                     cost=dict(dk=.01), cheap=dict(dk=-.015), returns=dict(dr=-.03),
                     nojump=dict(freeze=True), outside=dict(external=True),
                     low=dict(weights=[w[0]+.1,w[1]-.1,w[2],w[3]]),
                     high=dict(weights=[w[0],w[1]-.1,w[2],w[3]+.1]),
                     **cfg.get('tests', {}))
        cf.run(lambda i, **kwargs: build(cfg, i, **kwargs), w, cfg['quote'],
               cfg['cost'], cfg['shares'], tests)
    finally:
        cf.START, cf.END = prior
