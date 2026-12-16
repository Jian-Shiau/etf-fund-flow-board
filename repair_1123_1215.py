#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""修复 2026-11-23 ~ 2026-12-15 的 dailyData.netflow / broadData / cmpData
原因：update_daily.py 的 before[-1] 未排序 bug（已在 3f7f9b7 修复），
      Actions 每天仍在用旧逻辑写数，导致净流入为 0 或累计增量（2000+ 亿）。
用法：python3 repair_1123_1215.py [--dry]
"""
import json, os, re, sys, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import update_daily as U  # noqa: E402  (复用 tushare / ETFS / broad_classify)

CUT = '2026-11-23'   # 从这天开始重算
TOKEN = None
for line in open(os.path.expanduser('~/.hermes/.env'), encoding='utf-8'):
    if line.startswith('TUSHARE_TOKEN='):
        TOKEN = line.split('=', 1)[1].strip().strip('"').strip("'")
assert TOKEN, 'no TUSHARE_TOKEN'

D = U.load_islands()
dd = D['dailyData']
dates = dd['dates']
i0 = dates.index(CUT)
affected = dates[i0:]
print('受影响交易日', len(affected), affected[0], '→', affected[-1])

# ---------- 1) dailyData.netflow（20 只 ETF 申赎口径） ----------
start = (datetime.date.fromisoformat(dates[i0 - 1]) - datetime.timedelta(days=10)).strftime('%Y%m%d')
end = dates[-1].replace('-', '')
rows, shares = [], []
for c, _ in U.ETFS:
    rows += U.tushare('fund_daily', {'ts_code': U.ts_code(c), 'start_date': start, 'end_date': end},
                      'ts_code,trade_date,close,amount', TOKEN)
    shares += U.tushare('fund_share', {'ts_code': U.ts_code(c), 'start_date': start, 'end_date': end},
                        'ts_code,trade_date,fd_share', TOKEN)
sh = {}
for s in shares:
    sh.setdefault(s['ts_code'], {})[s['trade_date']] = float(s['fd_share'] or 0)
px = {}
for r in rows:
    px.setdefault(r['trade_date'], {})[r['ts_code']] = r

new_nf = {}
for iso in affected:
    k = iso.replace('-', '')
    flow, n = 0.0, 0
    for c, _ in U.ETFS:
        r = px.get(k, {}).get(U.ts_code(c))
        ds = sh.get(U.ts_code(c), {})
        cur = ds.get(k)
        before = sorted(x for x in ds if x < k)
        if r and cur is not None and before:
            n += 1
            flow += (cur - ds[before[-1]]) * float(r['close'] or 0) / 10000.0
    if n == 0:
        print('  [warn]', iso, '无份额数据')
        continue
    new_nf[iso] = round(flow, 2)
print('净流入重算样例:', [(d, new_nf.get(d)) for d in affected[:3]], '...', [(d, new_nf.get(d)) for d in affected[-3:]])

# ---------- 2) broadData（全市场宽基） ----------
bd = D['broadData']
bdates = bd['dates']
j0 = bdates.index(CUT)
uni = U.broad_universe(TOKEN)
prev = affected[0]
prev_k = (datetime.date.fromisoformat(dates[i0 - 1])).strftime('%Y%m%d')

import time
CACHE_P = os.path.join(BASE, 'cache_quotes.json')
CACHE = json.load(open(CACHE_P, encoding='utf-8')) if os.path.exists(CACHE_P) else {}

def _call(name, params, fields):
    last = None
    for k in range(4):
        try:
            return U.tushare(name, params, fields, TOKEN)
        except Exception as e:
            last = e; print('   retry', name, params, str(e)[:60]); time.sleep(4 * (k + 1))
    raise last

def day_quotes(k):
    if k in CACHE:
        return CACHE[k]['sh'], CACHE[k]['px']
    s = {x['ts_code']: float(x['fd_share'] or 0)
         for x in _call('fund_share', {'trade_date': k}, 'ts_code,fd_share')}
    p = {x['ts_code']: float(x['close'] or 0)
         for x in _call('fund_daily', {'trade_date': k}, 'ts_code,close')}
    CACHE[k] = {'sh': s, 'px': p}
    json.dump(CACHE, open(CACHE_P, 'w'))
    return s, p

prev_sh, _ = day_quotes(prev_k)
broad_rows = []
for iso in affected:
    k = iso.replace('-', '')
    s, p = day_quotes(k)
    cats = {c: 0.0 for c in bd['cats']}
    n = 0
    for code, cat in uni.items():
        if code in s and code in prev_sh and code in p:
            n += 1
            cats[cat] += (s[code] - prev_sh[code]) * p[code] / 10000.0
    tot = round(sum(cats.values()), 2)
    broad_rows.append((iso, {c: round(v, 2) for c, v in cats.items()}, tot))
    print(f'  {iso} 宽基 {tot:+7.2f} 亿  ({n}/{len(uni)} 只匹配)')
    prev_sh = s

# 截断到 CUT 之前，然后追加
kept = j0  # 索引 0..j0-1 保留
bd['dates'] = bdates[:kept] + [r[0] for r in broad_rows]
for c in bd['cats']:
    bd['series'][c] = bd['series'][c][:kept] + [r[1][c] for r in broad_rows]
bd['total'] = bd['total'][:kept] + [r[2] for r in broad_rows]
cum = bd['totalCum'][kept - 1]
cums = []
for r in broad_rows:
    cum = round(cum + r[2], 1)
    cums.append(cum)
bd['totalCum'] = bd['totalCum'][:kept] + cums

# ---------- 3) dailyData 写回 ----------
for iso in affected:
    if iso in new_nf:
        dd['netflow'][dates.index(iso)] = new_nf[iso]

# ---------- 4) cmpData（support 只追加、recent/latest 重算） ----------
cm = D['cmpData']
cm['support'] = [s for s in cm['support'] if s['date'] < CUT]
known = {s['date'] for s in cm['support']}
hist = [{'date': dd['dates'][i], 'amount': dd['amount'][i], 'netflow': dd['netflow'][i]}
        for i in range(len(dd['dates']))]
cm['support'] += [h for h in hist if h['date'] >= CUT and h['netflow'] > 100 and h['date'] not in known]
recent = [dict(h) for h in hist[-2:]]
for h in recent:
    h['amountPct'] = round(sum(1 for s in hist if s['amount'] < h['amount']) / len(hist) * 100, 1)
    h['netflowPct'] = round(sum(1 for s in hist if s['netflow'] < h['netflow']) / len(hist) * 100, 1)
cm['recent'] = recent
cm['latest'] = dict(recent[-1])
cm['today'] = {'date': recent[-1]['date'], 'amount': recent[-1]['amount'], 'amountPct': recent[-1]['amountPct']}

print('support 新增:', [h['date'] for h in cm['support'] if h['date'] >= CUT])
print('latest:', cm['latest'])

if '--dry' in sys.argv:
    print('[dry] 不写文件')
else:
    U.save_islands(D)
    print('[ok] data.js 已写')
