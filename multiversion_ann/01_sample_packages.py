#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抽样多版本实验包：优先「probe 时已有非空 annotations」的 npm 包，
并过滤多 bin；版本仍来自 npm view。
"""
from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path

PACKAGE_CANDIDATES = Path("package_candidates.json")  # 仅作备用名列表
PROBE_JSONL = Path("local_npm_probe_results_v1.jsonl")  # 主筛选：list 成功 + annotations
# 可选：动态结果，用于偏置「曾观察到非 no_event」的包
DYNAMIC_JSONL = Path("round3_dynamic_results_v1.jsonl")  # 不存在则忽略；也可改 round2/3 合并路径

OUT = Path("multiversion_ann/sample_packages_v1.json")
N_PKG = 30
RNG = random.Random(42)
NPM_TIMEOUT = 60


def annotations_nonempty(tool: dict) -> bool:
    ann = tool.get("annotations")
    if not isinstance(ann, dict) or not ann:
        return False
    # 至少一个 hint 不是 None（有的实现会显式写 false）
    for k in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
        if k in ann and ann.get(k) is not None:
            return True
    # 或 annotations 里还有其他非空键
    return any(v is not None and v != "" for v in ann.values())


def load_packages_with_annotations(probe_path: Path) -> dict[str, dict]:
    """
    返回 {package_identifier: {n_tools, n_annotated, sample_version}}
    只统计 status=success 且至少 1 个 tool 有非空 annotations 的包。
    """
    out: dict[str, dict] = {}
    if not probe_path.exists():
        raise SystemExit(f"missing probe file: {probe_path}")

    for line in probe_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if o.get("status") != "success":
            continue
        ident = (o.get("identifier") or "").strip()
        if not ident:
            continue
        tools = o.get("tools") or []
        n_ann = sum(1 for t in tools if isinstance(t, dict) and annotations_nonempty(t))
        if n_ann <= 0:
            continue
        prev = out.get(ident)
        # 保留 annotated 更多的那次 probe
        if prev is None or n_ann > prev["n_annotated"]:
            out[ident] = {
                "n_tools": len(tools),
                "n_annotated": n_ann,
                "sample_version": o.get("packageVersion") or o.get("version"),
            }
    return out


def load_dynamic_boost(path: Path) -> set[str]:
    """曾出现非 no_event 动态类的包（提高抽中概率，不是硬过滤）。"""
    boost: set[str] = set()
    if not path.exists():
        return boost
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        ident = (o.get("identifier") or o.get("package") or "").strip()
        dyn = o.get("dynamic_class")
        if ident and dyn and dyn not in ("no_event", None):
            boost.add(ident)
    return boost


def npm_versions(name: str) -> list[str]:
    try:
        r = subprocess.run(
            ["npm", "view", name, "versions", "--json"],
            capture_output=True, text=True, timeout=NPM_TIMEOUT,
        )
        if r.returncode != 0:
            return []
        data = json.loads(r.stdout)
        if isinstance(data, str):
            data = [data]
        if not isinstance(data, list):
            return []
        out = []
        for v in data:
            vl = str(v).lower()
            if any(x in vl for x in ("alpha", "beta", "rc", "next", "canary", "dev")):
                continue
            out.append(str(v))
        return out
    except Exception:
        return []


def pick_three(versions: list[str]) -> list[str]:
    if not versions:
        return []
    if len(versions) <= 3:
        return versions[:]
    return [versions[-3], versions[-2], versions[-1]]


def bin_is_unique(name: str, version: str) -> bool:
    try:
        r = subprocess.run(
            ["npm", "view", f"{name}@{version}", "bin", "--json"],
            capture_output=True, text=True, timeout=NPM_TIMEOUT,
        )
        if r.returncode != 0:
            return False
        text = (r.stdout or "").strip()
        if not text or text in ("null", "{}"):
            return False
        data = json.loads(text)
        if isinstance(data, str) and data.strip():
            return True
        if isinstance(data, dict) and data:
            targets = sorted({str(v) for v in data.values() if v is not None and str(v).strip()})
            return len(targets) == 1
        return False
    except Exception:
        return False


def package_ok_bins(name: str, versions: list[str]) -> bool:
    return bool(versions) and all(bin_is_unique(name, v) for v in versions)


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)

    ann_pkgs = load_packages_with_annotations(PROBE_JSONL)
    print(f"probe packages with ≥1 annotated tool: {len(ann_pkgs)}")

    boost = load_dynamic_boost(DYNAMIC_JSONL)
    print(f"dynamic boost packages (non no_event history): {len(boost)}")

    # 排序：先 boost，再按 n_annotated 降序，再打散同层
    names = list(ann_pkgs.keys())
    RNG.shuffle(names)
    names.sort(
        key=lambda n: (
            0 if n in boost else 1,
            -ann_pkgs[n]["n_annotated"],
            -ann_pkgs[n]["n_tools"],
        )
    )

    selected = []
    stats = {
        "skipped_npm_view": 0,
        "skipped_few_versions": 0,
        "skipped_ambiguous_bin": 0,
    }

    for n in names:
        if len(selected) >= N_PKG:
            break
        vs = npm_versions(n)
        if len(vs) < 2:
            if not vs:
                stats["skipped_npm_view"] += 1
            else:
                stats["skipped_few_versions"] += 1
            continue
        picked = pick_three(vs)
        if not package_ok_bins(n, picked):
            stats["skipped_ambiguous_bin"] += 1
            print(f"SKIP bin {n} -> {picked}")
            continue
        meta = ann_pkgs[n]
        selected.append({
            "package": n,
            "versions": picked,
            "n_versions_available": len(vs),
            "probe_n_annotated": meta["n_annotated"],
            "probe_n_tools": meta["n_tools"],
            "dynamic_boost": n in boost,
        })
        print(
            f"OK {n} ann={meta['n_annotated']}/{meta['n_tools']} "
            f"boost={n in boost} -> {picked}"
        )

    doc = {
        "n": len(selected),
        "source_probe": str(PROBE_JSONL),
        "filter": "probe_success_with_annotations + unique_bin + multi_version",
        "packages": selected,
        "stats": stats,
    }
    OUT.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    print("wrote", OUT, "n=", len(selected))
    print("stats", stats)
    if len(selected) < 10:
        print(
            "WARN: annotated multi-version unique-bin pool is small; "
            "consider lowering filters or increasing probe coverage."
        )


if __name__ == "__main__":
    main()