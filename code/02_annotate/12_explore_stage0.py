#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 0 补充探索（只读本地文件，不联网，不执行任何 Server）。

输入：
  annotation_unified_v1.jsonl        （脚本 11 的输出）
  annotation_dataset_v3.jsonl        （云端原始导出，用于查重复冲突）
  local_annotation_dataset_v1.jsonl  （本地原始导出，用于查重复冲突）

输出：
  explore_summary_v1.json            汇总数字
  explore_contradictions_v1.csv      readOnly=true 且 destructive=true 的全部工具
  explore_suspicious_sample_v1.csv   readOnly=true 且 idempotent=false 的随机 50 个（固定随机种子）
  explore_dup_conflicts_v1.json      同键重复记录的差异明细

回答的问题：
  1. 云端 URL 是否集中在少数主机名下（多租户平台）？
  2. 重复最多的工具指纹有哪些？重复主要来自哪里？
  3. 同一个工具指纹出现在多个服务器时，annotation 是否一致？
  4. 去重（按“指纹 + hint 组合”）后，声明率会变成多少？
  5. 规范相关的条件声明率：readOnly=false/true 时 destructive、idempotent 的声明情况。
  6. 18 个“同键内容冲突”的重复记录到底差在哪里？
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

HINTS = ["readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"]
SHORT = {"readOnlyHint": "RO", "destructiveHint": "D",
         "idempotentHint": "I", "openWorldHint": "O"}


def read_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def h(obj) -> str:
    return hashlib.sha1(canonical(obj).encode("utf-8")).hexdigest()[:12]


def pattern(r: dict) -> str:
    return " ".join(
        f"{SHORT[k]}={'T' if r[k] is True else 'F' if r[k] is False else '-'}"
        for k in HINTS
    )


def pct(n, d):
    return f"{n / d:.1%}" if d else "n/a"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--unified", default="annotation_unified_v1.jsonl")
    p.add_argument("--cloud", default="annotation_dataset_v3.jsonl")
    p.add_argument("--local", default="local_annotation_dataset_v1.jsonl")
    p.add_argument("--seed", type=int, default=20260101)
    args = p.parse_args()

    rows = list(read_jsonl(Path(args.unified)))
    print(f"读入统一数据集：{len(rows)} 行")
    summary: dict = {}

    # ---------- 1. 云端主机名分布
    cloud = [r for r in rows if r["source"] == "cloud"]
    host_servers: dict[str, set] = defaultdict(set)
    host_tools: Counter = Counter()
    for r in cloud:
        host = urlparse(r["server_url"] or "").hostname or "<无>"
        host_servers[host].add(r["server_id"])
        host_tools[host] += 1
    top_hosts = sorted(host_servers.items(), key=lambda kv: -len(kv[1]))[:15]
    print("\n[1] 云端：URL 数最多的主机名（前 15）")
    for host, servers in top_hosts:
        print(f"  {host}: {len(servers)} 个 URL，{host_tools[host]} 个 Tool")
    multi = sum(1 for s in host_servers.values() if len(s) > 1)
    print(f"  共 {len(host_servers)} 个主机名，其中 {multi} 个下面有多个 URL")
    summary["cloud_hosts"] = {
        "distinct_hosts": len(host_servers),
        "hosts_with_multiple_urls": multi,
        "top": [(host, len(s), host_tools[host]) for host, s in top_hosts],
    }

    # ---------- 2. 重复最多的指纹
    fp_servers: dict[str, set] = defaultdict(set)
    fp_name: dict[str, str] = {}
    for r in rows:
        fp_servers[r["tool_fingerprint"]].add(r["server_id"])
        fp_name.setdefault(r["tool_fingerprint"], r["tool_name"])
    top_fp = sorted(fp_servers.items(), key=lambda kv: -len(kv[1]))[:10]
    print("\n[2] 重复最多的 Tool 指纹（前 10）")
    for fp, servers in top_fp:
        sample = sorted(servers)[:2]
        print(f"  {fp_name[fp]}: 出现在 {len(servers)} 个服务器，如 {sample}")
    buckets = Counter()
    for r in rows:
        n = len(fp_servers[r["tool_fingerprint"]])
        buckets["1 个服务器" if n == 1 else "2–5" if n <= 5
                else "6–50" if n <= 50 else ">50"] += 1
    print("  按“该工具出现在几个服务器”划分的行数：", dict(buckets))
    summary["fingerprint_replication"] = {
        "top": [(fp_name[fp], len(s)) for fp, s in top_fp],
        "row_buckets": dict(buckets),
    }

    # ---------- 3. 相同指纹的 annotation 是否一致
    fp_patterns: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if len(fp_servers[r["tool_fingerprint"]]) > 1:
            fp_patterns[r["tool_fingerprint"]][pattern(r)] += 1
    inconsistent = {fp: c for fp, c in fp_patterns.items() if len(c) > 1}
    print(f"\n[3] 出现在多个服务器的指纹 {len(fp_patterns)} 种，"
          f"其中 annotation 组合不一致的 {len(inconsistent)} 种 "
          f"({pct(len(inconsistent), len(fp_patterns))})")
    for fp, c in list(inconsistent.items())[:5]:
        print(f"  {fp_name[fp]}: {dict(c)}")
    summary["cross_server_consistency"] = {
        "shared_fingerprints": len(fp_patterns),
        "inconsistent": len(inconsistent),
    }

    # ---------- 4. 去重后的声明率
    print("\n[4] 声明率对比：按行 vs 按去重（指纹 + hint 组合）")
    summary["declared_rate_dedup"] = {}
    for src in ("cloud", "local", "all"):
        subset = rows if src == "all" else [r for r in rows if r["source"] == src]
        uniq = {(r["tool_fingerprint"], pattern(r)): r for r in subset}.values()
        uniq = list(uniq)
        line = {}
        print(f"  {src}: 行数 {len(subset)} → 去重后 {len(uniq)}")
        for k in HINTS:
            a = sum(isinstance(r[k], bool) for r in subset) / max(len(subset), 1)
            b = sum(isinstance(r[k], bool) for r in uniq) / max(len(uniq), 1)
            line[k] = {"row_level": round(a, 4), "dedup_level": round(b, 4)}
            print(f"    {k}: 按行 {a:.1%} / 去重后 {b:.1%}")
        summary["declared_rate_dedup"][src] = line

    # ---------- 5. 条件声明率
    print("\n[5] 条件声明率（全部数据，按行）")
    groups = {
        "readOnly=false": [r for r in rows if r["readOnlyHint"] is False],
        "readOnly=true": [r for r in rows if r["readOnlyHint"] is True],
        "readOnly 未声明": [r for r in rows if r["readOnlyHint"] is None],
    }
    summary["conditional_declared_rate"] = {}
    for name, g in groups.items():
        d = sum(isinstance(r["destructiveHint"], bool) for r in g)
        i = sum(isinstance(r["idempotentHint"], bool) for r in g)
        o = sum(isinstance(r["openWorldHint"], bool) for r in g)
        print(f"  {name}（{len(g)} 个）：destructive 声明 {pct(d, len(g))}，"
              f"idempotent 声明 {pct(i, len(g))}，openWorld 声明 {pct(o, len(g))}")
        summary["conditional_declared_rate"][name] = {
            "n": len(g), "destructive": d, "idempotent": i, "openWorld": o}

    # ---------- 6. 导出需要人工查看的清单
    contradictions = [r for r in rows if r["conflict_readonly_destructive"]]
    with Path("explore_contradictions_v1.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "server_id", "tool_name", "description", "pattern"])
        for r in contradictions:
            w.writerow([r["source"], r["server_id"], r["tool_name"],
                        (r["description"] or "")[:300], pattern(r)])
    suspicious = [r for r in rows if r["suspicious_readonly_not_idempotent"]]
    random.Random(args.seed).shuffle(suspicious)
    with Path("explore_suspicious_sample_v1.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "server_id", "tool_name", "description", "pattern"])
        for r in suspicious[:50]:
            w.writerow([r["source"], r["server_id"], r["tool_name"],
                        (r["description"] or "")[:300], pattern(r)])
    print(f"\n[6] 已导出自相矛盾 {len(contradictions)} 个、可疑样本 {min(50, len(suspicious))} 个，供人工查看")

    # ---------- 7. 同键重复记录的差异
    seen: dict[tuple, dict] = {}
    dup_report = []
    for source, path in (("cloud", Path(args.cloud)), ("local", Path(args.local))):
        if not path.exists():
            continue
        for row in read_jsonl(path):
            if not row.get("tool_name"):
                continue
            sid = (row.get("server_url") if source == "cloud"
                   else f"{row.get('package_registry')}:{row.get('package_identifier')}")
            key = (source, sid, row.get("server_version"), row.get("tool_name"))
            sig = {"description": h(row.get("description")),
                   "input_schema": h(row.get("input_schema")),
                   "annotations": h(row.get("annotations"))}
            if key in seen:
                diffs = [k for k in sig if sig[k] != seen[key][k]]
                dup_report.append({"key": list(key), "identical": not diffs,
                                   "differs_in": diffs})
            else:
                seen[key] = sig
    conflicts = [d for d in dup_report if not d["identical"]]
    diff_counter = Counter(tuple(d["differs_in"]) for d in conflicts)
    print(f"\n[7] 同键重复 {len(dup_report)} 条，其中内容不同 {len(conflicts)} 条")
    for k, v in diff_counter.most_common():
        print(f"  差异字段 {list(k)}: {v}")
    Path("explore_dup_conflicts_v1.json").write_text(
        json.dumps(dup_report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["duplicate_keys"] = {
        "total": len(dup_report), "conflicting": len(conflicts),
        "differs_in": {",".join(k): v for k, v in diff_counter.items()}}

    Path("explore_summary_v1.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n输出：explore_summary_v1.json, explore_contradictions_v1.csv, "
          "explore_suspicious_sample_v1.csv, explore_dup_conflicts_v1.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
