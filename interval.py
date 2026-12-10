# 加權指數開盤點數＋80% 區間：雙輸出單層網路（μ、lnσ），高斯負對數概似（論文 3.5 節）
import math, statistics as st
K = ['nret', 'nrng', 'basis', 'nas', 'nvol']
Z80 = 1.2816

def lastret(s, k):
    ks = sorted(x for x in s if x < k)
    return (s[ks[-1]] / s[ks[-2]] - 1) * 100 if len(ks) >= 2 else 0

def feats(k, prev, A, US, N=None):
    """k＝要預測的日子；N＝即時夜盤 dict(o,h,l,c,vol,ref)，沒給就用歷史資料"""
    fu = A['fut']; tx = A['taiex']; G = fu.get(prev, {}).get('一般')
    if not G or prev not in tx: return None
    if N is None:
        N = fu.get(k, {}).get('盤後')
        if not N or N.get('mon') != G.get('mon'): return None
        ref = G['c']
    else:
        ref = N['ref']
    nd = sorted(x for x in fu if x < k and '盤後' in fu[x])[-20:]
    vols = [fu[x]['盤後']['vol'] for x in nd]
    if not vols or not N.get('vol'): return None
    return dict(nret=(N['c'] / ref - 1) * 100, nrng=(N['h'] - N['l']) / ref * 100,
                basis=(G['c'] / tx[prev][3] - 1) * 100, nas=lastret(US['^IXIC'], k),
                nvol=math.log(N['vol'] / st.mean(vols)))

def rows_all(A, US):
    tx = A['taiex']; d = sorted(k for k in tx if k in A['fut'])
    out = []
    for i in range(21, len(d)):
        k, p = d[i], d[i - 1]
        f = feats(k, p, A, US)
        if f: out.append(dict(day=k, f=f, y=(tx[k][0] / tx[p][3] - 1) * 100))
    return out

def fit(tr, it=1500, lr=0.05, lam=0.01):
    m = {k: st.mean(r['f'][k] for r in tr) for k in K}
    s = {k: (st.pstdev([r['f'][k] for r in tr]) or 1) for k in K}
    X = [[(r['f'][k] - m[k]) / s[k] for k in K] for r in tr]; Y = [r['y'] for r in tr]; n = len(X); D = len(K)
    w = [0] * D; b = st.mean(Y); v = [0] * D; c = math.log(st.pstdev(Y))
    for _ in range(it):
        gw = [lam * a for a in w]; gv = [lam * a for a in v]; gb = gc = 0
        for x, y in zip(X, Y):
            mu = b + sum(a * q for a, q in zip(w, x)); ls = max(-4, min(3, c + sum(a * q for a, q in zip(v, x))))
            s2 = math.exp(2 * ls); e = (mu - y) / s2 / n; es = (1 - (y - mu) ** 2 / s2) / n
            gb += e; gc += es
            for j in range(D): gw[j] += e * x[j]; gv[j] += es * x[j]
        w = [a - lr * g for a, g in zip(w, gw)]; b -= lr * gb; v = [a - lr * g for a, g in zip(v, gv)]; c -= lr * gc
    def pred(f):
        x = [(f[k] - m[k]) / s[k] for k in K]
        return b + sum(a * q for a, q in zip(w, x)), math.exp(max(-4, min(3, c + sum(a * q for a, q in zip(v, x)))))
    sig = sorted(pred(r['f'])[1] for r in tr)
    return pred, (sig[len(sig) // 3], sig[2 * len(sig) // 3])

def forecast(A, US, tg, prev, N):
    tr = rows_all(A, US); f = feats(tg, prev, A, US, N)
    if not f or len(tr) < 60: return None
    pred, (t1, t2) = fit(tr); mu, sg = pred(f); pc = A['taiex'][prev][3]
    lvl = '平靜' if sg < t1 else ('一般' if sg < t2 else '震盪')
    return dict(mu=pc * (1 + mu / 100), lo=pc * (1 + (mu - Z80 * sg) / 100), hi=pc * (1 + (mu + Z80 * sg) / 100),
                pct=mu, lvl=lvl, half=pc * Z80 * sg / 100, n=len(tr))
