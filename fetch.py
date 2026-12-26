# 抓歷史資料（有快取）：python3 fetch.py 起始YYYYMMDD 結束YYYYMMDD
import sys, os, json, time, csv, io, urllib.request, urllib.parse, datetime as dt
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36'}

def get(url, data=None, enc='utf8'):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None, headers=UA)
    for i in range(3):
        try:
            return urllib.request.urlopen(req, timeout=40).read().decode(enc, 'ignore')
        except Exception as e:
            if getattr(e, 'code', 0) == 403: break  # 對方拒絕就不重試
            time.sleep(3)
    raise RuntimeError(url)

STALE = []
def cache(name, fn, refresh=False):
    p = os.path.join(D, name)
    if os.path.exists(p) and not refresh:
        return json.load(open(p))
    try: v = fn()
    except Exception as e:  # 來源網站暫時抓不到：沿用上次存的，網頁照常更新
        STALE.append(name); print('抓不到，沿用舊資料', name, e)
        return json.load(open(p)) if os.path.exists(p) else {}
    json.dump(v, open(p, 'w'), ensure_ascii=False); time.sleep(1.5); return v

def months(a, b):
    y, m = a.year, a.month
    while (y, m) <= (b.year, b.month):
        yield y, m
        m += 1
        if m == 13: y, m = y + 1, 1

def taiex_month(y, m):  # 加權指數每日 開高低收
    j = json.loads(get(f'https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?date={y}{m:02d}01&response=json'))
    out = {}
    for r in j.get('data', []):
        yy, mm, dd = r[0].split('/'); k = f'{int(yy)+1911}{mm}{dd}'
        out[k] = [float(x.replace(',', '')) for x in r[1:5]]
    return out

def fut_month(y, m):  # 台指期近月 一般／盤後
    e = min(dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1), dt.date.today()); last = e.day
    t = get('https://www.taifex.com.tw/cht/3/futDataDown', {'down_type': 1, 'commodity_id': 'TX',
            'queryStartDate': f'{y}/{m:02d}/01', 'queryEndDate': f'{y}/{m:02d}/{last}'}, 'big5')
    out = {}
    for r in csv.reader(io.StringIO(t)):
        if len(r) < 18 or r[1] != 'TX' or '/' in r[2]: continue
        k = r[0].replace('/', ''); ses = r[17].strip(); mon = r[2].strip()
        try: o, h, l, c = [float(x) for x in r[3:7]]
        except ValueError: continue
        vol = float(r[9] or 0)
        d = out.setdefault(k, {}).setdefault(ses, {})
        if vol > d.get('vol', -1):  # 取成交量最大的月份＝近月
            d.update(o=o, h=h, l=l, c=c, vol=vol, mon=mon)
    return out

def oi_month(y, m):  # 外資台指期未平倉淨額
    e = min(dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1), dt.date.today()); last = e.day
    t = get('https://www.taifex.com.tw/cht/3/futContractsDateDown', {'queryStartDate': f'{y}/{m:02d}/01',
            'queryEndDate': f'{y}/{m:02d}/{last}', 'commodityId': 'TXF'}, 'big5')
    out = {}
    for r in csv.reader(io.StringIO(t)):
        if len(r) > 13 and r[2] == '外資及陸資' and r[1] == '臺股期貨':
            out[r[0].replace('/', '')] = int(r[13])
    return out

def foreign_day(k):  # 外資現貨買賣超（億元）
    j = json.loads(get(f'https://www.twse.com.tw/rwd/zh/fund/BFI82U?dayDate={k}&type=day&response=json'))
    for r in j.get('data', []):
        if r[0].startswith('外資及陸資'):
            return round(int(r[3].replace(',', '')) / 1e8, 2)
    return None

def yahoo(sym, rng='2y'):
    j = json.loads(get(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range={rng}&interval=1d'))
    r = j['chart']['result'][0]; out = {}
    tz = r['meta'].get('gmtoffset', 0)
    for t, c in zip(r['timestamp'], r['indicators']['quote'][0]['close']):
        if c is None: continue
        out[dt.datetime.utcfromtimestamp(t + tz).strftime('%Y%m%d')] = c
    return out

def main(a, b, refresh_recent=True):
    a = dt.datetime.strptime(a, '%Y%m%d').date(); b = dt.datetime.strptime(b, '%Y%m%d').date()
    today = dt.date.today(); ym_now = (today.year, today.month)
    tx, fu, oi = {}, {}, {}
    for y, m in months(a, b):
        rf = refresh_recent and dt.date(y + (m == 12), m % 12 + 1, 1) > today - dt.timedelta(days=40)
        tx.update(cache(f'taiex_{y}{m:02d}.json', lambda: taiex_month(y, m), rf))
        fu.update(cache(f'fut_{y}{m:02d}.json', lambda: fut_month(y, m), rf))
        oi.update(cache(f'oi_{y}{m:02d}.json', lambda: oi_month(y, m), rf))
    fp = os.path.join(D, 'foreign.json'); fr = json.load(open(fp)) if os.path.exists(fp) else {}
    for k in sorted(tx):
        if k not in fr or fr[k] is None:
            try: fr[k] = foreign_day(k)
            except Exception: fr[k] = None
            json.dump(fr, open(fp, 'w')); time.sleep(2.2)
    us = {s: yahoo(s) for s in ['^SOX', '^IXIC', 'TSM', 'TWD=X']}
    json.dump(us, open(os.path.join(D, 'us.json'), 'w'))
    json.dump({'taiex': tx, 'fut': fu, 'oi': oi, 'foreign': fr}, open(os.path.join(D, 'all.json'), 'w'), ensure_ascii=False)
    print('taiex', len(tx), 'fut', len(fu), 'oi', len(oi), 'foreign', sum(v is not None for v in fr.values()), {s: len(v) for s, v in us.items()})

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
