# 夜盤／美股休市提醒（開盤預估、消息速報兩頁共用）。日期來源：證交所 116 年開休市日期、NYSE Holidays & Trading Hours
# 每年 12 月要補隔年的日期（台股看證交所公告；美股 2028 年已先填）
import datetime as dt, json
TW = {'20261225': '行憲紀念日', '20270101': '元旦', '20270202': '春節前封關，只辦結算交割', '20270203': '春節前封關，只辦結算交割',
      **{f'202702{d:02d}': '農曆春節' for d in range(4, 11)}, '20270301': '和平紀念日補假', '20270405': '清明節', '20270406': '兒童節補假',
      '20270430': '勞動節補假', '20270609': '端午節', '20270915': '中秋節', '20270928': '教師節', '20271011': '國慶日補假',
      '20271025': '臺灣光復節', '20271224': '行憲紀念日補假', '20271231': '元旦補假'}
US = {'20261225': '耶誕節', '20270101': '元旦', '20270118': '馬丁路德金恩日', '20270215': '華盛頓誕辰', '20270326': '耶穌受難日',
      '20270531': '陣亡將士紀念日', '20270618': '六月節補假', '20270705': '美國國慶日補假', '20270906': '美國勞動節', '20271125': '感恩節',
      '20271224': '耶誕節補假', '20280117': '馬丁路德金恩日', '20280221': '華盛頓誕辰', '20280414': '耶穌受難日', '20280529': '陣亡將士紀念日',
      '20280619': '六月節', '20280704': '美國國慶日', '20280904': '美國勞動節', '20281123': '感恩節', '20281225': '耶誕節'}
WD = '一二三四五六日'
def why(d, tab):  # 這天休市的原因；有開盤回傳 ''
    return tab.get(d.strftime('%Y%m%d')) or ('週末' if d.weekday() >= 5 else '')
def is_open(d): return not why(d, TW)
def next_open(d, tab=TW):  # d 之後第一個開盤日（不含 d）
    d += dt.timedelta(days=1)
    while why(d, tab): d += dt.timedelta(days=1)
    return d
def md(d): return f'{d.month}/{d.day}（{WD[d.weekday()]}）'
def last_session(now):  # 最近一場（已開始）的夜盤是哪一天開盤的
    d = (now - dt.timedelta(hours=15)).date()
    while not is_open(d): d -= dt.timedelta(days=1)
    return d
def closed_text(now):  # 05:00 換日：凌晨 05:00 前算前一晚那一場；夜盤看開盤當天是不是交易日（假日前一晚照開）
    s = (now - dt.timedelta(hours=5)).date(); out = []
    for name, tab, tail in (('台指期夜盤', TW, ' 15:00'), ('美股', US, ' 晚上')):
        w = why(s, tab)
        if w: out.append(f'<b>{name}休市（{w}）</b>，下次開盤 {md(next_open(s, tab))}{tail}')
    return '<br>'.join('🔴 ' + x for x in out)
def closed_html(now):
    """放在頁面上方的提醒框；瀏覽器每分鐘依臺北時間重算，網頁沒更新也會是對的"""
    t = closed_text(now)
    js = """<script>
var MK={tw:%s,us:%s};
MK.k=function(d){return d.toISOString().slice(0,10).replace(/-/g,'')};
MK.why=function(d,t){var w=d.getUTCDay();return t[MK.k(d)]||(w==0||w==6?'週末':'')};
MK.next=function(d,t){do{d=new Date(d.getTime()+864e5)}while(MK.why(d,t));return d};
MK.md=function(d){return (d.getUTCMonth()+1)+'/'+d.getUTCDate()+'（'+'日一二三四五六'[d.getUTCDay()]+'）'};
MK.text=function(ms){var s=new Date(ms+3*36e5),o=[];
[['台指期夜盤',MK.tw,' 15:00'],['美股',MK.us,' 晚上']].forEach(function(a){var w=MK.why(s,a[1]);
if(w)o.push('🔴 <b>'+a[0]+'休市（'+w+'）</b>，下次開盤 '+MK.md(MK.next(s,a[1]))+a[2])});return o.join('<br>')};
MK.upd=function(){var e=document.getElementById('mktclosed'),t=MK.text(Date.now());e.innerHTML=t;e.style.display=t?'block':'none'};
MK.upd();setInterval(MK.upd,60000);
</script>""" % (json.dumps(TW, ensure_ascii=False), json.dumps(US, ensure_ascii=False))
    return (f'<div id="mktclosed" style="display:{"block" if t else "none"};background:#fdecea;border:1px solid #e0a39c;'
            f'border-radius:8px;padding:8px 12px;margin:10px 0;line-height:1.7">{t}</div>' + js)
