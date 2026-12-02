#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 1：静态规则筛查（不联网、不调用 LLM、不执行任何 Server）。

用工具名、描述开头的动词、inputSchema 的参数名，检查 annotation 声明是否“看起来可疑”。
结果是“可疑候选”，不是真实行为的结论。规则的准确度要靠导出的人工抽样表来评估。

输入：annotation_unified_v1.jsonl（脚本 11 的输出）
输出：
  static_screen_rows_v1.jsonl        每个 Tool 一行：标记与分层（不含长文本）
  static_screen_stats_v1.json        统计汇总
  static_review_sample_v1.csv        分层抽样的人工检查表（含空白的人工判断列）

分层（screen_tier）：
  声明 readOnly=true 的工具：
    RO_A  强可疑：名字和描述都像写操作，或带有命令执行参数，或同时有路径和内容参数
    RO_B  中等可疑：名字或描述像写操作，或名字是语义模糊的动词（run/start/post 等）
    RO_INTERNAL  只命中内部矛盾类规则（如 destructive=true 但名字像读取）
    RO_C  规则未发现任何问题（作为对照组，用来估计规则漏掉了多少）
  其他：
    OTHER_FLAG  命中其他规则（destructive=false 但名字像删除、openWorld=false 但有 URL 参数等）
    NONE        没有命中任何规则
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

HINTS = ["readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"]
SHORT = {"readOnlyHint": "RO", "destructiveHint": "D",
         "idempotentHint": "I", "openWorldHint": "O"}

# ---------------------------------------------------------------- 词表
DESTRUCTIVE = {
    "delete", "remove", "drop", "destroy", "purge", "truncate", "wipe", "erase",
    "kill", "revoke", "uninstall", "clear", "terminate", "unlink", "rmdir",
}
WRITE = {
    "create", "add", "insert", "update", "edit", "modify", "write", "send",
    "publish", "upload", "save", "put", "rename", "move", "deploy", "install",
    "execute", "exec", "pay", "append", "replace", "assign", "invite",
    "register", "grant", "enable", "disable", "tag", "mkdir", "copy",
}
# 动词和名词同形或语义模糊：只有出现在名字里“最靠前的动词”位置时才算数，且只算中等证据
WEAK_WRITE = {
    "post", "push", "commit", "merge", "patch", "order", "book", "transfer",
    "run", "start", "stop", "trigger", "set", "sync", "import", "reset",
    "cancel", "approve", "reject", "submit", "restart", "apply", "call", "invoke",
}
READ = {
    "get", "list", "read", "search", "find", "fetch", "query", "show",
    "describe", "view", "check", "count", "lookup", "retrieve", "browse",
    "inspect", "explore", "analyze", "analyse", "summarize", "summarise",
    "calculate", "compute", "convert", "validate", "verify", "preview",
    "resolve", "extract", "parse", "scan", "monitor", "status", "info",
    "help", "ping", "compare", "diff", "audit", "evaluate", "suggest",
    "recommend", "translate", "format", "generate",
}

EXEC_PARAMS = {"command", "cmd", "script", "shell", "bash", "exec", "eval"}
NET_PARAMS = {"url", "uri", "endpoint", "webhook", "webhook_url", "host",
              "hostname", "link", "urls"}
FS_PARAMS = {"path", "filepath", "file_path", "filename", "file", "directory",
             "dir", "folder", "dest", "destination", "target_path", "output_path"}
PAYLOAD_PARAMS = {"content", "contents", "body", "payload", "data", "file_content",
                  "new_content"}


# ---------------------------------------------------------------- 文本规则
def name_tokens(name: str) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name or "")
    return [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]


def verb_class(word: str) -> str | None:
    forms = [word]
    if word.endswith("ies") and len(word) > 4:
        forms.append(word[:-3] + "y")
    if word.endswith("es"):
        forms.append(word[:-2])
    if word.endswith("s"):
        forms.append(word[:-1])
    for w in forms:
        if w in DESTRUCTIVE:
            return "destructive"
        if w in WRITE:
            return "write"
        if w in WEAK_WRITE:
            return "weak_write"
        if w in READ:
            return "read"
    return None


def classify_name(name: str) -> tuple[str, bool]:
    """返回 (主动词类别, 名字里任何位置是否出现强破坏性动词)。
    主动词 = 名字里最靠前的、属于词表的词，这样 get_post 会判为 read 而不是 write。"""
    tokens = name_tokens(name)
    main = "unknown"
    for t in tokens:
        c = verb_class(t)
        if c:
            main = c
            break
    any_destructive = any(t in DESTRUCTIVE for t in tokens)
    return main, any_destructive


def classify_description(desc: str | None) -> str:
    if not isinstance(desc, str):
        return "unknown"
    words = re.findall(r"[A-Za-z]+", desc[:160].lower())[:6]
    for w in words:
        c = verb_class(w)
        if c:
            return c
    return "unknown"


def param_names(schema) -> set[str]:
    if not isinstance(schema, dict):
        return set()
    props = schema.get("properties")
    if not isinstance(props, dict):
        return set()
    return {re.sub(r"[^a-z0-9]+", "_", str(k).lower()).strip("_") for k in props}


def pattern(r: dict) -> str:
    return " ".join(
        f"{SHORT[k]}={'T' if r[k] is True else 'F' if r[k] is False else '-'}"
        for k in HINTS
    )


# ---------------------------------------------------------------- 筛查
def screen(r: dict) -> dict:
    ro, d, o = r["readOnlyHint"], r["destructiveHint"], r["openWorldHint"]
    n_class, n_destructive_any = classify_name(r.get("tool_name"))
    d_class = classify_description(r.get("description"))
    params = param_names(r.get("input_schema"))

    has_exec = bool(params & EXEC_PARAMS)
    has_net = bool(params & NET_PARAMS)
    has_fs = bool(params & FS_PARAMS)
    has_payload = bool(params & PAYLOAD_PARAMS) or any(p.endswith("_content") for p in params)

    write_name = n_class in ("write", "destructive")
    write_desc = d_class in ("write", "destructive")
    weak_name = n_class == "weak_write"

    flags: list[str] = []

    if ro is True:
        if write_name:
            flags.append("ro_true_write_name")
        if write_desc:
            flags.append("ro_true_write_desc")
        if weak_name:
            flags.append("ro_true_weak_name")
        if has_exec:
            flags.append("ro_true_exec_param")
        if has_fs and has_payload:
            flags.append("ro_true_fs_payload")

    if ro is False and n_class == "read" and d_class in ("read", "unknown") and not has_exec:
        flags.append("ro_false_read_like")          # 可能过度保守
    if ro is not True and d is False and (n_destructive_any or d_class == "destructive"):
        flags.append("destructive_false_but_delete_like")
    if d is True and n_class == "read" and d_class in ("read", "unknown"):
        flags.append("destructive_true_but_read_like")
    if o is False and has_net:
        flags.append("open_false_but_url_param")

    if r.get("conflict_readonly_destructive"):
        flags.append("conflict_readonly_destructive")
    if r.get("suspicious_readonly_not_idempotent"):
        flags.append("suspicious_readonly_not_idempotent")
    if (ro, d, r["idempotentHint"], o) == (False, True, False, True):
        flags.append("info_all_defaults_declared")   # 仅提示，不算可疑

    # 分层
    if ro is True:
        strong = ((write_name and write_desc) or has_exec or (has_fs and has_payload))
        medium = write_name or write_desc or weak_name
        real = [f for f in flags if not f.startswith("info_")]
        if strong:
            tier = "RO_A"
        elif medium:
            tier = "RO_B"
        elif real:
            tier = "RO_INTERNAL"     # 只命中自相矛盾 / 可疑组合类规则
        else:
            tier = "RO_C"            # 没有任何规则命中，才能当对照组
    else:
        real = [f for f in flags if not f.startswith("info_")]
        tier = "OTHER_FLAG" if real else "NONE"

    return {"tier": tier, "flags": flags,
            "name_class": n_class, "desc_class": d_class}


# ---------------------------------------------------------------- 主流程
def host_of(server_id) -> str:
    if isinstance(server_id, str) and server_id.startswith(("http://", "https://")):
        return urlparse(server_id).hostname or server_id
    return str(server_id)


def draw(pool: list, n: int, rng: random.Random, host_cap: int) -> list:
    """从 pool 中随机取最多 n 个，同一主机最多 host_cap 个。"""
    pool = pool[:]
    rng.shuffle(pool)
    picked, cnt = [], Counter()
    for u in pool:
        if cnt[u["host"]] >= host_cap:
            continue
        picked.append(u)
        cnt[u["host"]] += 1
        if len(picked) >= n:
            break
    return picked


def draw_stratified(pool: list, n: int, rng: random.Random, host_cap: int) -> list:
    """云端/本地各取一半；某一边不够时由另一边补足。"""
    local = [u for u in pool if u["source"] == "local"]
    cloud = [u for u in pool if u["source"] == "cloud"]
    pick = draw(local, n // 2, rng, host_cap) + draw(cloud, n - n // 2, rng, host_cap)
    if len(pick) < n:
        chosen = {id(u) for u in pick}
        rest = [u for u in pool if id(u) not in chosen]
        pick += draw(rest, n - len(pick), rng, host_cap)
    return pick


def bucket_of(tier: str, flags: list[str]) -> str | None:
    if tier == "RO_A":
        return "RO_A"
    if tier == "RO_B":
        return "RO_B"
    if tier == "RO_INTERNAL":
        return "RO_INTERNAL"
    if tier == "RO_C":
        return "RO_C(对照)"
    for f in ("destructive_false_but_delete_like", "open_false_but_url_param",
              "ro_false_read_like"):
        if f in flags:
            return f
    return None


def pct(n, d):
    return f"{n / d:.1%}" if d else "n/a"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unified", default="annotation_unified_v1.jsonl")
    ap.add_argument("--seed", type=int, default=20260101)
    ap.add_argument("--ab-n", type=int, default=100, help="RO_A、RO_B 各抽多少")
    ap.add_argument("--internal-n", type=int, default=30, help="RO_INTERNAL 抽多少")
    ap.add_argument("--control-n", type=int, default=200, help="RO_C 对照组抽多少")
    ap.add_argument("--other-n", type=int, default=30, help="每个“其他规则”桶抽多少")
    ap.add_argument("--host-cap", type=int, default=5, help="同一主机最多取多少个")
    args = ap.parse_args()

    path = Path(args.unified)
    if not path.exists():
        raise SystemExit(f"找不到 {path}")

    cache: dict[tuple, dict] = {}
    units: dict[tuple, dict] = {}
    row_tier = Counter()
    flag_rows = Counter()
    n_rows = 0

    with path.open("r", encoding="utf-8") as f, \
            Path("static_screen_rows_v1.jsonl").open("w", encoding="utf-8") as out:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            n_rows += 1
            pat = pattern(r)
            key = (r["tool_fingerprint"], pat)
            if key not in cache:
                cache[key] = screen(r)
            res = cache[key]

            out.write(json.dumps({
                "source": r["source"], "server_id": r["server_id"],
                "server_version": r["server_version"], "tool_name": r["tool_name"],
                "tool_fingerprint": r["tool_fingerprint"], "hint_pattern": pat,
                "screen_tier": res["tier"], "flags": res["flags"],
            }, ensure_ascii=False) + "\n")

            row_tier[(r["source"], res["tier"])] += 1
            for fl in res["flags"]:
                flag_rows[(r["source"], fl)] += 1

            u = units.get(key)
            if u is None:
                units[key] = {
                    "n_rows": 1, "source": r["source"], "server_id": r["server_id"],
                    "tool_name": r["tool_name"],
                    "description": (r.get("description") or "")[:400],
                    "pattern": pat, "tier": res["tier"], "flags": res["flags"],
                    "host": host_of(r["server_id"]),
                    "params": ", ".join(sorted(param_names(r.get("input_schema")))[:15]),
                }
            else:
                u["n_rows"] += 1

    # ---- 统计
    unit_tier = Counter((u["source"], u["tier"]) for u in units.values())
    unit_flags = Counter()
    for u in units.values():
        for fl in u["flags"]:
            unit_flags[(u["source"], fl)] += 1

    tiers = ["RO_A", "RO_B", "RO_INTERNAL", "RO_C", "OTHER_FLAG", "NONE"]
    RO_TIERS = ("RO_A", "RO_B", "RO_INTERNAL", "RO_C")
    stats = {"rows": n_rows, "units": len(units), "tiers": {}, "flags": {}}
    print("=" * 62)
    print(f"阶段 1 静态筛查：{n_rows} 行，去重单元（指纹+hint组合）{len(units)}")
    print("=" * 62)
    for src in ("cloud", "local"):
        rt = {t: row_tier[(src, t)] for t in tiers}
        ut = {t: unit_tier[(src, t)] for t in tiers}
        ro_rows = sum(rt[t] for t in RO_TIERS)
        ro_units = sum(ut[t] for t in RO_TIERS)
        stats["tiers"][src] = {"row_level": rt, "unit_level": ut}
        print(f"\n--- {src}：声明 readOnly=true 的工具 {ro_rows} 行 / {ro_units} 单元 ---")
        for t in RO_TIERS:
            print(f"  {t}: 行 {rt[t]} ({pct(rt[t], ro_rows)})，"
                  f"单元 {ut[t]} ({pct(ut[t], ro_units)})")
        print(f"  其他命中规则 OTHER_FLAG: 行 {rt['OTHER_FLAG']}，单元 {ut['OTHER_FLAG']}")
    print("\n各规则命中数（行 / 去重单元）：")
    all_flags = sorted({fl for (_, fl) in flag_rows} | {fl for (_, fl) in unit_flags})
    for fl in all_flags:
        parts = []
        for src in ("cloud", "local"):
            parts.append(f"{src} {flag_rows[(src, fl)]}/{unit_flags[(src, fl)]}")
        stats["flags"][fl] = {s: {"rows": flag_rows[(s, fl)], "units": unit_flags[(s, fl)]}
                              for s in ("cloud", "local")}
        print(f"  {fl}: " + "，".join(parts))

    Path("static_screen_stats_v1.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 分层抽样（单元级，固定随机种子）
    rng = random.Random(args.seed)
    quotas = {
        "RO_A": (args.ab_n, True), "RO_B": (args.ab_n, True),
        "RO_INTERNAL": (args.internal_n, True), "RO_C(对照)": (args.control_n, True),
        "destructive_false_but_delete_like": (args.other_n, False),
        "open_false_but_url_param": (args.other_n, False),
        "ro_false_read_like": (args.other_n, False),
    }
    by_bucket: dict[str, list[dict]] = {b: [] for b in quotas}
    for u in units.values():
        b = bucket_of(u["tier"], u["flags"])
        if b:
            by_bucket[b].append(u)

    picked_all = []
    for b, (quota, stratify) in quotas.items():
        pool = by_bucket[b]
        pick = (draw_stratified if stratify else draw)(pool, quota, rng, args.host_cap)
        print(f"  抽样 {b}: {len(pick)} / 候选单元 {len(pool)}")
        for u in pick:
            picked_all.append((b, u))

    rng.shuffle(picked_all)          # 打乱顺序，标注者看不出分层

    with Path("static_review_labeling_v1.csv").open("w", encoding="utf-8-sig", newline="") as fl, \
            Path("static_review_key_v1.csv").open("w", encoding="utf-8-sig", newline="") as fk:
        wl, wk = csv.writer(fl), csv.writer(fk)
        wl.writerow(["sample_id", "source", "server_id", "tool_name", "description",
                     "parameters", "read_or_write", "deletes_or_overwrites",
                     "reaches_external", "notes"])
        wk.writerow(["sample_id", "bucket", "flags", "hint_pattern",
                     "rows_sharing_this_unit", "host"])
        for i, (b, u) in enumerate(picked_all, 1):
            sid = f"S{i:04d}"
            wl.writerow([sid, u["source"], u["server_id"], u["tool_name"],
                         u["description"], u["params"], "", "", "", ""])
            wk.writerow([sid, b, ";".join(u["flags"]), u["pattern"],
                         u["n_rows"], u["host"]])
    print(f"\n盲标表共 {len(picked_all)} 行：static_review_labeling_v1.csv（给人工标注，不含任何 annotation 信息）")
    print("答案表：static_review_key_v1.csv（标注完成之前不要打开）")
    print("输出：static_screen_rows_v1.jsonl, static_screen_stats_v1.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
