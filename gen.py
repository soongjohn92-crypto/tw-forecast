# 每天跑：更新資料 → 重新回歸 → 算今天的預估 → 寫 HTML
# python3 gen.py [輸出路徑]
import sys, os, json, datetime as dt, urllib.request, html, re
import fetch, model, interval, closed_days
D = model.D
OUT = sys.argv[1] if len(sys.argv) > 1 else '/mnt/c/Users/User/Desktop/台股開盤預估(本機備份).html'
now = dt.datetime.utcnow() + dt.timedelta(hours=8)
today = now.date()

# 1. 更新資料（最近 40 天內的月份會重抓）
fetch.main('20250601', today.strftime('%Y%m%d'))
A = json.load(open(os.path.join(D, 'all.json'))); US = json.load(open(os.path.join(D, 'us.json')))

# 2. 即時夜盤（期交所行情）
def live_night():
    req = urllib.request.Request('https://mis.taifex.com.tw/futures/api/getQuoteList',
        data=json.dumps({"MarketType": "1", "SymbolType": "F", "KindID": "1", "CID": "TXF", "ExpireMonth": "",
                         "RowSize": "全部", "PageNo": "", "SortColumn": "", "AscDesc": "A"}).encode(),
        headers={'Content-Type': 'application/json', **fetch.UA})
    q = json.load(urllib.request.urlopen(req, timeout=30))['RtData']['QuoteList']
    q = [x for x in q if x.get('CLastPrice') and 'TXF' in x.get('SymbolID', '') and x['SymbolID'].endswith('-M')]
    x = max(q, key=lambda r: float(r.get('CTotalVolume') or 0))
    f = lambda k: float(x[k])
    return dict(o=f('COpenPrice'), h=f('CHighPrice'), l=f('CLowPrice'), c=f('CLastPrice'), ref=f('CRefPrice'),
                vol=f('CTotalVolume'), name=x['DispCName'], time=x.get('CTime', ''), date=x.get('CDate', ''))

days = sorted(k for k in A['taiex'])
tk = today.strftime('%Y%m%d')
# 要預測的交易日：今天是交易日且 13:30 前 → 今天；否則 → 下一個交易日（跳過週末和國定假日）
if now.hour * 60 + now.minute < 13 * 60 + 30 and closed_days.is_open(today):
    target = today
else:
    target = closed_days.next_open(today)
tg = target.strftime('%Y%m%d')
NP = os.path.join(D, 'night_last.json')
past = [k for k in days if k < tg]; prev, prev2 = past[-1], past[-2]
try:
    N = live_night(); night_ok = True
    json.dump(dict(N, sess=str(closed_days.last_session(now))), open(NP, 'w'), ensure_ascii=False)
except Exception as e:
    # 期交所抓不到：同一場夜盤有存過就沿用；只有收盤前後那筆（04:40 以後）才算進預測紀錄
    N = json.load(open(NP)) if os.path.exists(NP) else None
    if N and N.pop('sess') != str(closed_days.last_session(now)): N = None
    if N: N['stale'] = True
    night_ok = bool(N) and '0440' <= N['time'][:4] <= '0500'
night = dict(N, mon=None) if N else None
if night: night.pop('mon')
F = model.features(tg, prev, prev2, A, US, night=dict(night, ref=night['ref']) if night else None)
if F and night: F['night'] = (night['c'] / night['ref'] - 1) * 100   # 即時用期交所參考價

# 2b. 加權指數開盤點數＋80% 區間（雙輸出單層網路）
try:
    IV = interval.forecast(A, US, tg, prev, N) if N else None
except Exception:
    IV = None

# 3. 回歸（全部歷史重新算權重）＋回測
rows = model.dataset(A, US)
RES = {}
for y in ['y_day', 'y_intra']:
    M = model.fit(rows, y); bt = model.backtest(rows, y); sh = model.single_hit(rows, y)
    p, contrib = model.prob(M, F) if F else (None, {})
    RES[y] = dict(M=M, bt=bt, sh=sh, p=p, c=contrib)

# 4. 預測紀錄（自己存、之後對答案）
LP = os.path.join(D, 'log.json'); LOG = json.load(open(LP)) if os.path.exists(LP) else {}
if F and night_ok:
    ent = LOG.get(tg, {})
    if not ent.get('locked'):
        ent.update(p_day=RES['y_day']['p'], p_intra=RES['y_intra']['p'], night=F['night'],
                   made=now.strftime('%m/%d %H:%M'))
        if IV: ent.update(o_mu=IV['mu'], o_lo=IV['lo'], o_hi=IV['hi'])
        if now.hour >= 5 and now.hour < 9 and tg == tk: ent['locked'] = True   # 早上這版當正式預測
        LOG[tg] = ent
for k, e in LOG.items():
    if k in A['taiex'] and 'act_day' not in e:
        pk = [d for d in days if d < k]
        if pk:
            e['act_day'] = A['taiex'][k][3] > A['taiex'][pk[-1]][3]
            e['act_open'] = A['taiex'][k][0]
            e['chg'] = (A['taiex'][k][3] / A['taiex'][pk[-1]][3] - 1) * 100
            g = A['fut'].get(k, {}).get('一般')
            if g: e['act_intra'] = g['c'] > g['o']
json.dump(LOG, open(LP, 'w'), ensure_ascii=False, indent=1)

# 4b. 逐日回測（2025/12/22 起，每天只用那天以前的資料算權重；結果快取，過去的日子不用重算）
WP = os.path.join(D, 'wf.json'); WF = json.load(open(WP)) if os.path.exists(WP) else {}
for r in rows:
    if r['day'] < '20251222' or r['day'] in WF: continue
    tr = [x for x in rows if x['day'] < r['day']]
    WF[r['day']] = dict(night=r['f']['night'], pd=model.prob(model.fit(tr, 'y_day', it=1500), r['f'])[0],
                        pi=model.prob(model.fit(tr, 'y_intra', it=1500), r['f'])[0],
                        yd=r['y_day'], yi=r['y_intra'], chg=r['chg'], intra=r['intra'])
json.dump(WF, open(WP, 'w'), indent=1)
WIN = 233  # 只顯示最近 233 個交易日（與論文回測天數相同）；每多一天就去掉最舊一天，網頁不會越拉越長
wk = sorted(WF)[-WIN:]; n = len(wk)
hd = sum((WF[k]['pd'] > .5) == (WF[k]['yd'] == 1) for k in wk); hi = sum((WF[k]['pi'] > .5) == (WF[k]['yi'] == 1) for k in wk)
cf = [k for k in wk if abs(WF[k]['pd'] - .5) > .15]; hc = sum((WF[k]['pd'] > .5) == (WF[k]['yd'] == 1) for k in cf)
dn = sum(1 - WF[k]['yd'] for k in wk); base = max(dn, n - dn)
mk = lambda p, y: '⭕' if (p > .5) == (y == 1) else '❌'
wrows = ''.join(f'<tr><td>{int(k[4:6])}/{int(k[6:])}</td><td class="num">{WF[k]["night"]:+.2f}%</td><td class="num">{WF[k]["pd"]*100:.0f}%</td>'
                f'<td class="num">{WF[k]["chg"]:+.2f}%</td><td>{mk(WF[k]["pd"], WF[k]["yd"])}</td><td class="num">{WF[k]["pi"]*100:.0f}%</td>'
                f'<td class="num">{WF[k]["intra"]:+,.0f} 點</td><td>{mk(WF[k]["pi"], WF[k]["yi"])}</td></tr>' for k in reversed(wk))
wsum = (f'<table><tr><th>項目</th><th>命中</th><th>命中率</th><th>比較基準</th></tr>'
        f'<tr><td><b>全天方向</b></td><td class="num">{hd}／{n}</td><td class="num"><b>{hd/n*100:.0f}%</b></td><td>這段期間 {dn} 天收黑，一律猜{"跌" if dn >= n - dn else "漲"}是 {base/n*100:.0f}%</td></tr>'
        f'<tr><td>全天，模型很有把握的日子（機率 ≥65% 或 ≤35%）</td><td class="num">{hc}／{len(cf)}</td><td class="num"><b>{(hc/len(cf)*100 if cf else 0):.0f}%</b></td><td>—</td></tr>'
        f'<tr><td>盤中走高或走低</td><td class="num">{hi}／{n}</td><td class="num"><b>{hi/n*100:.0f}%</b></td><td>接近或低於 50%＝猜不準</td></tr></table>')

mon = {}
for k in wk: mon.setdefault(k[:6], []).append(k)
def hr(ks, p, y):
    if not ks: return '—'
    h = sum((WF[k][p] > .5) == (WF[k][y] == 1) for k in ks); return f'<b>{h/len(ks)*100:.0f}%</b>（{h}／{len(ks)}）'
msum = '<table><tr><th>月份</th><th>交易日</th><th>全天命中</th><th>有把握的日子命中</th><th>盤中命中</th></tr>' + ''.join(
    f'<tr><td>{int(m[4:])} 月</td><td class="num">{len(v)}</td><td class="num">{hr(v, "pd", "yd")}</td>'
    f'<td class="num">{hr([k for k in v if abs(WF[k]["pd"] - .5) > .15], "pd", "yd")}</td><td class="num">{hr(v, "pi", "yi")}</td></tr>'
    for m, v in sorted(mon.items())) + '</table>'

# 依夜盤漲跌幅分組（不分漲跌，看絕對值）
NB = [(1.5, '1.5% 以上', '大漲或大跌'), (0.5, '0.5%～1.5%', '中等'), (0, '0.5% 以下', '平平')]
def nb(x):
    for i, (t, _, _) in enumerate(NB):
        if abs(x) >= t: return i
nh = {i: [] for i in range(len(NB))}
for k in wk: nh[nb(WF[k]['night'])].append((WF[k]['pd'] > .5) == (WF[k]['yd'] == 1))
nrows = ''.join(f'<tr><td>{NB[i][1]}</td><td>{NB[i][2]}</td><td class="num">{len(nh[i])}</td><td class="num"><b>{sum(nh[i])/len(nh[i])*100:.0f}%</b>（{sum(nh[i])}／{len(nh[i])}）</td></tr>' for i in range(len(NB)) if nh[i])
nnote = ('<p class="note"><b>夜盤「平平」是什麼意思？</b>指夜盤收盤跟前一天日盤收盤比，漲跌不到 0.5%（約 190 點以內）；這裡看的是<b>漲跌幅</b>，不是震幅（最高減最低）。<br>'
         '下表是依夜盤漲跌幅分組的全天命中率：</p><table><tr><th>夜盤漲跌幅（不分漲跌）</th><th>白話</th><th>天數</th><th>全天命中率</th></tr>' + nrows + '</table>'
         '<p class="note"><b>怎麼看：</b>夜盤大漲或大跌（1.5% 以上）的日子最準，因為夜盤已經把美股和國際消息反映進去，隔天大多順著走；'
         '夜盤平平的日子命中率明顯較低（約六成），因為方向比較容易被白天盤中的新消息（例如台積電、外資當天買賣）改變。'
         '<b>要判斷今天可不可信，看上面「今天可信度」最直接</b>，夜盤平不平只是輔助。</p>')
# 5. HTML
import statistics
gap_corr = statistics.correlation([r['f']['night'] for r in rows], [r['gap'] for r in rows])
def esc(s): return html.escape(str(s))
def fmt(k, v):
    return {'night': f'{v:+.2f}%', 'npos': f'{v+0.5:.0%} 位置', 'frn': f'{v:+,.0f} 億', 'doi': f'{v:+,.0f} 口',
            'twd': f'{v:+.2f}%', 'sox': f'{v:+.2f}%', 'tsm': f'{v:+.2f}%'}[k]
def verdict(p, up='走高', dn='走低'):  # 全天＝跟前一個交易日收盤比，用收漲／收跌；盤中＝跟開盤比，用走高／走低
    if p is None: return ('資料不足', '#888')
    if p >= .65: return (f'偏多（{up}機率較高）', '#c0392b')
    if p >= .55: return ('略偏多', '#e67e22')
    if p > .45: return ('沒有明顯方向', '#7f8c8d')
    if p > .35: return ('略偏空', '#16a085')
    return (f'偏空（{dn}機率較高）', '#1e8449')
wd = '一二三四五六日'
title_day = f'{target.month}/{target.day}（{wd[target.weekday()]}）'
gap_pts = (F['night'] / 100 * A['taiex'][prev][3]) if F else None

# 可信度提醒：依逐日回測，把機率離 50% 的距離分組算命中率
BK = [(.30, '很極端（80% 以上或 20% 以下）', '最可信'), (.15, '65%～80% 或 20%～35%', '可以參考'),
      (.05, '55%～65% 或 35%～45%', '參考就好，天數少'), (0, '45%～55%', '當作沒有預測')]
def bucket(p):
    d = abs(p - .5)
    for i, (t, _, _) in enumerate(BK):
        if d >= t: return i
bh = {i: [] for i in range(len(BK))}
for k in wk: bh[bucket(WF[k]['pd'])].append((WF[k]['pd'] > .5) == (WF[k]['yd'] == 1))
brate = {i: (sum(v) / len(v) * 100 if v else None, len(v)) for i, v in bh.items()}
guide = ('<div class="rel how"><b>ⓘ 怎麼看</b><br>'
         '① <b>開盤點數</b>：加權開盤平均只反映夜盤漲跌的約四成（09:00 很多股票還沒成交，仍用前一天收盤價算），<b>不要用「夜盤漲多少就開多少」估</b>；夜盤漲的日子，約 88% 盤中最高價會摸到夜盤換算價。<br>'
         '② <b>上漲機率</b>：先看離 50% 多遠，越極端越可信，<b>45%～55% 當作沒有預測</b>：<br>'
         + ''.join(f'　・{BK[i][1]}：過去 {brate[i][1]} 天命中 {brate[i][0]:.0f}%（{BK[i][2]}）<br>' for i in range(len(BK)) if brate[i][0] is not None)
         + '③ <b>盤中</b>（收盤比開盤）歷來猜不準，盤中走勢請參考 <a href="news.html">消息速報</a>。</div>')
cards = ''; btnote = ''
for y, name, desc in [('y_day', '全天', '當天收盤會比前一個交易日收盤高還是低'), ('y_intra', '盤中', '開盤之後一路走高還是走低（收盤 vs 開盤）')]:
    R = RES[y]; v, col = verdict(R['p'], *(('收漲', '收跌') if y == 'y_day' else ())); bt = R['bt']
    rel = '<div class="rel">盤中這一項歷來猜不準，盤中走勢建議看 <a href="news.html"><b>消息速報</b></a> 的 Claude 解讀和全天波動範圍</div>'
    if y == 'y_day' and R['p'] is not None:
        bi = bucket(R['p']); rr, rn = brate[bi]
        rel = f'<div class="rel">今天可信度：<b>{BK[bi][2]}</b>（過去機率落在 {BK[bi][1]} 的 {rn} 天，命中 {rr:.0f}%）</div>' if rr is not None else ''
    pct = f"{R['p']*100:.0f}%" if R['p'] is not None else '—'
    cards += f'''<div class="card"><div class="lab">{name}：{desc}</div>
<div class="big" style="color:{col}"><span>上漲機率 </span>{pct}</div><div class="vd" style="background:{col}">{v}</div>
{rel}</div>'''
    btnote += (f'{name}：{bt["test_from"][4:6]}/{bt["test_from"][6:]}–{bt["test_to"][4:6]}/{bt["test_to"][6:]} 共 {bt["n_test"]} 天，命中 <b>{bt["acc"]*100:.0f}%</b>（亂猜或一律猜多約 {bt["base"]*100:.0f}%）；'
               f'機率離 50% 超過 15 個百分點的 {bt["conf_n"]} 天，命中 <b>{(bt["conf_acc"] or 0)*100:.0f}%</b><br>')

trs = ''
for k, nm, ds in model.FEATS:
    v = F[k] if F else None
    c1 = RES['y_day']['c'].get(k, 0); c2 = RES['y_intra']['c'].get(k, 0)
    w1 = RES['y_day']['M']['w'][k]; h1 = RES['y_day']['sh'][k][0]
    bar = lambda c: f'<div class="bar"><i style="{"left:50%" if c>=0 else f"right:50%"};width:{min(abs(c),1.5)/1.5*50:.0f}%;background:{"#c0392b" if c>=0 else "#1e8449"}"></i></div>'
    trs += f'<tr><td><b>{nm}</b><br><small>{ds}</small></td><td class="num">{fmt(k, v) if v is not None else "—"}</td><td>{bar(c1)}</td><td>{bar(c2)}</td><td class="num">{w1:+.2f}</td><td class="num">{(h1 or 0)*100:.0f}%</td></tr>'

lg = ''
for k in [k for k in sorted(LOG, reverse=True) if closed_days.is_open(dt.datetime.strptime(k, '%Y%m%d').date())][:15]:
    e = LOG[k]; ok = lambda p, a: '' if a is None or p is None else ('⭕' if (p > .5) == a else '❌')
    lg += (f'<tr><td>{k[4:6]}/{k[6:]}</td><td class="num">{e.get("p_day", 0)*100:.0f}%</td><td>{ok(e.get("p_day"), e.get("act_day"))}</td>'
           f'<td class="num">{e.get("p_intra", 0)*100:.0f}%</td><td>{ok(e.get("p_intra"), e.get("act_intra"))}</td>'
           f'<td class="num">{(format(e["o_mu"], ",.0f") + "<br><small>" + format(e["o_lo"], ",.0f") + "～" + format(e["o_hi"], ",.0f") + "</small>") if "o_mu" in e else "—"}</td>'
           f'<td class="num">{(format(e["act_open"], ",.0f") + (" ⭕" if e["o_lo"] <= e["act_open"] <= e["o_hi"] else " ❌")) if ("act_open" in e and "o_mu" in e) else ("—" if "o_mu" not in e else "尚未開盤")}</td>'
           f'<td class="num">{(format(e["chg"], "+.2f") + "%" if "chg" in e else "尚未收盤")}</td><td><small>{e.get("made","")}{" 正式" if e.get("locked") else ""}</small></td></tr>')
done = [e for e in LOG.values() if 'act_day' in e and e.get('locked')]
iv_done = [e for e in LOG.values() if 'act_open' in e and 'o_mu' in e and e.get('locked')]
iv_hit = (f'；加權開盤區間已對答案 {len(iv_done)} 天，落在區間內 {sum(e["o_lo"] <= e["act_open"] <= e["o_hi"] for e in iv_done)} 天（目標約 80%）' if iv_done else '')
live_hit = (f'正式預測已對答案 {len(done)} 天，全天命中 {sum((e["p_day"]>.5)==e["act_day"] for e in done)} 天'
            if done else '還沒有對過答案的正式預測（每天早上 5:00–9:00 跑的那版算正式）')

ninfo = (f'{esc(N["name"])} 夜盤：開 {N["o"]:,.0f}　高 {N["h"]:,.0f}　低 {N["l"]:,.0f}　現 {N["c"]:,.0f}　'
         f'（參考價 {N["ref"]:,.0f}，{N["c"]-N["ref"]:+,.0f} 點）　量 {N["vol"]:,.0f} 口　資料時間 {N["time"][:2]}:{N["time"][2:4]}'
         + ('（期交所網站暫時抓不到，沿用這一場最後存到的資料）' if N.get('stale') else '')
         if N else '期交所網站暫時抓不到夜盤資料，恢復後會自動更新')
LVL = {'平靜': '#1e8449', '一般': '#b9770e', '震盪': '#c0392b'}
iv_html = (f'<div class="lab">加權指數開盤預估</div><div class="big2">{IV["mu"]:,.0f}<span> 點（{IV["mu"]-A["taiex"][prev][3]:+,.0f}）</span></div>'
           f'<div>80% 可能區間 <b>{IV["lo"]:,.0f}～{IV["hi"]:,.0f}</b></div><div>不確定度：<b style="color:{LVL[IV["lvl"]]}">{IV["lvl"]}</b></div>'
           f'<div class="rel"><b>比的是：09:00 開盤 和 前一個交易日收盤</b>，括號是差幾點，{"這次估開低" if IV["mu"] < A["taiex"][prev][3] else "這次估開高"}<br>'
           '<b>不確定度分三級</b>（看夜盤震幅和成交量）：<br>'
           '・<b style="color:#1e8449">平靜</b>：好猜，誤差範圍約 ±160 點<br>・<b style="color:#b9770e">一般</b>：約 ±250 點<br>・<b style="color:#c0392b">震盪</b>：難猜，約 ±510 點<br>'
           '（過去 233 天的平均，實際開盤約 8 成落在區間內）</div>'
           if IV else '加權開盤預估：期交所網站暫時抓不到夜盤資料，暫無')
iv_detail = (f'雙輸出單層網路：一個估開盤點數、一個估今天多難猜（夜盤震幅大、量大 → 區間放寬）；論文回測 233 天，實際開盤落在 80% 區間內 82%；今天區間 ±{IV["half"]:,.0f} 點' if IV else '')
night_note = '<p class="warn">⚠ 目前是夜盤時段（交易日 15:00～隔天 05:00），數字會隨夜盤約每 15 分鐘變動，僅供參考，正式預測以早上 05:30 後為準</p>'
# 只有夜盤時段才顯示：交易日 15:00 起到隔天 05:00（假日前一晚照開，假日當晚休市）
sd = (now - dt.timedelta(hours=5)).date()
in_night = closed_days.is_open(sd) and (now.hour >= 15 or now.hour < 5)
if not in_night:
    nxt = '今天 15:00' if closed_days.is_open(sd) else closed_days.md(closed_days.next_open(sd)) + ' 15:00'
    night_note = (f'<p class="warn">ⓘ 目前不是夜盤時段，夜盤時間是交易日 15:00～隔天 05:00，'
                  f'預測用的夜盤、外資、美股資料都不會變，所以網頁每 15 分鐘重整只會更新時間，數字會維持不變，'
                  f'下次夜盤 {nxt} 開始，隔天 05:30 出下一個交易日的正式預估</p>')
closed_box = closed_days.closed_html(now)

# 提示文字改由瀏覽器在打開當下依臺北時間判斷（雲端寫入的版本只當沒有 JavaScript 時的備用）
sess_js = """<script>
(function(){
  function upd(){
    var h = new Date(Date.now() + 8*3600*1000).getUTCHours(), s = new Date(Date.now() + 3*3600*1000), op = !MK.why(s, MK.tw);
    var night = op && (h >= 15 || h < 5);
    var el = document.getElementById('sessnote'); if (!el) return;
    if (night) {
      el.innerHTML = '<p class="warn">⚠ 目前是夜盤時段（交易日 15:00～隔天 05:00），數字會隨夜盤約每 15 分鐘變動，僅供參考，正式預測以早上 05:30 後為準</p>';
    } else {
      var nxt = op ? '今天 15:00' : MK.md(MK.next(s, MK.tw)) + ' 15:00';
      el.innerHTML = '<p class="warn">ⓘ 目前不是夜盤時段，夜盤時間是交易日 15:00～隔天 05:00，預測用的夜盤、外資、美股資料都不會變，所以網頁每 15 分鐘重整只會更新時間，數字會維持不變，下次夜盤 ' + nxt + ' 開始，隔天 05:30 出下一個交易日的正式預估</p>';
    }
  }
  upd(); setInterval(upd, 60000);
})();
</script>"""

page = f'''<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>台股開盤預估</title><style>
body{{font-family:"標楷體","DFKai-SB","BiauKai",serif;max-width:980px;margin:20px auto;padding:0 14px;color:#222;background:#fafaf7}}
h1{{font-size:28px;margin:6px 0}} h2{{font-size:21px;border-left:6px solid #2c3e50;padding-left:8px;margin-top:28px}}
.sub{{color:#555}} .row{{display:flex;gap:14px;flex-wrap:wrap}} .card{{flex:1;min-width:280px;background:#fff;border:1px solid #ddd;border-radius:10px;padding:14px}}
.lab{{font-weight:bold}} .big{{font-size:46px;font-weight:bold;margin:6px 0}} .big span{{font-size:16px;color:#555}}
.vd{{display:inline-block;color:#fff;padding:3px 10px;border-radius:6px}} .bt{{font-size:14px;color:#444;margin-top:10px;line-height:1.6}}
table{{border-collapse:collapse;width:100%;background:#fff}} td,th{{border:1px solid #ddd;padding:6px 8px;vertical-align:middle}} th{{background:#eef2f5}}
.num{{text-align:right;white-space:nowrap}} small{{color:#666}}
.bar{{position:relative;height:14px;background:#f0f0f0;min-width:110px}} .bar i{{position:absolute;top:0;height:14px}} .bar:after{{content:"";position:absolute;left:50%;top:-2px;height:18px;border-left:1px solid #333}}
.rt .l{{display:none}}
@media (max-width:700px){{
body{{margin:10px auto;padding:0 10px}} h1{{font-size:24px}} h2{{font-size:19px}}
.card{{min-width:0;flex-basis:100%}} .big{{font-size:40px}} .gap{{font-size:17px}}
table.rt,.rt tbody,.rt tr,.rt td{{display:block;width:auto}} table.rt{{background:none}}
.rt tr:first-child{{display:none}}
.rt tr{{background:#fff;border:1px solid #ddd;border-radius:10px;margin:0 0 10px;padding:4px 12px}}
.rt td{{border:none;border-bottom:1px dashed #e3e3e3;padding:6px 0;display:flex;justify-content:space-between;align-items:center;gap:12px;text-align:right;white-space:normal}}
.rt td:last-child{{border-bottom:none}}
.rt td>.l{{display:block;flex:none;max-width:48%;text-align:left;font-weight:bold;color:#444}}
.rt td>.v{{min-width:0}} .rt td .bar{{min-width:120px}}
.rt td:first-child{{display:block;text-align:left;font-size:17px;border-bottom:1px solid #ddd}} .rt td:first-child>.l{{display:none}}
.tabs a{{padding:6px 1px!important;font-size:13px;flex:1;text-align:center;white-space:nowrap;letter-spacing:-0.5px}} .tabs{{gap:2px!important;flex-wrap:nowrap!important}} .big2{{font-size:34px}} .how{{font-size:15px}}
table.tight{{font-size:12px}} .tight td,.tight th{{padding:4px 2px}} .tight th{{font-weight:normal}}
}}
.tabs{{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 4px;border-bottom:2px solid #2c3e50}} .tabs a{{padding:6px 16px;border:1px solid #2c3e50;border-bottom:none;border-radius:8px 8px 0 0;color:#2c3e50;text-decoration:none;font-weight:bold;cursor:pointer;background:#fff}} .tabs a.on{{background:#2c3e50;color:#fff}}
.big2{{font-size:40px;font-weight:bold;margin:6px 0;color:#1f3a5f}} .big2 span{{font-size:16px;color:#555;font-weight:normal}}
.how{{margin-top:14px}} .row .card{{min-width:240px}}
.gap{{font-size:20px;background:#fff;border:1px solid #ddd;border-radius:10px;padding:12px}} .warn{{color:#b9770e}} .rel{{margin-top:10px;background:#fff8e1;border-left:5px solid #f0a500;padding:6px 10px;font-size:15px;line-height:1.7}} .note{{font-size:14px;color:#555;line-height:1.7}}
</style></head><body>
<h1>台股預估：{title_day}</h1>
<div class="sub">更新時間 {now:%Y/%m/%d %H:%M}　｜　前一交易日 {prev[4:6]}/{prev[6:]} 加權收盤 {A["taiex"][prev][3]:,.2f}</div>
{closed_box}
<div id="sessnote">{night_note}</div>
<div class="tabs"><a data-t="t1">開盤預估</a><a data-t="t2">線索分數</a><a href="news.html">消息速報</a><a data-t="t3">預測紀錄</a><a data-t="t4">逐日回測</a></div>
<div class="tp" id="p-t1">
<div class="row"><div class="card">{iv_html}</div>{cards}</div>
{guide}
</div>
<div class="tp" id="p-t2">
<h2>夜盤與開盤細節</h2>
<div class="gap">{ninfo}<br><small>{iv_detail}</small>
<div style="margin-top:8px">台指期日盤開盤約 <b>{(f"{gap_pts:+,.0f} 點（{F['night']:+.2f}%）" if gap_pts is not None else "—")}</b>
<small>（期貨幾乎照夜盤開：夜盤漲跌和台指期開盤跳空的相關係數 {gap_corr:.2f}）</small></div></div>
<h2>各線索今天的分數</h2>
<table><tr><th>線索</th><th>今天數值</th><th>對「全天」的推力</th><th>對「盤中」的推力</th><th>全天權重</th><th>單獨命中</th></tr>{trs}</table>
<p class="note">推力：紅色往右＝推向上漲，綠色往左＝推向下跌，長度＝這個線索今天的影響力（＝權重 ×〔今天數值跟平常差多少〕）。<br>
權重：用 {rows[0]["day"][:4]}/{rows[0]["day"][4:6]} 到 {rows[-1]["day"][:4]}/{rows[-1]["day"][4:6]} 共 {len(rows)} 個交易日做邏輯迴歸，每次更新都用全部資料重算，資料越多越可靠。<br>
單獨命中：只看這一個線索的正負號猜全天漲跌，過去猜對的比例（50% 就等於沒用）。</p>
</div>
<div class="tp" id="p-t3">
<h2>預測紀錄（對答案）</h2>
<p class="note">{live_hit}{iv_hit}</p>
<table><tr><th>日期</th><th>全天上漲機率</th><th>對錯</th><th>盤中走高機率</th><th>對錯</th><th>加權開盤預估<br><small>80% 區間</small></th><th>加權實際開盤<br><small>⭕＝落在區間內</small></th><th>加權實際漲跌</th><th>預測時間</th></tr>{lg}</table>
</div>
<div class="tp" id="p-t4">
<h2>逐日回測（{int(wk[0][4:6])}/{int(wk[0][6:])} 起，共 {n} 個交易日）</h2>
<p class="note">每一天都只用那天以前的資料算權重，等於模擬當時真的在用這個模型；固定只看最近 {WIN} 個交易日（與論文相同天數），每多一天新資料就去掉最舊的一天。</p>
<p class="note">模型自己的保留期回測：<br>{btnote}</p>
{wsum}
<p class="note">各月份命中率（看模型有沒有越來越準）：</p>
{msum}
{nnote}
<table class="tight"><tr><th>日期</th><th>夜盤</th><th>全天上漲機率</th><th>加權實際</th><th>全天</th><th>盤中走高機率</th><th>盤中實際（收－開）</th><th>盤中</th></tr>{wrows}</table>
<p class="note">說明：這是用公開資料做的統計參考，不是投資建議；開盤後當天的新聞和國際盤變化，模型都看不到。命中率接近 50% 的項目，代表那部分幾乎猜不準。<br>
資料來源：期交所（夜盤、外資期貨未平倉）、證交所（加權指數、外資買賣超）、Yahoo Finance（費半、台積電 ADR、新台幣匯率）。</p>
</div>
<script>
(function(){{
  var as = document.querySelectorAll('.tabs a[data-t]');
  function sh(){{
    var t = (location.hash || '#t1').slice(1); if (!document.getElementById('p-' + t)) t = 't1';
    document.querySelectorAll('.tp').forEach(function(d){{ d.style.display = d.id == 'p-' + t ? 'block' : 'none'; }});
    as.forEach(function(a){{ a.className = a.getAttribute('data-t') == t ? 'on' : ''; }});
  }}
  as.forEach(function(a){{ a.href = '#' + a.getAttribute('data-t'); a.onclick = function(e){{ e.preventDefault(); history.replaceState(null, '', '#' + a.getAttribute('data-t')); sh(); window.scrollTo(0, 0); }}; }});
  window.addEventListener('hashchange', sh); sh();
}})();
</script>
{sess_js}
</body></html>'''
def _mobile(m):
    # 手機版：表格改成一列一張卡片，每格前面加上欄位名稱
    t = m.group(0)
    if t.startswith('<table class="tight"'):
        return t
    rows = re.findall(r'<tr>.*?</tr>', t, re.S)
    heads = re.findall(r'<th>(.*?)</th>', rows[0], re.S)
    out = [rows[0]]
    for r in rows[1:]:
        k = [0]
        def lab(mm):
            i = k[0]; k[0] += 1
            h = heads[i] if i < len(heads) else ''
            return f'{mm.group(1)}<span class="l">{h}</span><span class="v">{mm.group(2)}</span></td>'
        out.append(re.sub(r'(<td[^>]*>)(.*?)</td>', lab, r, flags=re.S))
    return '<table class="rt">' + ''.join(out) + '</table>'
page = re.sub(r'<table[^>]*>.*?</table>', _mobile, page, flags=re.S)
open(OUT, 'w', encoding='utf8').write(page)
print('ok', OUT, {y: (RES[y]['p'], RES[y]['bt']) for y in RES})
