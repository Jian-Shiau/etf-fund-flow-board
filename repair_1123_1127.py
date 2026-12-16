#!/usr/bin/env python3
"""修复 11-23~11-27 被写成 0 的净流入（dailyData netflow / broadData total），并重算 cmpData。
用法：python3 repair_1123_1127.py data.js
"""
import json, sys, os

DATA = sys.argv[1] if len(sys.argv) > 1 else "data.js"
HDR = "/* 数据层：由 tools/rebuild_from_xlsx.py 重建（2026-10-15 换仓后20只） */\n"

s = open(DATA, encoding="utf-8").read()
i = s.index("window.__ISLANDS"); j = s.index("{", i)
D, _ = json.JSONDecoder().raw_decode(s[j:])

FIX_DAILY = {  # 本地 Tushare 重算，11-20 校验 902.49 一致
    "2026-11-23": {"amount": 793.10, "netflow": 160.28},
    "2026-11-24": {"amount": 856.21, "netflow": -118.53},
    "2026-11-25": {"amount": 986.53, "netflow": 336.26},
    "2026-11-26": {"amount": 682.75, "netflow": 105.77},
    "2026-11-27": {"amount": 1323.97, "netflow": 387.32},
}
dd = D["dailyData"]
for d, v in FIX_DAILY.items():
    k = dd["dates"].index(d)
    old = (dd["amount"][k], dd["netflow"][k])
    dd["amount"][k] = v["amount"]
    dd["netflow"][k] = v["netflow"]
    print(f"[daily] {d} {old} -> ({v['amount']}, {v['netflow']})")

broad = json.load(open("/tmp/broad_repair.json", encoding="utf-8"))
bd = D["broadData"]; cats = bd["cats"]
# 以 11-20 的 totalCum 为基准重算后续累计
base_d = "2026-11-20"
cum = bd["totalCum"][bd["dates"].index(base_d)]
print(f"[broad] 基准 {base_d} totalCum={cum}")
for d in ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"]:
    r = broad[d.replace("-", "")]
    if d not in bd["dates"]:
        bd["dates"].append(d)
        bd["total"].append(0.0)
        bd["totalCum"].append(bd["totalCum"][-1])
        for c in cats:
            bd["series"][c].append(0.0)
        print(f"[broad] 新增日期行 {d}")
    k = bd["dates"].index(d)
    for c in cats:
        bd["series"][c][k] = r[c]
    bd["total"][k] = r["__total"]
    cum = round(cum + r["__total"], 1)
    bd["totalCum"][k] = cum
    print(f"[broad] {d} total={r['__total']:+.2f} cum={cum}")

# 补齐 11-21~11-27 缺失的日期行（原数据只到 11-26 且 23-25 为 0）
c = D["cmpData"]
hist = [{"date": dd["dates"][x], "amount": dd["amount"][x], "netflow": dd["netflow"][x]}
        for x in range(len(dd["dates"]))]
known = {x["date"] for x in c["support"]}
last_sup = max(known)
add = [h for h in hist if h["date"] > last_sup and h["netflow"] > 100]
c["support"] += add
print("[support] 追加", [h["date"] for h in add])

for h in hist[-2:]:
    h["amountPct"] = round(sum(1 for x in hist if x["amount"] < h["amount"]) / len(hist) * 100, 1)
    h["netflowPct"] = round(sum(1 for x in hist if x["netflow"] < h["netflow"]) / len(hist) * 100, 1)
c["recent"] = hist[-2:]
c["latest"] = dict(hist[-1])
c["today"] = {"date": hist[-1]["date"], "amount": hist[-1]["amount"], "amountPct": hist[-1]["amountPct"]}
print("[cmp] latest", c["latest"])

with open(DATA, "w", encoding="utf-8") as f:
    f.write(HDR + "window.__ISLANDS = " + json.dumps(D, ensure_ascii=False, separators=(",", ":")) + ";\n")
print("[ok] 写入", DATA, os.path.getsize(DATA), "bytes")
