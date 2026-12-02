#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 0：合并并清洗云端与本地两份 annotation 数据集。

输入（默认文件名与你之前脚本的输出一致）：
  annotation_dataset_v3.jsonl          云端（脚本 7 输出）
  local_annotation_dataset_v1.jsonl    本地（脚本 10 输出）
可选的补充输入（用于补上 repository、包版本；文件不存在则跳过）：
  probe_success_v3.jsonl               云端探测成功记录（脚本 6 输出）
  local_probe_queue_v1.json            本地候选队列（脚本 8 输出）

输出：
  annotation_unified_v1.jsonl   统一字段、已去重的 Tool 级数据集
  annotation_unified_v1.csv     不含长文本字段的精简版，方便用 Excel / pandas 查看
  annotation_stats_v1.json      描述性统计

本脚本做了什么：
  1. 不再使用旧数据里的 state / annotation_fields / sdk_annotations_field_set /
     raw_wire_verified，而是直接从原始 annotations 对象重新计算。
  2. “已声明”的定义：hint 的取值是布尔值（true/false）。
     null、缺失、非布尔值都算“未声明”。
     原因：SDK 导出时会给所有未设置的字段填 null，所以“key 存在”不代表服务器声明过。
  3. 按 (来源, 服务器标识, 版本, 工具名) 去重。
  4. 计算内部矛盾标记，并给每个工具一个 fingerprint，便于后面识别 fork / 重复工具。

不会联网，不会执行任何 MCP Server。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterator

HINTS = ["readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"]
SHORT = {
    "readOnlyHint": "RO",
    "destructiveHint": "D",
    "idempotentHint": "I",
    "openWorldHint": "O",
}
KNOWN_ANNOTATION_KEYS = set(HINTS) | {"title"}


# ------------------------------------------------------------------ 工具函数

def read_jsonl(path: Path) -> Iterator[dict]:
    with path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                print(f"警告：{path.name} 第 {line_no} 行不是有效 JSON，已跳过")
                continue
            if isinstance(obj, dict):
                yield obj


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def short_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def pct(n: int, d: int) -> str:
    return f"{n / d:.1%}" if d else "n/a"


# ------------------------------------------------------------------ 补充信息

def load_cloud_enrichment(path: Path) -> dict[str, dict]:
    """url -> {repository, registry_names}"""
    result: dict[str, dict] = {}
    if not path.exists():
        print(f"提示：未找到 {path.name}，云端数据将不补充 repository")
        return result
    for rec in read_jsonl(path):
        url = rec.get("url")
        records = rec.get("server_records") or []
        if not url:
            continue
        repos = [r.get("repository") for r in records
                 if isinstance(r, dict) and r.get("repository") not in (None, "无")]
        names = sorted({r.get("name") for r in records
                        if isinstance(r, dict) and r.get("name")})
        result[url] = {
            "repository": repos[0] if repos else None,
            "registry_names": names,
        }
    print(f"云端补充信息：{len(result)} 个 URL")
    return result


def load_local_enrichment(path: Path) -> dict[tuple, dict]:
    """(candidate_name, candidate_version, identifier) -> {repository, package_version}"""
    result: dict[tuple, dict] = {}
    if not path.exists():
        print(f"提示：未找到 {path.name}，本地数据将不补充 repository / 包版本")
        return result
    queue = json.loads(path.read_text(encoding="utf-8"))
    for row in queue:
        if not isinstance(row, dict):
            continue
        key = (row.get("candidate_name"), row.get("candidate_version"),
               row.get("identifier"))
        # 同一个 key 有多个配置时，保留第一个
        result.setdefault(key, {
            "repository": row.get("repository"),
            "package_version": row.get("packageVersion"),
        })
    print(f"本地补充信息：{len(result)} 个包配置")
    return result


# ------------------------------------------------------------------ 规范化

def parse_annotations(ann: Any) -> dict:
    is_dict = isinstance(ann, dict)
    hints: dict[str, bool | None] = {}
    invalid: list[str] = []

    for h in HINTS:
        v = ann.get(h) if is_dict else None
        if isinstance(v, bool):
            hints[h] = v
        else:
            hints[h] = None
            if v is not None:          # 有值但不是布尔，例如字符串 "true"
                invalid.append(h)

    title = ann.get("title") if is_dict else None
    if not isinstance(title, str):
        title = None

    extra = sorted(k for k, v in ann.items()
                   if k not in KNOWN_ANNOTATION_KEYS and v is not None) if is_dict else []

    return {
        "has_annotations_object": is_dict,
        # 旧口径：字典非空就算有 annotation（会被全 null 的字典高估），仅用于对比
        "old_style_nonempty": is_dict and len(ann) > 0,
        "title": title,
        "hints": hints,
        "invalid_hint_fields": invalid,
        "extra_annotation_keys": extra,
    }


def normalize(row: dict, source: str,
              cloud_enrich: dict, local_enrich: dict) -> dict:
    ann_info = parse_annotations(row.get("annotations"))
    hints = ann_info["hints"]

    server_url = row.get("server_url")
    pkg_registry = row.get("package_registry")
    pkg_identifier = row.get("package_identifier")

    if source == "cloud":
        server_id = server_url
        extra = cloud_enrich.get(server_url or "", {})
        repository = extra.get("repository")
        registry_names = extra.get("registry_names")
        package_version = None
        transport = "streamable-http"
    else:
        server_id = f"{pkg_registry}:{pkg_identifier}"
        extra = local_enrich.get(
            (row.get("server_name"), row.get("server_version"), pkg_identifier), {})
        repository = extra.get("repository")
        registry_names = [row.get("server_name")] if row.get("server_name") else None
        package_version = extra.get("package_version")
        transport = row.get("transport_type") or "stdio"

    description = row.get("description")
    input_schema = row.get("input_schema")
    tool_name = row.get("tool_name")

    fingerprint = short_hash(
        f"{tool_name}\n{description or ''}\n{canonical(input_schema)}"
    )

    declared_count = sum(v is not None for v in hints.values())

    return {
        "source": source,
        "server_id": server_id,
        "server_name": row.get("server_name"),
        "server_version": row.get("server_version"),
        "server_url": server_url,
        "package_registry": pkg_registry,
        "package_identifier": pkg_identifier,
        "package_version": package_version,
        "transport_type": transport,
        "repository": repository,
        "registry_names": registry_names,
        "tool_name": tool_name,
        "description": description,
        "input_schema": input_schema,
        "title": ann_info["title"],
        "readOnlyHint": hints["readOnlyHint"],
        "destructiveHint": hints["destructiveHint"],
        "idempotentHint": hints["idempotentHint"],
        "openWorldHint": hints["openWorldHint"],
        "annotations_raw": row.get("annotations"),
        "has_annotations_object": ann_info["has_annotations_object"],
        "declared_hint_count": declared_count,
        "invalid_hint_fields": ann_info["invalid_hint_fields"],
        "extra_annotation_keys": ann_info["extra_annotation_keys"],
        # 规范说明 destructive 只在 readOnly=false 时有意义，两者同时为 true 自相矛盾
        "conflict_readonly_destructive": (
            hints["readOnlyHint"] is True and hints["destructiveHint"] is True
        ),
        # 只读工具声明“非幂等”不算严格矛盾，但很可疑，单独标出
        "suspicious_readonly_not_idempotent": (
            hints["readOnlyHint"] is True and hints["idempotentHint"] is False
        ),
        "tool_fingerprint": fingerprint,
        "_old_style_nonempty": ann_info["old_style_nonempty"],   # 统计后删除
    }


# ------------------------------------------------------------------ 统计

def hint_pattern(r: dict) -> str:
    parts = []
    for h in HINTS:
        v = r[h]
        parts.append(f"{SHORT[h]}={'T' if v is True else 'F' if v is False else '-'}")
    return " ".join(parts)


def compute_stats(rows: list[dict], raw_counts: dict, dup_info: dict) -> dict:
    stats: dict[str, Any] = {
        "input_rows": raw_counts,
        "after_dedup_rows": len(rows),
        "duplicate_rows_removed": dup_info["removed"],
        "conflicting_duplicates": dup_info["conflicting"],
    }

    def block(subset: list[dict]) -> dict:
        n = len(subset)
        servers = {r["server_id"] for r in subset}
        out: dict[str, Any] = {
            "tools": n,
            "servers": len(servers),
            "unique_tool_fingerprints": len({r["tool_fingerprint"] for r in subset}),
            "annotation_coverage": {
                "旧口径(字典非空)": sum(r["_old_style_nonempty"] for r in subset),
                "有 annotations 对象": sum(r["has_annotations_object"] for r in subset),
                "至少声明 1 个 hint": sum(r["declared_hint_count"] >= 1 for r in subset),
                "四个 hint 全声明": sum(r["declared_hint_count"] == 4 for r in subset),
            },
            "per_hint": {},
            "top_patterns": Counter(hint_pattern(r) for r in subset).most_common(10),
            "conflict_readonly_destructive": sum(r["conflict_readonly_destructive"] for r in subset),
            "suspicious_readonly_not_idempotent": sum(r["suspicious_readonly_not_idempotent"] for r in subset),
            "tools_with_invalid_hint_types": sum(bool(r["invalid_hint_fields"]) for r in subset),
            "extra_annotation_keys": dict(Counter(
                k for r in subset for k in r["extra_annotation_keys"]).most_common(10)),
        }
        for h in HINTS:
            t = sum(r[h] is True for r in subset)
            f = sum(r[h] is False for r in subset)
            out["per_hint"][h] = {
                "declared": t + f,
                "declared_rate": round((t + f) / n, 4) if n else None,
                "true": t,
                "false": f,
            }

        # 按服务器聚合，避免工具很多的服务器主导整体比例
        by_server: dict[str, list[dict]] = defaultdict(list)
        for r in subset:
            by_server[r["server_id"]].append(r)
        sizes = sorted((len(v) for v in by_server.values()), reverse=True)
        out["per_server"] = {
            "tools_per_server_median": statistics.median(sizes) if sizes else None,
            "tools_per_server_max": sizes[0] if sizes else None,
            "top5_servers_share_of_tools": round(sum(sizes[:5]) / n, 4) if n else None,
            "servers_with_any_declared_hint": sum(
                any(x["declared_hint_count"] >= 1 for x in v) for v in by_server.values()),
            "servers_all_tools_declared_something": sum(
                all(x["declared_hint_count"] >= 1 for x in v) for v in by_server.values()),
        }
        return out

    stats["cloud"] = block([r for r in rows if r["source"] == "cloud"])
    stats["local"] = block([r for r in rows if r["source"] == "local"])
    stats["all"] = block(rows)

    # fork / 重复工具：同一个 fingerprint 出现在多个服务器
    fp_servers: dict[str, set] = defaultdict(set)
    for r in rows:
        fp_servers[r["tool_fingerprint"]].add(r["server_id"])
    shared = {fp: s for fp, s in fp_servers.items() if len(s) > 1}
    stats["shared_tool_fingerprints"] = {
        "fingerprints_in_multiple_servers": len(shared),
        "rows_affected": sum(
            1 for r in rows if r["tool_fingerprint"] in shared),
    }

    stats["note"] = (
        "已声明 = hint 取值为布尔值。null/缺失/非布尔均算未声明。"
        "数据来自 MCP Python SDK 的解析结果，未与原始协议报文逐字段核对。"
    )
    return stats


def print_report(stats: dict) -> None:
    print("\n" + "=" * 62)
    print("阶段 0 清洗与描述统计")
    print("=" * 62)
    print(f"输入行数：{stats['input_rows']}")
    print(f"去重后：{stats['after_dedup_rows']}  "
          f"(去掉重复 {stats['duplicate_rows_removed']}，"
          f"其中内容冲突 {stats['conflicting_duplicates']})")

    for name in ("cloud", "local", "all"):
        b = stats[name]
        n = b["tools"]
        label = {"cloud": "云端", "local": "本地", "all": "合计"}[name]
        print(f"\n--- {label}：{n} 个 Tool，{b['servers']} 个服务器，"
              f"{b['unique_tool_fingerprints']} 个不同 Tool 指纹 ---")
        if not n:
            continue
        cov = b["annotation_coverage"]
        print("annotation 覆盖（对比新旧口径）：")
        for k, v in cov.items():
            print(f"  {k}: {v} ({pct(v, n)})")
        print("各 hint 声明情况：")
        for h, d in b["per_hint"].items():
            print(f"  {h}: 声明 {d['declared']} ({pct(d['declared'], n)})，"
                  f"true={d['true']}，false={d['false']}")
        print("最常见的声明组合（T=true F=false -=未声明）：")
        for pat, c in b["top_patterns"][:6]:
            print(f"  {pat}: {c} ({pct(c, n)})")
        print(f"自相矛盾 readOnly=true 且 destructive=true：{b['conflict_readonly_destructive']}")
        print(f"可疑 readOnly=true 且 idempotent=false：{b['suspicious_readonly_not_idempotent']}")
        print(f"hint 类型异常的 Tool：{b['tools_with_invalid_hint_types']}")
        ps = b["per_server"]
        print(f"每服务器 Tool 数：中位数 {ps['tools_per_server_median']}，"
              f"最大 {ps['tools_per_server_max']}，"
              f"前 5 大服务器占 {ps['top5_servers_share_of_tools']:.1%}")
        print(f"至少有一个 Tool 声明了 hint 的服务器：{ps['servers_with_any_declared_hint']}/{b['servers']}")
        print(f"所有 Tool 都声明了 hint 的服务器：{ps['servers_all_tools_declared_something']}/{b['servers']}")

    sh = stats["shared_tool_fingerprints"]
    print(f"\n出现在多个服务器中的相同 Tool：{sh['fingerprints_in_multiple_servers']} 种，"
          f"涉及 {sh['rows_affected']} 行（可能是 fork 或同一实现的多个发布）")


# ------------------------------------------------------------------ 主流程

CSV_FIELDS = [
    "source", "server_id", "server_name", "server_version", "package_registry",
    "package_identifier", "package_version", "repository", "tool_name", "title",
    "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint",
    "declared_hint_count", "conflict_readonly_destructive",
    "suspicious_readonly_not_idempotent", "tool_fingerprint",
]


def main() -> int:
    p = argparse.ArgumentParser(description="阶段 0：合并并清洗 annotation 数据集")
    p.add_argument("--cloud", default="annotation_dataset_v3.jsonl")
    p.add_argument("--local", default="local_annotation_dataset_v1.jsonl")
    p.add_argument("--cloud-probe", default="probe_success_v3.jsonl")
    p.add_argument("--local-queue", default="local_probe_queue_v1.json")
    p.add_argument("--out", default="annotation_unified_v1.jsonl")
    p.add_argument("--csv", default="annotation_unified_v1.csv")
    p.add_argument("--stats", default="annotation_stats_v1.json")
    args = p.parse_args()

    cloud_path, local_path = Path(args.cloud), Path(args.local)
    if not cloud_path.exists() and not local_path.exists():
        raise SystemExit("两份输入文件都不存在，请检查路径")

    cloud_enrich = load_cloud_enrichment(Path(args.cloud_probe))
    local_enrich = load_local_enrichment(Path(args.local_queue))

    raw_counts = {"cloud": 0, "local": 0}
    seen: dict[tuple, dict] = {}
    removed = 0
    conflicting = 0

    for source, path in (("cloud", cloud_path), ("local", local_path)):
        if not path.exists():
            print(f"提示：未找到 {path}，跳过 {source}")
            continue
        for row in read_jsonl(path):
            raw_counts[source] += 1
            if not row.get("tool_name"):
                continue
            rec = normalize(row, source, cloud_enrich, local_enrich)
            key = (rec["source"], rec["server_id"], rec["server_version"], rec["tool_name"])
            if key in seen:
                removed += 1
                old = seen[key]
                same = (old["tool_fingerprint"] == rec["tool_fingerprint"]
                        and canonical(old["annotations_raw"]) == canonical(rec["annotations_raw"]))
                if not same:
                    conflicting += 1
                continue
            seen[key] = rec

    rows = list(seen.values())
    stats = compute_stats(
        rows, raw_counts, {"removed": removed, "conflicting": conflicting})

    for r in rows:
        r.pop("_old_style_nonempty", None)

    with Path(args.out).open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    with Path(args.csv).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    Path(args.stats).write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    print_report(stats)
    print(f"\n输出：{args.out}\n      {args.csv}\n      {args.stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
