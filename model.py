# 特徵、邏輯迴歸（純 Python）、回測
import json, os, math, datetime as dt
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')

FEATS = [  # key, 中文名, 白話
    ('night', '夜盤漲跌%', '台指期夜盤收盤 vs 前一天日盤收盤'),
    ('npos', '夜盤收盤位置', '夜盤收在當段高點附近(+)還是低點附近(−)'),
    ('frn', '外資現貨買賣超', '前一天外資買超(+)／賣超(−)，億元'),
    ('doi', '外資期貨淨單變化', '外資台指期未平倉淨額比前天多(+)／少(−)，口'),
    ('twd', '新台幣', '前一天新台幣升值(+)／貶值(−)%'),
    ('sox', '費城半導體', '美股費半漲跌%'),
    ('tsm', '台積電 ADR', '台積電 ADR 漲跌%'),
]
KEYS = [k for k, _, _ in FEATS]

def last_before(series, k):
    ks = [x for x in series if x < k]
    if len(ks) < 2: return None
    ks.sort(); a, b = series[ks[-2]], series[ks[-1]]
    return (b / a - 1) * 100, ks[-1]

def features(k, prev, prev2, A, US, night=None):
    """k＝要預測的交易日；prev／prev2＝前一、前兩個交易日；night 可直接給即時夜盤 dict"""
    fu = A['fut']; f = {}
    n = night or fu.get(k, {}).get('盤後'); g = fu.get(prev, {}).get('一般')
    if not n or not g: return None
    ref = g['c'] if n.get('mon') == g.get('mon') or 'mon' not in n else n.get('ref', g['c'])
    f['night'] = (n['c'] / ref - 1) * 100
    f['npos'] = ((n['c'] - n['l']) / (n['h'] - n['l']) - 0.5) if n['h'] > n['l'] else 0
    fr = A['foreign'].get(prev); f['frn'] = 0  # 2026-12-26 暫停採用：歷史資料抓錯日期，重抓驗證後再恢復
    oi = A['oi']; f['doi'] = (oi[prev] - oi[prev2]) if prev in oi and prev2 in oi else 0
    t = last_before(US['TWD=X'], k + 'x'); f['twd'] = -t[0] if t else 0   # 美元兌台幣跌＝台幣升
    s = last_before(US['^SOX'], k); f['sox'] = s[0] if s else 0
    s = last_before(US['TSM'], k); f['tsm'] = s[0] if s else 0
    return f

def dataset(A, US):
    days = sorted(k for k in A['taiex'] if k in A['fut'] and '一般' in A['fut'][k])
    rows = []
    for i in range(2, len(days)):
        k, p, p2 = days[i], days[i-1], days[i-2]
        f = features(k, p, p2, A, US)
        if not f: continue
        tx = A['taiex']; g = A['fut'][k]['一般']
        rows.append(dict(day=k, f=f, y_day=1 if tx[k][3] > tx[p][3] else 0,
                         y_intra=1 if g['c'] > g['o'] else 0,
                         chg=(tx[k][3] / tx[p][3] - 1) * 100, intra=g['c'] - g['o'],
                         gap=(g['o'] / A['fut'][p]['一般']['c'] - 1) * 100))
    return rows

def stats(rows):
    m = {k: sum(r['f'][k] for r in rows) / len(rows) for k in KEYS}
    s = {k: (sum((r['f'][k] - m[k]) ** 2 for r in rows) / len(rows)) ** .5 or 1 for k in KEYS}
    return m, s

def fit(rows, y, lam=0.05, it=3000, lr=0.1):
    m, s = stats(rows)
    X = [[(r['f'][k] - m[k]) / s[k] for k in KEYS] for r in rows]; Y = [r[y] for r in rows]
    w = [0.0] * len(KEYS); b = 0.0; n = len(X)
    for _ in range(it):
        gw = [lam * wi for wi in w]; gb = 0
        for x, t in zip(X, Y):
            p = 1 / (1 + math.exp(-(b + sum(a * c for a, c in zip(w, x)))))
            e = (p - t) / n; gb += e
            for j in range(len(w)): gw[j] += e * x[j]
        w = [wi - lr * g for wi, g in zip(w, gw)]; b -= lr * gb
    return dict(w=dict(zip(KEYS, w)), b=b, mean=m, sd=s)

def prob(M, f):
    z = M['b'] + sum(M['w'][k] * (f[k] - M['mean'][k]) / M['sd'][k] for k in KEYS)
    return 1 / (1 + math.exp(-z)), {k: M['w'][k] * (f[k] - M['mean'][k]) / M['sd'][k] for k in KEYS}

def single_hit(rows, y):  # 各線索單獨看方向的命中率
    out = {}
    for k in KEYS:
        rr = [r for r in rows if abs(r['f'][k]) > 1e-9]
        out[k] = (sum((r['f'][k] > 0) == (r[y] == 1) for r in rr) / len(rr), len(rr)) if rr else (None, 0)
    return out

def backtest(rows, y, split=0.7):
    n = int(len(rows) * split); tr, te = rows[:n], rows[n:]
    M = fit(tr, y); hit = sum((prob(M, r['f'])[0] > .5) == (r[y] == 1) for r in te)
    base = max(sum(r[y] for r in te), len(te) - sum(r[y] for r in te))
    conf = [r for r in te if abs(prob(M, r['f'])[0] - .5) > .15]
    hc = sum((prob(M, r['f'])[0] > .5) == (r[y] == 1) for r in conf)
    return dict(n_train=len(tr), n_test=len(te), acc=hit / len(te), base=base / len(te),
                conf_n=len(conf), conf_acc=(hc / len(conf)) if conf else None,
                test_from=te[0]['day'], test_to=te[-1]['day'])

if __name__ == '__main__':
    A = json.load(open(os.path.join(D, 'all.json'))); US = json.load(open(os.path.join(D, 'us.json')))
    rows = dataset(A, US); print('rows', len(rows), rows[0]['day'], rows[-1]['day'])
    for y in ['y_day', 'y_intra']:
        print(y, 'up%', round(sum(r[y] for r in rows) / len(rows), 3))
        print(' single', {k: (round(v[0], 3) if v[0] else None, v[1]) for k, v in single_hit(rows, y).items()})
        print(' bt', backtest(rows, y))
        M = fit(rows, y); print(' w', {k: round(v, 3) for k, v in M['w'].items()})
    import statistics
    g = [(r['f']['night'], r['gap']) for r in rows]
    print('gap corr', round(statistics.correlation([a for a, _ in g], [b for _, b in g]), 3))
