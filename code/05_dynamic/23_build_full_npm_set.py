#!/usr/bin/env python3
"""
23_build_full_npm_set.py  (fixed declared extraction)
"""
from __future__ import annotations
import json
import argparse
from pathlib import Path
from collections import Counter

def load_jsonl(path: Path):
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows

def extract_npm(row: dict):
    name = (
        row.get("package_identifier")
        or row.get("package_name")
        or row.get("identifier")
        or ""
    )
    version = (
        row.get("package_version")
        or row.get("version")
        or row.get("server_version")
        or ""
    )
    name = str(name or "").strip()
    version = str(version or "").strip()
    if name.startswith("npm:"):
        name = name[4:]
    return name, version

def get_declared(row: dict):
    """unified 里 hint 在顶层；同时兼容嵌套写法。"""
    # 优先顶层
    ro = row.get("readOnlyHint")
    de = row.get("destructiveHint")
    ide = row.get("idempotentHint")
    op = row.get("openWorldHint")

    # 兼容嵌套
    ann = row.get("annotations_raw") or row.get("annotations") or row.get("declared") or {}
    if isinstance(ann, dict):
        if ro is None:
            ro = ann.get("readOnlyHint", ann.get("read_only_hint"))
        if de is None:
            de = ann.get("destructiveHint", ann.get("destructive_hint"))
        if ide is None:
            ide = ann.get("idempotentHint", ann.get("idempotent_hint"))
        if op is None:
            op = ann.get("openWorldHint", ann.get("open_world_hint"))

    return {
        "readOnlyHint": ro,
        "destructiveHint": de,
        "idempotentHint": ide,
        "openWorldHint": op,
    }

def get_schema(row: dict):
    return row.get("input_schema") or row.get("inputSchema") or {}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--unified", default="annotation_unified_v1.jsonl")
    parser.add_argument("--npm-ok", default="local_npm_probe_results_v1.jsonl")
    parser.add_argument("--max-tools-per-pkg", type=int, default=3)
    parser.add_argument("--only-with-package", action="store_true", default=True,
                        help="只保留有 package_identifier 的记录（默认开启）")
    parser.add_argument("--out-prefix", default="expanded_npm")
    args = parser.parse_args()

    unified_path = Path(args.unified)
    npm_ok_path = Path(args.npm_ok)

    print("加载 unified ...")
    rows = load_jsonl(unified_path)
    print(f"  unified 记录数: {len(rows)}")

    ok_keys = set()
    if npm_ok_path.exists():
        print(f"加载 npm ok 列表: {npm_ok_path}")
        for r in load_jsonl(npm_ok_path):
            n, v = extract_npm(r)
            if n:
                ok_keys.add((n, v))
                ok_keys.add((n, ""))
        print(f"  npm ok 键数量: {len(ok_keys)}")
    else:
        print("  警告: 未找到 npm ok 列表")

    items = []
    pkg_tool_count = Counter()
    seen = set()
    stats = Counter()

    for row in rows:
        name, version = extract_npm(row)

        # 必须有 npm 包名
        if not name:
            stats["skip_no_package"] += 1
            continue

        # 用 npm ok 列表过滤（只保留探测成功、能跑的包）
        if ok_keys and (name, version) not in ok_keys and (name, "") not in ok_keys:
            stats["skip_not_in_ok"] += 1
            continue

        tool_name = row.get("tool_name") or ""
        if not tool_name:
            stats["skip_no_tool"] += 1
            continue

        key = (name, version, tool_name)
        if key in seen:
            stats["skip_dup"] += 1
            continue
        if pkg_tool_count[(name, version)] >= args.max_tools_per_pkg:
            stats["skip_cap"] += 1
            continue

        seen.add(key)
        pkg_tool_count[(name, version)] += 1

        declared = get_declared(row)
        items.append({
            "identifier": name,
            "package_identifier": name,
            "version": version,
            "tool_name": tool_name,
            "description": row.get("description") or "",
            "input_schema": get_schema(row),
            "declared": declared,
            "human": None,
            "bucket": row.get("bucket") or "unlabeled_npm",
            "source": row.get("source") or "",
            "server_name": row.get("server_name") or "",
            "transport_type": row.get("transport_type") or "",
        })

    packages = sorted(pkg_tool_count.keys())
    out_stats = {
        "package_count": len(packages),
        "tool_count": len(items),
        **{k: int(v) for k, v in stats.items()},
    }

    Path(f"{args.out_prefix}_packages_v1.json").write_text(
        json.dumps({
            "packages": [
                {"name": n, "version": v, "tool_count": pkg_tool_count[(n, v)]}
                for n, v in packages
            ],
            "stats": out_stats,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    Path(f"{args.out_prefix}_tools_v1.json").write_text(
        json.dumps({"items": items, "stats": out_stats}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n========== 构建完成 ==========")
    print(f"包数: {len(packages)}")
    print(f"工具数: {len(items)}")
    print(f"跳过统计: {dict(stats)}")

    ro = Counter(str(it["declared"].get("readOnlyHint")) for it in items)
    print(f"readOnlyHint 分布: {dict(ro)}")
    de = Counter(str(it["declared"].get("destructiveHint")) for it in items)
    print(f"destructiveHint 分布: {dict(de)}")
    print(f"输出: {args.out_prefix}_packages_v1.json / {args.out_prefix}_tools_v1.json")

if __name__ == "__main__":
    main()