#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 1 规则评估：用人工共识标签评估静态规则的精确率、漏报率，并估计总体比例。

前提：仲裁已经完成（human_labels_consensus_v1.csv 已生成）。此时才可以读取答案表。

输入：
  human_labels_consensus_v1.csv   脚本 16 --finalize 的输出
  static_review_key_v1.csv        脚本 13 的答案表（sample_id -> 分层）
  static_screen_stats_v1.json     脚本 13 的统计（每个分层在总体里有多少单元，用来加权）
  static_review_labeling_v1_a.csv 任意一份标注表（只用来查工具描述，可选）

输出：
  rule_evaluation_v1.json         全部数字
  rule_errors_v1.csv              规则的误报（标为可疑但人工判读）与漏报（规则没发现但人工判写）清单

方法说明：
  * 总体 = 声明 readOnly=true 的去重单元（指纹 + hint 组合）。四个分层 × 云端/本地共 8 层，
    每层按“总体里的单元数 / 抽样数”加权。
  * “write 的比例”的分母包含 unclear（unclear 既不算读也不算写，单独报告）；
    “在已判断的里面”的分母不含 unclear。
  * 置信区间用分层自助法（bootstrap，2000 次）。抽样时对同一主机设了上限、云端本地各取一半，
    不是严格的简单随机抽样，所以区间是近似的。
  * 人工共识标签只依据名字、描述和参数，反映“文档上看起来会做什么”，不是实际运行的行为。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path

RW = ("read", "write", "unclear")
TIER_OF_BUCKET = {"RO_A": "RO_A", "RO_B": "RO_B",
                  "RO_INTERNAL": "RO_INTERNAL", "RO_C(对照)": "RO_C"}
RO_TIERS = ["RO_A", "RO_B", "RO_INTERNAL", "RO_C"]
SUBTYPES = ("data", "action", "artifact", "transfer", "cache", "auth", "billing", "other")
STRICT_SUBTYPES = {"data", "action"}
NAN = float("nan")


def read_csv(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return NAN, NAN
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return centre - half, centre + half


def fmt(p: float) -> str:
    return "n/a" if p is None or (isinstance(p, float) and math.isnan(p)) else f"{p:.1%}"


# ------------------------------------------------------------------ 加权估计
def metrics(strata: dict, pops: dict, sources) -> dict:
    keys = [k for k in strata if k[1] in sources and sum(strata[k].values()) > 0]
    n_total = sum(pops[k] for k in keys)
    est_by_tier: dict[str, dict] = defaultdict(lambda: {c: 0.0 for c in RW})
    for k in keys:
        n = sum(strata[k].values())
        for c in RW:
            est_by_tier[k[0]][c] += pops[k] * strata[k].get(c, 0) / n

    tot = {c: sum(est_by_tier[t][c] for t in RO_TIERS) for c in RW}
    out = {
        "N_units": n_total,
        "P_read": tot["read"] / n_total if n_total else NAN,
        "P_write": tot["write"] / n_total if n_total else NAN,
        "P_unclear": tot["unclear"] / n_total if n_total else NAN,
        "est_write_units": tot["write"],
    }

    def group(tiers):
        w = sum(est_by_tier[t]["write"] for t in tiers)
        r = sum(est_by_tier[t]["read"] for t in tiers)
        u = sum(est_by_tier[t]["unclear"] for t in tiers)
        return w, r, u

    for name, tiers in (("AB", ["RO_A", "RO_B"]), ("ABI", ["RO_A", "RO_B", "RO_INTERNAL"])):
        w, r, u = group(tiers)
        out[f"precision_{name}_all"] = w / (w + r + u) if (w + r + u) else NAN
        out[f"precision_{name}_decided"] = w / (w + r) if (w + r) else NAN
        out[f"recall_{name}"] = w / tot["write"] if tot["write"] else NAN

    w, r, u = group(["RO_C"])
    out["miss_rate_C_all"] = w / (w + r + u) if (w + r + u) else NAN
    out["miss_rate_C_decided"] = w / (w + r) if (w + r) else NAN
    out["est_missed_write_units"] = w
    out["share_of_all_writes_in_C"] = w / tot["write"] if tot["write"] else NAN
    return out


def bootstrap(strata: dict, pops: dict, sources, n_boot: int, rng: random.Random) -> dict:
    samples: dict[str, list[float]] = defaultdict(list)
    keys = [k for k in strata if k[1] in sources and sum(strata[k].values()) > 0]
    for _ in range(n_boot):
        resampled = {}
        for k in keys:
            n = sum(strata[k].values())
            draw = rng.choices(RW, weights=[strata[k].get(c, 0) for c in RW], k=n)
            resampled[k] = Counter(draw)
        m = metrics(resampled, pops, sources)
        for name, v in m.items():
            if isinstance(v, float) and not math.isnan(v):
                samples[name].append(v)
    ci = {}
    for name, vals in samples.items():
        vals.sort()
        lo = vals[int(0.025 * (len(vals) - 1))]
        hi = vals[int(0.975 * (len(vals) - 1))]
        ci[name] = (lo, hi)
    return ci


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--consensus", default="human_labels_consensus_v1.csv")
    ap.add_argument("--key", default="static_review_key_v1.csv")
    ap.add_argument("--stats", default="static_screen_stats_v1.json")
    ap.add_argument("--labels", default="static_review_labeling_v1_a.csv")
    ap.add_argument("--subtypes", default=None,
                    help="填好 write_subtype 的表（脚本 19 生成）；给出后会输出子类型分布，并支持 --view strict")
    ap.add_argument("--view", choices=["broad", "strict"], default="broad",
                    help="broad=人工共识的宽口径；strict=只把 data/action 算 write，其余副作用类改算 read")
    ap.add_argument("--recode", default=None,
                    help="other 复核表（脚本 20 生成并填好 new_label），用它覆盖对应行的标签；需要同时给 --subtypes")
    ap.add_argument("--other-as", choices=["side", "strict"], default="side",
                    help="严格口径下如何处理子类型 other：side=当作仅副作用（下界，默认）；"
                         "strict=当作严格 write（上界）")
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20260101)
    args = ap.parse_args()

    consensus = {r["sample_id"]: r for r in read_csv(args.consensus)}
    key = {r["sample_id"]: r for r in read_csv(args.key)}
    stats = json.loads(Path(args.stats).read_text(encoding="utf-8"))
    desc = {}
    if Path(args.labels).exists():
        desc = {r["sample_id"]: r for r in read_csv(args.labels)}

    resolved = {i: c for i, c in consensus.items()
                if c.get("how") != "unresolved" and c.get("read_or_write") in RW and i in key}
    print(f"共识标签 {len(consensus)} 行，可用于评估 {len(resolved)} 行，"
          f"未解决 {sum(c.get('how') == 'unresolved' for c in consensus.values())} 行")

    suffix = ""
    suffix_recode = ""
    if args.subtypes:
        sub = {r["sample_id"]: (r.get("write_subtype") or "").strip().lower()
               for r in read_csv(args.subtypes)}
        if args.recode:
            valid_new = {"read", "unclear"} | (set(SUBTYPES) - {"other"})
            rec = {r["sample_id"]: (r.get("new_label") or "").strip().lower()
                   for r in read_csv(args.recode)}
            invalid = [i for i, v in rec.items() if v not in valid_new]
            if invalid:
                raise SystemExit(f"--recode 表里有 {len(invalid)} 行 new_label 无效或未填，例如 {invalid[:5]}")
            moved = Counter()
            for i, v in rec.items():
                if i not in resolved:
                    continue
                c = dict(resolved[i])
                if v in ("read", "unclear"):
                    c["read_or_write"] = v
                    c["deletes_or_overwrites"] = ""
                    moved[v] += 1
                else:
                    c["read_or_write"] = "write"
                    sub[i] = v
                    moved["write:" + v] += 1
                resolved[i] = c
            suffix_recode = "_recoded"
            print(f"\n[已按 --recode 覆盖 {sum(moved.values())} 行的标签] {dict(moved)}")
        bad = [i for i, c in resolved.items()
               if c["read_or_write"] == "write" and sub.get(i) not in SUBTYPES]
        if bad:
            raise SystemExit(f"有 {len(bad)} 个共识为 write 的行没有有效的 write_subtype，例如 {bad[:5]}")
        print("\n共识为 write 的行的子类型分布（未加权，按分层）：")
        tier_sub: dict[str, Counter] = defaultdict(Counter)
        for i, c in resolved.items():
            if c["read_or_write"] == "write":
                tier_sub[key[i]["bucket"]][sub[i]] += 1
        for b, cnt in sorted(tier_sub.items()):
            print(f"  {b}: {dict(cnt.most_common())}")
        if args.view == "strict":
            strict_set = set(STRICT_SUBTYPES) | ({"other"} if args.other_as == "strict" else set())
            suffix = "_strict" if args.other_as == "side" else "_strict_other_as_write"
            n_re = 0
            new = {}
            for i, c in resolved.items():
                if c["read_or_write"] == "write" and sub[i] not in strict_set:
                    c = dict(c)
                    c["read_or_write"] = "read"
                    c["deletes_or_overwrites"] = ""
                    n_re += 1
                new[i] = c
            resolved = new
            print(f"\n[严格口径] 严格 write = {sorted(strict_set)}；{n_re} 个其余的行改算 read")
            if args.other_as == "side":
                print("  注意：other 被当作“仅副作用”，这是严格口径的下界；other 很多时，请同时运行 --other-as strict 得到上界")
        else:
            print("\n[宽口径] 使用人工共识原标签")
    elif args.view == "strict":
        raise SystemExit("--view strict 需要同时提供 --subtypes")
    if args.recode and not args.subtypes:
        raise SystemExit("--recode 需要同时提供 --subtypes")
    suffix = suffix + suffix_recode

    # ---------------- 分层计数
    strata: dict[tuple, Counter] = defaultdict(Counter)
    for i, c in resolved.items():
        tier = TIER_OF_BUCKET.get(key[i]["bucket"])
        if tier:
            strata[(tier, c["source"])][c["read_or_write"]] += 1
    pops = {(t, s): stats["tiers"][s]["unit_level"][t] for t in RO_TIERS for s in ("cloud", "local")}

    print("\n" + "=" * 78)
    print("表 1：声明 readOnly=true 的各分层的抽样判读结果（未加权）")
    print("=" * 78)
    print(f"{'分层':<12}{'来源':<7}{'总体单元':>9}{'抽样':>6}{'read':>6}{'write':>6}{'unclear':>8}"
          f"   在已判断的里面 write 占比（95% Wilson）")
    table1 = []
    for t in RO_TIERS:
        for s in ("local", "cloud"):
            c = strata.get((t, s), Counter())
            n = sum(c.values())
            if not n:
                continue
            dec = c["read"] + c["write"]
            lo, hi = wilson(c["write"], dec)
            print(f"{t:<12}{s:<7}{pops[(t, s)]:>9}{n:>6}{c['read']:>6}{c['write']:>6}{c['unclear']:>8}"
                  f"   {fmt(c['write'] / dec if dec else NAN)}  [{fmt(lo)}, {fmt(hi)}]  (n={dec})")
            table1.append({"tier": t, "source": s, "population_units": pops[(t, s)], "sampled": n,
                           **{k: c[k] for k in RW}})

    # ---------------- 加权估计与规则表现
    rng = random.Random(args.seed)
    groups = {"local": ("local",), "cloud": ("cloud",), "all": ("local", "cloud")}
    results = {}
    labels = [
        ("P_write", "总体中被判为 write 的比例（含 unclear 在分母）"),
        ("P_read", "总体中被判为 read 的比例"),
        ("P_unclear", "总体中 unclear 的比例"),
        ("est_write_units", "估计 write 的单元数"),
        ("precision_AB_decided", "规则 A+B 精确率（在已判断的里面）"),
        ("precision_AB_all", "规则 A+B 精确率（unclear 也在分母）"),
        ("recall_AB", "规则 A+B 召回率（占全部 write 的比例）"),
        ("recall_ABI", "规则 A+B+INTERNAL 召回率"),
        ("miss_rate_C_decided", "对照组 RO_C 中 write 的比例（在已判断的里面）"),
        ("est_missed_write_units", "估计被规则漏掉的 write 单元数"),
        ("share_of_all_writes_in_C", "漏掉的占全部 write 的比例"),
    ]
    print("\n" + "=" * 78)
    print("表 2：加权估计（总体 = 声明 readOnly=true 的去重单元；括号为 95% 自助法区间）")
    print("=" * 78)
    for gname, srcs in groups.items():
        m = metrics(strata, pops, srcs)
        ci = bootstrap(strata, pops, srcs, args.boot, rng)
        results[gname] = {k: {"value": m[k], "ci95": ci.get(k)} for k in m}
        print(f"\n--- {gname}（总体 {int(m['N_units'])} 个单元）---")
        for k, label in labels:
            v = m[k]
            lo, hi = ci.get(k, (NAN, NAN))
            if k.startswith("est_"):
                print(f"  {label}: {v:,.0f}  [{lo:,.0f}, {hi:,.0f}]")
            else:
                print(f"  {label}: {fmt(v)}  [{fmt(lo)}, {fmt(hi)}]")
        kc = sum(strata.get(("RO_C", sc), Counter())["write"] for sc in srcs)
        nc = kc + sum(strata.get(("RO_C", sc), Counter())["read"] for sc in srcs)
        lo_c, hi_c = wilson(kc, nc)
        print(f"  [对照组原始计数] write {kc} / 已判断 {nc}，Wilson 95% [{fmt(lo_c)}, {fmt(hi_c)}]"
              "（出现 0 个事件时，上面的自助法区间会退化成 [0,0]，请以这一行的区间为准）")
        results[gname]["control_raw"] = {"write": kc, "decided": nc, "wilson95": [lo_c, hi_c]}

    # ---------------- 其他规则桶（抽样比例，不加权）
    print("\n" + "=" * 78)
    print("表 3：其他规则桶（未加权的抽样比例）")
    print("=" * 78)
    other = {}
    by_bucket: dict[str, list[dict]] = defaultdict(list)
    for i, c in resolved.items():
        by_bucket[key[i]["bucket"]].append(c)

    rows = by_bucket.get("destructive_false_but_delete_like", [])
    if rows:
        n = len(rows)
        wy = sum(c["read_or_write"] == "write" and c["deletes_or_overwrites"] == "yes" for c in rows)
        wr = sum(c["read_or_write"] == "write" for c in rows)
        rd = sum(c["read_or_write"] == "read" for c in rows)
        lo, hi = wilson(wy, n)
        print(f"\n[destructive_false_but_delete_like] n={n}：read {rd}，write {wr}，"
              f"其中 write 且 deletes=yes {wy}")
        print(f"  声明了 destructive=false，但人工判为会删除/覆盖：{fmt(wy / n)} [{fmt(lo)}, {fmt(hi)}]")
        other["destructive_false_but_delete_like"] = {"n": n, "read": rd, "write": wr, "write_and_deletes_yes": wy}

    rows = by_bucket.get("ro_false_read_like", [])
    if rows:
        n = len(rows)
        rd = sum(c["read_or_write"] == "read" for c in rows)
        wr = sum(c["read_or_write"] == "write" for c in rows)
        dec = rd + wr
        lo, hi = wilson(rd, dec)
        print(f"\n[ro_false_read_like] n={n}：read {rd}，write {wr}，unclear {n - dec}")
        print(f"  声明了 readOnly=false，但人工判为只读（可能过度保守）：{fmt(rd / dec if dec else NAN)} "
              f"[{fmt(lo)}, {fmt(hi)}]（在已判断的 {dec} 个里面）")
        other["ro_false_read_like"] = {"n": n, "read": rd, "write": wr}

    rows = by_bucket.get("open_false_but_url_param", [])
    if rows:
        agreed = [c for c in rows if c.get("external_agreed") in ("yes", "no")]
        yes = sum(c["external_agreed"] == "yes" for c in agreed)
        lo, hi = wilson(yes, len(agreed))
        print(f"\n[open_false_but_url_param] n={len(rows)}，两位标注者对 reaches_external 一致的只有 {len(agreed)} 个")
        print(f"  这 {len(agreed)} 个里判为 yes（声明 openWorld=false 但接触外部）：{fmt(yes / len(agreed) if agreed else NAN)} "
              f"[{fmt(lo)}, {fmt(hi)}]")
        print("  注意：reaches_external 的人工一致性很低（κ=0.19），这一行只作参考，不作结论。")
        other["open_false_but_url_param"] = {"n": len(rows), "agreed": len(agreed), "yes": yes}

    # ---------------- 误报/漏报清单
    errors = []
    for i, c in resolved.items():
        b = key[i]["bucket"]
        kind = None
        if b in ("RO_A", "RO_B") and c["read_or_write"] == "write":
            kind = "命中(声明只读,规则标可疑,人工判write)"
        elif b in ("RO_A", "RO_B") and c["read_or_write"] == "read":
            kind = "误报(规则标可疑,人工判read)"
        elif b in ("RO_INTERNAL", "RO_C(对照)") and c["read_or_write"] == "write":
            kind = "漏报(规则没标可疑,人工判write)"
        if kind:
            d = desc.get(i, {})
            errors.append([kind, b, i, c["source"], d.get("tool_name", ""), d.get("description", ""),
                           c["read_or_write"], key[i].get("flags", ""), key[i].get("hint_pattern", "")])
    errors.sort(key=lambda r: (r[0], r[1]))
    with open(f"rule_errors_v1{suffix}.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["kind", "bucket", "sample_id", "source", "tool_name", "description",
                    "consensus_read_or_write", "flags", "hint_pattern"])
        w.writerows(errors)
    kc = Counter(e[0] for e in errors)
    print(f"\n误报/漏报清单：{dict(kc)} → rule_errors_v1{suffix}.csv")

    Path(f"rule_evaluation_v1{suffix}.json").write_text(json.dumps({
        "strata": table1, "estimates": results, "other_buckets": other,
        "notes": ["人工共识标签只依据名字、描述、参数，不是实际运行行为",
                  "抽样按来源分层并限制同一主机数量，区间为近似"],
    }, ensure_ascii=False, indent=2, default=lambda o: None if o != o else o), encoding="utf-8")
    print(f"输出：rule_evaluation_v1{suffix}.json, rule_errors_v1{suffix}.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
