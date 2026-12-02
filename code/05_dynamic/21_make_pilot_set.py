#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 4 试点清单生成器：只读本地文件，不联网，不执行任何代码。

把“已经人工标注过的本地 npm 工具”整理成试点清单，供 22_dynamic_pilot.py 使用。
每个工具带上：所在包与版本、inputSchema、声明的 hint、复核后的人工标签、必填环境变量名。

人工标签的修正顺序（与 18 号脚本一致）：
  共识标签 → 用 other 复核表（--recode）覆盖 → 子类型来自 write_subtype 表
  若给出盲审计表，则把审计时的重判结果也附在 human.audit_rw 里，供对照。

输入：
  annotation_unified_v1.jsonl          脚本 11（取 source=local 的行，得到包名、版本、schema）
  human_labels_consensus_v1.csv        脚本 16
  static_review_labeling_v1_a.csv      任意一份标注表（sample_id → server_id、tool_name）
  static_review_key_v1.csv             脚本 13 的答案表（分层）
  write_subtype_sheet_v1.csv           脚本 19
  other_review_sheet_v1.csv            脚本 20（可选）
  read_audit_sheet_v1.csv / read_audit_key_v1.csv   脚本 20（可选）
  local_probe_queue_v1.json            脚本 8（可选，用来取必填环境变量）
  npm_source_manifest_v1.jsonl         脚本 14（可选，用来检查 bin 入口）
输出：pilot_tools_v1.json
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

VALID_NEW = {"read", "unclear", "data", "action", "artifact", "transfer", "cache", "auth", "billing"}


def read_csv(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def opt_csv(path):
    return read_csv(path) if path and Path(path).exists() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--unified", default="annotation_unified_v1.jsonl")
    ap.add_argument("--consensus", default="human_labels_consensus_v1.csv")
    ap.add_argument("--labels", default="static_review_labeling_v1_a.csv")
    ap.add_argument("--key", default="static_review_key_v1.csv")
    ap.add_argument("--subtypes", default="write_subtype_sheet_v1.csv")
    ap.add_argument("--recode", default="other_review_sheet_v1.csv")
    ap.add_argument("--audit-sheet", default="read_audit_sheet_v1.csv")
    ap.add_argument("--audit-key", default="read_audit_key_v1.csv")
    ap.add_argument("--queue", default="local_probe_queue_v1.json")
    ap.add_argument("--manifest", default="npm_source_manifest_v1.jsonl")
    ap.add_argument("--out", default="pilot_tools_v1.json")
    args = ap.parse_args()

    consensus = {r["sample_id"]: r for r in read_csv(args.consensus)}
    labels = {r["sample_id"]: r for r in read_csv(args.labels)}
    key = {r["sample_id"]: r for r in read_csv(args.key)}
    sub = {r["sample_id"]: (r.get("write_subtype") or "").strip().lower()
           for r in (opt_csv(args.subtypes) or [])}

    recode = {}
    rows = opt_csv(args.recode)
    if rows:
        for r in rows:
            v = (r.get("new_label") or "").strip().lower()
            if v in VALID_NEW:
                recode[r["sample_id"]] = v
        print(f"other 复核表：{len(recode)} 行有效")
    else:
        print("提示：没有找到 other 复核表，将使用共识标签原值（其中 other 会保留为 write）")

    audit = {}
    a_sheet, a_key = opt_csv(args.audit_sheet), opt_csv(args.audit_key)
    if a_sheet and a_key:
        akey = {r["audit_id"]: r["sample_id"] for r in a_key}
        for r in a_sheet:
            v = (r.get("careful_read_or_write") or "").strip().lower()
            if v and r["audit_id"] in akey:
                audit[akey[r["audit_id"]]] = v

    # 本地工具索引
    local_rows = {}
    with open(args.unified, "r", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("source") == "local" and r.get("package_registry") == "npm":
                local_rows.setdefault((r["server_id"], r["tool_name"]), r)

    env_by_pkg = {}
    if Path(args.queue).exists():
        for row in json.loads(Path(args.queue).read_text(encoding="utf-8")):
            if isinstance(row, dict) and row.get("identifier"):
                req = [{"name": e.get("name"), "format": e.get("format"), "choices": e.get("choices")}
                       for e in (row.get("environmentVariables") or [])
                       if isinstance(e, dict) and e.get("isRequired") is True and e.get("name")]
                env_by_pkg.setdefault((row["identifier"], row.get("packageVersion")), req)

    bins = {}
    if Path(args.manifest).exists():
        for line in open(args.manifest, encoding="utf-8"):
            try:
                m = json.loads(line)
                bins[(m["identifier"], m["requested_version"])] = m
            except (json.JSONDecodeError, KeyError):
                pass

    items, missing = [], Counter()
    for sid, c in consensus.items():
        if c.get("source") != "local" or c.get("how") == "unresolved":
            continue
        lab = labels.get(sid)
        if not lab:
            missing["no_labeling_row"] += 1
            continue
        u = local_rows.get((lab["server_id"], lab["tool_name"]))
        if not u:
            missing["not_in_unified_local_npm"] += 1
            continue
        rw = c["read_or_write"]
        st = sub.get(sid, "") if rw == "write" else ""
        if sid in recode:
            v = recode[sid]
            if v in ("read", "unclear"):
                rw, st = v, ""
            else:
                rw, st = "write", v
        ident, ver = u["package_identifier"], u["package_version"]
        items.append({
            "sample_id": sid, "server_id": u["server_id"], "identifier": ident, "version": ver,
            "tool_name": u["tool_name"], "input_schema": u.get("input_schema"),
            "declared": {k: u.get(k) for k in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")},
            "bucket": key.get(sid, {}).get("bucket"),
            "human": {"rw": rw, "subtype": st, "audit_rw": audit.get(sid)},
            "required_env": env_by_pkg.get((ident, ver), []),
        })

    pkgs = {(i["identifier"], i["version"]) for i in items}
    no_bin = sum(1 for p in pkgs if p in bins and not bins[p].get("bin"))
    not_dl = sum(1 for p in pkgs if p not in bins or bins[p].get("status") != "ok")
    Path(args.out).write_text(json.dumps({"items": items}, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 60)
    print(f"试点清单：{len(items)} 个工具，{len(pkgs)} 个包 → {args.out}")
    print("=" * 60)
    if missing:
        print("未能纳入：", dict(missing))
    print("人工标签（复核后）：", dict(Counter(i["human"]["rw"] for i in items)))
    print("write 的子类型：", dict(Counter(i["human"]["subtype"] for i in items if i["human"]["rw"] == "write")))
    print("分层：", dict(Counter(i["bucket"] for i in items)))
    print(f"需要必填环境变量的包：{sum(1 for p in pkgs if env_by_pkg.get(p))} / {len(pkgs)}")
    print(f"manifest 里没有 bin 入口的包：{no_bin}；没有成功下载的包：{not_dl}")
    print(f"每个包平均 {len(items) / max(len(pkgs), 1):.1f} 个试点工具")
    strict = sum(1 for i in items if i["human"]["rw"] == "write" and i["human"]["subtype"] in ("data", "action"))
    print(f"严格 write（data/action）的工具：{strict} 个 —— 这是验证动态方法能否发现“真写入”的正例")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
