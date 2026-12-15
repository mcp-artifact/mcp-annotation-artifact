#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨版本对比 tools/list 注解与（有限的）动态类别。"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

RUNS = Path("out_multiversion/multiversion_runs_v1.jsonl")
OUT = Path("out_multiversion/multiversion_diff_summary.json")


def iter_runs(runs: Path):
    """Yield parsed rows from the single file, or from its split parts.

    Some hosting services cap a single file at 8 MB, so the runs file also
    ships as `multiversion_runs_v1.jsonl.part-NN`. Reading the parts in order
    is equivalent to reading the whole file.
    """
    if runs.exists():
        sources = [runs]
    else:
        parts = sorted(runs.parent.glob(runs.name + ".part-*"))
        if not parts:
            raise SystemExit(
                f"missing {runs} and no split parts found next to it"
            )
        sources = parts
    for p in sources:
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                yield json.loads(line)


def norm_schema(s) -> str | None:
    try:
        return hashlib.sha256(
            json.dumps(s, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:16]
    except Exception:
        return None


def hints_tuple(t: dict) -> tuple:
    return (
        t.get("readOnlyHint"),
        t.get("destructiveHint"),
        t.get("idempotentHint"),
        t.get("openWorldHint"),
    )


def main():
    by_pkg: dict[str, list] = defaultdict(list)
    for r in iter_runs(RUNS):
        by_pkg[r["package"]].append(r)

    status_pkg = Counter()
    tool_rows = []
    ann = Counter()
    dyn = Counter()

    n_pkg_multi_ok = 0
    n_pkg_single_ok = 0

    for pkg, runs in by_pkg.items():
        ok_runs = [r for r in runs if r.get("status") == "ok" and r.get("tools_list")]
        if len(ok_runs) >= 2:
            n_pkg_multi_ok += 1
        elif len(ok_runs) == 1:
            n_pkg_single_ok += 1
        else:
            status_pkg["no_ok"] += 1
            continue

        if len(ok_runs) < 2:
            continue

        # version -> tool_name -> ann / call
        by_tool: dict[str, dict] = defaultdict(dict)
        for r in ok_runs:
            calls = {c["tool_name"]: c for c in (r.get("calls") or [])}
            for t in r["tools_list"]:
                name = t.get("name")
                if not name:
                    continue
                by_tool[name][r["version"]] = {"ann": t, "call": calls.get(name)}

        for tname, ver_map in by_tool.items():
            if len(ver_map) < 2:
                continue
            versions = list(ver_map.keys())
            # 用排序后的首尾做摘要（版本字符串排序不完美，但可复现）
            versions_sorted = sorted(versions)
            v0, v1 = versions_sorted[0], versions_sorted[-1]
            a0 = ver_map[v0]["ann"]
            a1 = ver_map[v1]["ann"]

            h0, h1 = hints_tuple(a0), hints_tuple(a1)
            hint_changed = h0 != h1
            schema_changed = norm_schema(a0.get("inputSchema")) != norm_schema(a1.get("inputSchema"))
            desc_changed = (a0.get("description") or "") != (a1.get("description") or "")
            interface_changed = schema_changed or desc_changed

            if interface_changed:
                ann["interface_changed"] += 1
                if not hint_changed:
                    ann["interface_changed_hint_same"] += 1
                else:
                    ann["interface_changed_hint_changed"] += 1
            else:
                ann["interface_same"] += 1
                if hint_changed:
                    ann["interface_same_hint_changed"] += 1
                else:
                    ann["interface_same_hint_same"] += 1

            if hint_changed:
                ann["hint_changed"] += 1
            else:
                ann["hint_same"] += 1

            c0 = ver_map[v0].get("call") or {}
            c1 = ver_map[v1].get("call") or {}
            d0, d1 = c0.get("dynamic_class"), c1.get("dynamic_class")
            # 仅当两端都有 call 记录时比动态
            if d0 is not None and d1 is not None:
                if d0 == d1:
                    dyn["dynamic_same"] += 1
                else:
                    dyn["dynamic_changed"] += 1
                if (not hint_changed) and d0 != d1:
                    dyn["hint_same_dynamic_changed"] += 1
                if hint_changed and d0 == d1:
                    dyn["hint_changed_dynamic_same"] += 1

            tool_rows.append({
                "package": pkg,
                "tool": tname,
                "versions_compared": [v0, v1],
                "n_versions_present": len(ver_map),
                "hint_changed": hint_changed,
                "hints_first": h0,
                "hints_last": h1,
                "schema_changed": schema_changed,
                "desc_changed": desc_changed,
                "dynamic_first": d0,
                "dynamic_last": d1,
            })

    examples_interface_hint_same = [
        x for x in tool_rows
        if (x["schema_changed"] or x["desc_changed"]) and not x["hint_changed"]
    ][:30]
    examples_hint_changed = [x for x in tool_rows if x["hint_changed"]][:30]
    examples_dyn_changed = [
        x for x in tool_rows
        if x.get("dynamic_first") and x.get("dynamic_last")
        and x["dynamic_first"] != x["dynamic_last"]
    ][:30]

    summary = {
        "n_run_rows": sum(len(v) for v in by_pkg.values()),
        "n_packages": len(by_pkg),
        "n_packages_multi_ok": n_pkg_multi_ok,
        "n_packages_single_ok": n_pkg_single_ok,
        "n_tool_version_pairs": len(tool_rows),
        "annotation": dict(ann),
        "dynamic": dict(dyn),
        "examples_interface_changed_hint_same": examples_interface_hint_same,
        "examples_hint_changed": examples_hint_changed,
        "examples_dynamic_changed": examples_dyn_changed,
    }
    OUT.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "n_packages_multi_ok": n_pkg_multi_ok,
        "n_tool_version_pairs": len(tool_rows),
        "annotation": dict(ann),
        "dynamic": dict(dyn),
    }, indent=2, ensure_ascii=False))
    print("wrote", OUT)


if __name__ == "__main__":
    main()