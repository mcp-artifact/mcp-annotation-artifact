#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
标注复核工具。

背景：write 子类型标注时，other 的备注显示其中大多数其实是只读。说明第一遍共识里有不少
“被工具名带偏的 write”。同时，只复查了 write 一个方向，read 一侧没有复查，需要补一个盲审计。

用法：
  1) 生成 other 复核表（71 行左右）
       python3 20_review_sheets.py --other
     在 new_label 列填：read / unclear / data / action / artifact / transfer / cache / auth / billing
  2) 检查 other 复核表
       python3 20_review_sheets.py --check-other other_review_sheet_v1.csv
  3) 生成盲审计表
       python3 20_review_sheets.py --audit
     在 careful_read_or_write 列填：read / write / unclear
  4) 统计审计结果（两个方向各翻转了多少）
       python3 20_review_sheets.py --score-audit read_audit_sheet_v1.csv

审计表是盲的：不含分层、不含原标签，ID 已改成 A001 这样的新编号，顺序打乱。
对照关系在 read_audit_key_v1.csv（审计完成前不要打开）。
"""
import argparse
import csv
import math
import random
from collections import Counter, defaultdict

NEW_LABELS = ("read", "unclear", "data", "action", "artifact", "transfer", "cache", "auth", "billing")
AUDIT_LABELS = ("read", "write", "unclear")
NON_OTHER_SUBTYPES = {"data", "action", "artifact", "transfer", "cache", "auth", "billing"}


def read_csv(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def wilson(k, n, z=1.96):
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def fmt(x):
    return "n/a" if x != x else f"{x:.1%}"


# ---------------------------------------------------------------- other 复核表
def make_other(args):
    rows = [r for r in read_csv(args.subtypes)
            if (r.get("write_subtype") or "").strip().lower() == "other"]
    with open("other_review_sheet_v1.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sample_id", "source", "server_id", "tool_name", "description", "parameters",
                    "previous_notes", "new_label", "new_notes"])
        for r in rows:
            w.writerow([r["sample_id"], r["source"], r.get("server_id", ""), r.get("tool_name", ""),
                        r.get("description", ""), r.get("parameters", ""),
                        (r.get("notes") or "").strip(), "", ""])
    print(f"other 共 {len(rows)} 行 → other_review_sheet_v1.csv")
    print("new_label 可选：" + ",".join(NEW_LABELS))
    print("read=其实只读；unclear=确实无法判断；其余是 write 的子类型")


def check_other(path):
    rows = read_csv(path)
    problems, cnt = [], Counter()
    for r in rows:
        v = (r.get("new_label") or "").strip().lower()
        if not v:
            problems.append(f"{r['sample_id']}: new_label 未填")
        elif v not in NEW_LABELS:
            problems.append(f"{r['sample_id']}: 取值无效 {v!r}")
        else:
            cnt[v] += 1
    print(f"总行数 {len(rows)}，分布：{dict(cnt.most_common())}")
    if problems:
        print(f"发现 {len(problems)} 个问题（前 25 个）：")
        for p in problems[:25]:
            print("  -", p)
        return 1
    print("没有发现格式问题。")
    return 0


# ---------------------------------------------------------------- 盲审计
def make_audit(args):
    cons = {r["sample_id"]: r for r in read_csv(args.consensus)}
    key = {r["sample_id"]: r for r in read_csv(args.key)}
    sub = {r["sample_id"]: (r.get("write_subtype") or "").strip().lower()
           for r in read_csv(args.subtypes)}
    lab = {r["sample_id"]: r for r in read_csv(args.labels)}
    rng = random.Random(args.seed)

    read_pool = {"local": [], "cloud": []}
    for i, c in cons.items():
        if (c.get("how") != "unresolved" and c["read_or_write"] == "read"
                and key.get(i, {}).get("bucket") == "RO_C(对照)"):
            read_pool[c["source"]].append(i)
    picked_read = []
    for s in ("local", "cloud"):
        pool = read_pool[s][:]
        rng.shuffle(pool)
        picked_read += pool[:args.n_read // 2]

    write_pool = [i for i, c in cons.items()
                  if c.get("how") != "unresolved" and c["read_or_write"] == "write"
                  and sub.get(i) in NON_OTHER_SUBTYPES]
    rng.shuffle(write_pool)
    picked_write = write_pool[:args.n_write]

    items = [(i, "read") for i in picked_read] + [(i, "write") for i in picked_write]
    rng.shuffle(items)

    with open("read_audit_sheet_v1.csv", "w", encoding="utf-8-sig", newline="") as fs, \
            open("read_audit_key_v1.csv", "w", encoding="utf-8-sig", newline="") as fk:
        ws, wk = csv.writer(fs), csv.writer(fk)
        ws.writerow(["audit_id", "source", "server_id", "tool_name", "description",
                     "parameters", "careful_read_or_write", "notes"])
        wk.writerow(["audit_id", "sample_id", "original_label", "bucket", "source", "subtype"])
        for n, (i, orig) in enumerate(items, 1):
            aid = f"A{n:03d}"
            d = lab.get(i, {})
            ws.writerow([aid, cons[i]["source"], d.get("server_id", ""), d.get("tool_name", ""),
                         d.get("description", ""), d.get("parameters", ""), "", ""])
            wk.writerow([aid, i, orig, key.get(i, {}).get("bucket", ""), cons[i]["source"], sub.get(i, "")])
    print(f"盲审计表 {len(items)} 行（原判 read {len(picked_read)}，原判 write {len(picked_write)}）"
          f" → read_audit_sheet_v1.csv")
    print("标注标准：请仔细读描述。只有描述明确说明会修改数据或触发外部动作才判 write；"
          "只读、纯计算、仅返回结果、仅生成未提交的内容，判 read；看描述确实无法判断才判 unclear。")
    print("对照表 read_audit_key_v1.csv 在审计完成之前不要打开。")


def score_audit(path, key_path="read_audit_key_v1.csv"):
    sheet = {r["audit_id"]: r for r in read_csv(path)}
    key = {r["audit_id"]: r for r in read_csv(key_path)}
    problems = []
    cnt = defaultdict(Counter)
    for aid, k in key.items():
        v = (sheet.get(aid, {}).get("careful_read_or_write") or "").strip().lower()
        if v not in AUDIT_LABELS:
            problems.append(f"{aid}: 无效或未填 {v!r}")
            continue
        cnt[k["original_label"]][v] += 1
        cnt[f"{k['original_label']}|{k['source']}"][v] += 1
    if problems:
        print(f"发现 {len(problems)} 个问题（前 25 个）：")
        for p in problems[:25]:
            print("  -", p)
        return 1

    print("=" * 66)
    print("盲审计结果（用“仔细读描述”的标准重新判断）")
    print("=" * 66)
    out = {}
    r = cnt["read"]
    n = sum(r.values())
    lo, hi = wilson(r["write"], n)
    print(f"\n原判 read 的 {n} 行：仍为 read {r['read']}，变为 write {r['write']}，变为 unclear {r['unclear']}")
    print(f"  原判 read 但实际是 write 的比例：{fmt(r['write'] / n if n else float('nan'))}  Wilson 95% [{fmt(lo)}, {fmt(hi)}]")
    for s in ("local", "cloud"):
        c = cnt[f"read|{s}"]
        m = sum(c.values())
        if m:
            lo, hi = wilson(c["write"], m)
            print(f"    {s}: {c['write']}/{m} 变为 write  [{fmt(lo)}, {fmt(hi)}]")
    out["read_to_write"] = {"k": r["write"], "n": n}

    w = cnt["write"]
    n2 = sum(w.values())
    lo, hi = wilson(w["read"], n2)
    print(f"\n原判 write 的 {n2} 行：仍为 write {w['write']}，变为 read {w['read']}，变为 unclear {w['unclear']}")
    print(f"  原判 write 但实际是 read 的比例：{fmt(w['read'] / n2 if n2 else float('nan'))}  Wilson 95% [{fmt(lo)}, {fmt(hi)}]")
    out["write_to_read"] = {"k": w["read"], "n": n2}

    # 原判 write 的行按子类型、按分层拆开：区分“标签噪声”和“定义不同”
    by_sub = defaultdict(Counter)
    by_group = defaultdict(Counter)
    for aid, k in key.items():
        if k["original_label"] != "write":
            continue
        v = (sheet[aid]["careful_read_or_write"] or "").strip().lower()
        by_sub[k["subtype"] or "(无)"][v] += 1
        grp = "声明只读的分层(RO_*)" if (k["bucket"] or "").startswith("RO_") else "其他规则桶"
        by_group[grp][v] += 1
    print("\n  原判 write 的行，按原子类型拆开：")
    for st, c in sorted(by_sub.items(), key=lambda kv: -sum(kv[1].values())):
        m = sum(c.values())
        print(f"    {st:<10} n={m:<3} 仍 write {c['write']:<3} 变 read {c['read']:<3} 变 unclear {c['unclear']}")
    strict = Counter()
    side = Counter()
    for st, c in by_sub.items():
        (strict if st in ("data", "action") else side).update(c)
    for name, c in (("严格类型(data+action)", strict), ("仅副作用类型", side)):
        m = sum(c.values())
        if m:
            lo, hi = wilson(c["read"], m)
            print(f"  {name}: {c['read']}/{m} 变为 read = {fmt(c['read'] / m)}  [{fmt(lo)}, {fmt(hi)}]")
    print("  按分层：" + "；".join(
        f"{g} n={sum(c.values())} 变 read {c['read']}" for g, c in by_group.items()))
    print("  （审计标准是“描述明确说明会修改数据或触发外部动作才判 write”，"
          "所以仅副作用类型被翻成 read 有一部分是定义差异，不全是标注错误）")

    print("\n怎么用这个结果：")
    print("  * 原判 read 变 write 的比例，用来修正对照组 RO_C 里“漏掉的 write”。")
    print("  * 原判 write 变 read 的比例，用来判断第一遍 write 标签整体有多不可靠。")
    print("  * 审计表是盲的，且重判标准比第一遍更严格；如果两个翻转比例都很低，说明复核后标签稳定。")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--other", action="store_true")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--check-other", dest="check_other")
    ap.add_argument("--score-audit", dest="score_audit")
    ap.add_argument("--subtypes", default="write_subtype_sheet_v1.csv")
    ap.add_argument("--consensus", default="human_labels_consensus_v1.csv")
    ap.add_argument("--key", default="static_review_key_v1.csv")
    ap.add_argument("--labels", default="static_review_labeling_v1_a.csv")
    ap.add_argument("--n-read", type=int, default=80)
    ap.add_argument("--n-write", type=int, default=40)
    ap.add_argument("--seed", type=int, default=20260102)
    args = ap.parse_args()
    if args.other:
        make_other(args)
    elif args.audit:
        make_audit(args)
    elif args.check_other:
        return check_other(args.check_other)
    elif args.score_audit:
        return score_audit(args.score_audit)
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())