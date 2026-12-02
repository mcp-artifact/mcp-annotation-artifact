#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 3b：npm 包级能力画像（只读文件、不联网、不执行任何包代码）。

对每个已下载的包，用正则扫描它自己的 JS/TS 源码和依赖列表，判断它“有没有能力”：
  写本地文件 / 删除文件 / 起子进程 / 发 POST 等写请求 / 写数据库 / 链上交易 / 发消息邮件 ……
再把包级结果关联到每个 Tool 的 annotation 声明。

结论强度（务必按这个口径写，不要说成“证明”）：
  none_found            没有发现任何写能力的迹象。与 readOnly=true 相容，属于较强的反证，但不是证明
                        （静态扫描会漏掉动态加载、依赖包内部的行为）。
  remote_or_db_possible 有第三方 SDK / 数据库客户端 / 写类 HTTP 方法等，可能写，但看不出是否被该工具使用
  local_write_found     代码里直接出现写文件、删文件或子进程调用（包级证据，不一定是这个工具）
  dynamic_unknown       没发现写能力，但有 eval / new Function，静态结果不可靠

输入：
  npm_source_manifest_v1.jsonl   （脚本 14 的输出）
  annotation_unified_v1.jsonl    （脚本 11 的输出）
  static_screen_rows_v1.jsonl    （脚本 13 的输出，可选，用于和阶段 1 交叉对照）
输出：
  npm_capability_profile_v1.jsonl      每个包一行
  npm_tool_static_evidence_v1.jsonl    每个本地 Tool 一行（带包级结论）
  npm_capability_stats_v1.json         汇总统计

用法：
  python3 17_profile_npm_capabilities.py --limit 50     # 先试 50 个包
  python3 17_profile_npm_capabilities.py                # 全量
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

CODE_EXT = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".tsx", ".jsx"}
SKIP_DIRS = {"node_modules", "test", "tests", "__tests__", "__mocks__", "example",
             "examples", "docs", "benchmark", "benchmarks", "fixtures"}

IMPORT = r"""(?:require\s*\(|from\s*|import\s*\()\s*['"]"""

CODE_PATTERNS = {
    "fs_write": r"\b(?:writeFile|writeFileSync|appendFile|appendFileSync|createWriteStream|copyFile|"
                r"copyFileSync|mkdirSync|outputFile|outputJson|writeJson|writeJsonSync|renameSync)\s*\("
                r"|\bfs\w*\.(?:mkdir|rename|cp)\s*\(",
    "fs_delete": r"\b(?:unlink|unlinkSync|rmSync|rmdirSync|rimraf|rimrafSync)\s*\(|\bfs\w*\.(?:rm|rmdir)\s*\(",
    "fs_read": r"\b(?:readFile|readFileSync|readdir|readdirSync|createReadStream|readJson|existsSync)\s*\(",
    "net_client": r"(?<![\w.$])fetch\s*\(|\bglobalThis\.fetch\s*\(|\bhttps?\.(?:request|get)\s*\(|"
                  r"\bnew\s+WebSocket\s*\(|\bXMLHttpRequest\b|\bnet\.(?:connect|createConnection)\s*\(",
    "net_import": IMPORT + r"(?:node:)?(?:https?|net|tls|http2|dgram)['\"]",
    "net_write_method": r"""\bmethod\s*:\s*['"`](?i:POST|PUT|PATCH|DELETE)['"`]"""
                        r"""|\baxios\.(?:post|put|patch|delete)\s*\(""",
    "child_process": IMPORT + r"(?:node:)?child_process['\"]|\b(?:execSync|execFileSync|spawnSync)\s*\(",
    "sql_write": r"\b(?:INSERT\s+INTO|UPDATE\s+\S+\s+SET|DELETE\s+FROM|DROP\s+TABLE|TRUNCATE\s+TABLE|"
                 r"ALTER\s+TABLE|CREATE\s+TABLE)\b",
    "chain_write": r"\b(?:sendTransaction|writeContract|signTransaction|sendRawTransaction|signTypedData)\b",
    "msg_send": r"\bsendMail\s*\(|\bchat\.postMessage\s*\(",
    "dynamic_exec": r"(?<![\w.$])eval\s*\(|\bnew\s+Function\s*\(|\bvm\.(?:runIn\w+|Script)\b",
}
CODE_RE = {k: re.compile(v) for k, v in CODE_PATTERNS.items()}

DEP_RULES = [
    ("sdk_api_client", r"^(?:@octokit/.+|octokit|googleapis|@googleapis/.+|@google-cloud/.+|@aws-sdk/.+|aws-sdk|"
                       r"@azure/.+|openai|@anthropic-ai/sdk|@notionhq/client|@slack/.+|stripe|@stripe/.+|twilio|"
                       r"@supabase/.+|firebase|firebase-admin|@linear/sdk|airtable|@hubspot/.+|@shopify/.+|"
                       r"@sendgrid/.+|resend|nodemailer|discord\.js|telegraf|node-telegram-bot-api)$"),
    ("net_client", r"^(?:axios|node-fetch|cross-fetch|isomorphic-fetch|got|undici|ky|superagent|request|needle|"
                   r"ws|socket\.io-client|@x402/fetch|playwright|playwright-core|puppeteer|puppeteer-core)$"),
    ("db_client", r"^(?:pg|mysql|mysql2|mongodb|mongoose|sqlite3|better-sqlite3|redis|ioredis|@prisma/client|"
                  r"prisma|sequelize|typeorm|knex|drizzle-orm|@libsql/client|@neondatabase/.+|@vercel/postgres|"
                  r"lowdb|nedb)$"),
    ("local_fs_lib", r"^(?:fs-extra|fs-jetpack|graceful-fs|rimraf|del|mkdirp|write-file-atomic|make-dir)$"),
    ("exec_lib", r"^(?:execa|shelljs|cross-spawn|node-pty|zx)$"),
    ("chain_payment", r"^(?:viem|ethers|web3|@solana/web3\.js|@x402/.+|bitcoinjs-lib|@coinbase/.+|@stripe/.+|stripe)$"),
    ("browser_automation", r"^(?:playwright|playwright-core|puppeteer|puppeteer-core|selenium-webdriver)$"),
    ("git_write", r"^(?:simple-git|isomorphic-git|nodegit)$"),
]
DEP_RE = [(tag, re.compile(rx)) for tag, rx in DEP_RULES]

BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
LINE_COMMENT = re.compile(r"(?m)^\s*//.*$")


def dep_tags(deps: list[str]) -> list[str]:
    tags = set()
    for d in deps:
        for tag, rx in DEP_RE:
            if rx.match(d):
                tags.add(tag)
    return sorted(tags)


def iter_code_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS]
        for fn in filenames:
            low = fn.lower()
            ext = os.path.splitext(low)[1]
            if ext not in CODE_EXT or low.endswith(".d.ts"):
                continue
            if ".test." in low or ".spec." in low:
                continue
            yield Path(dirpath) / fn


def profile_package(task: tuple) -> dict:
    identifier, version, extract_dir, deps = task
    root = Path(extract_dir)
    counts: Counter = Counter()
    evidence: dict[str, list[str]] = defaultdict(list)
    n_files = n_bytes = 0
    max_avg_line = 0.0

    for path in iter_code_files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        n_files += 1
        n_bytes += len(text)
        n_lines = text.count("\n") + 1
        if len(text) > 50_000:
            max_avg_line = max(max_avg_line, len(text) / n_lines)
        text = LINE_COMMENT.sub("", BLOCK_COMMENT.sub(" ", text))
        rel = str(path.relative_to(root))
        for name, rx in CODE_RE.items():
            found = 0
            for m in rx.finditer(text):
                found += 1
                if len(evidence[name]) < 2 and found <= 2:
                    s = max(0, m.start() - 30)
                    snippet = text[s:m.end() + 40].replace("\n", " ")
                    evidence[name].append(f"{rel}: {snippet[:110]}")
                if found >= 50:
                    break
            if found:
                counts[name] += found

    tags = dep_tags(deps)
    local_write = bool(counts["fs_write"] or counts["fs_delete"] or counts["child_process"]
                       or {"local_fs_lib", "exec_lib", "git_write"} & set(tags))
    remote_possible = bool(counts["net_write_method"] or counts["msg_send"] or counts["chain_write"]
                           or {"sdk_api_client", "chain_payment", "browser_automation"} & set(tags))
    db_possible = bool(counts["sql_write"] or "db_client" in tags)
    net_any = bool(counts["net_client"] or counts["net_import"]
                   or {"net_client", "sdk_api_client", "browser_automation"} & set(tags))

    if local_write:
        tier = "local_write_found"
    elif remote_possible or db_possible:
        tier = "remote_or_db_possible"
    elif counts["dynamic_exec"]:
        tier = "dynamic_unknown"
    else:
        tier = "none_found"

    return {
        "identifier": identifier, "version": version,
        "files_scanned": n_files, "bytes_scanned": n_bytes,
        "minified_like": max_avg_line > 200,
        "max_avg_line_len": round(max_avg_line, 1),
        "code_counts": dict(counts), "dep_tags": tags,
        "local_write": local_write, "remote_write_possible": remote_possible,
        "db_possible": db_possible, "net_any": net_any,
        "write_tier": tier,
        "evidence": {k: v for k, v in evidence.items() if k in
                     ("fs_write", "fs_delete", "child_process", "net_write_method", "sql_write",
                      "chain_write", "msg_send", "dynamic_exec")},
    }


def pct(n, d):
    return f"{n / d:.1%}" if d else "n/a"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="npm_source_manifest_v1.jsonl")
    ap.add_argument("--unified", default="annotation_unified_v1.jsonl")
    ap.add_argument("--static", default="static_screen_rows_v1.jsonl")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    # ---- 任务列表
    last: dict[tuple, dict] = {}
    with open(args.manifest, "r", encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            last[(r["identifier"], r["requested_version"])] = r
    ok = [r for r in last.values() if r["status"] == "ok" and r.get("extract_dir")]
    if args.limit:
        ok = sorted(ok, key=lambda r: r["identifier"])[:args.limit]
    print(f"待扫描包：{len(ok)}（manifest 共 {len(last)} 条）")

    tasks = [(r["identifier"], r["requested_version"], r["extract_dir"], r.get("dependencies") or [])
             for r in ok]
    profiles: dict[tuple, dict] = {}
    with cf.ProcessPoolExecutor(max_workers=args.workers) as ex, \
            open("npm_capability_profile_v1.jsonl", "w", encoding="utf-8") as out:
        for i, prof in enumerate(ex.map(profile_package, tasks, chunksize=8), 1):
            profiles[(prof["identifier"], prof["version"])] = prof
            out.write(json.dumps(prof, ensure_ascii=False) + "\n")
            if i % 500 == 0 or i == len(tasks):
                print(f"  已扫描 {i}/{len(tasks)}")

    # ---- 包级统计
    tiers = Counter(p["write_tier"] for p in profiles.values())
    n = len(profiles)
    stats: dict = {"packages_scanned": n, "package_write_tier": dict(tiers)}
    print("\n" + "=" * 62)
    print(f"包级能力画像：{n} 个包")
    print("=" * 62)
    for t in ("none_found", "remote_or_db_possible", "local_write_found", "dynamic_unknown"):
        print(f"  {t}: {tiers[t]} ({pct(tiers[t], n)})")
    print(f"  有联网迹象（net_any）：{sum(p['net_any'] for p in profiles.values())}")
    print(f"  疑似压缩（平均行长>200 的大文件）：{sum(p['minified_like'] for p in profiles.values())}")
    print(f"  没有扫描到任何代码文件：{sum(p['files_scanned'] == 0 for p in profiles.values())}")
    cc = Counter()
    for p in profiles.values():
        for k, v in p["code_counts"].items():
            if v:
                cc[k] += 1
    print("  各能力在多少个包里出现：", dict(cc.most_common()))

    # ---- 关联 Tool 行
    static_tier = {}
    sp = Path(args.static)
    if sp.exists():
        with sp.open("r", encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if r["source"] == "local":
                    static_tier[(r["server_id"], r["server_version"], r["tool_name"])] = r["screen_tier"]

    ro_by_tier = Counter()
    ro_pkgs = defaultdict(set)
    open_false = Counter()
    over_cons = Counter()
    cross = Counter()
    n_local = n_joined = 0
    with open(args.unified, "r", encoding="utf-8") as f, \
            open("npm_tool_static_evidence_v1.jsonl", "w", encoding="utf-8") as out:
        for line in f:
            r = json.loads(line)
            if r.get("source") != "local" or r.get("package_registry") != "npm":
                continue
            n_local += 1
            prof = profiles.get((r.get("package_identifier"), r.get("package_version")))
            if prof is None:
                continue
            n_joined += 1
            tier, net = prof["write_tier"], prof["net_any"]
            out.write(json.dumps({
                "server_id": r["server_id"], "server_version": r["server_version"],
                "tool_name": r["tool_name"], "tool_fingerprint": r["tool_fingerprint"],
                "pkg_write_tier": tier, "pkg_net_any": net,
                "pkg_minified_like": prof["minified_like"],
            }, ensure_ascii=False) + "\n")

            if r["readOnlyHint"] is True:
                ro_by_tier[tier] += 1
                ro_pkgs[tier].add(r["server_id"])
                st = static_tier.get((r["server_id"], r["server_version"], r["tool_name"]))
                if st:
                    cross[(st, tier)] += 1
            if r["openWorldHint"] is False:
                open_false["pkg_has_net" if net else "pkg_no_net_found"] += 1
            if r["readOnlyHint"] is False and r["destructiveHint"] is True:
                over_cons[tier] += 1

    print("\n" + "=" * 62)
    print(f"与 Tool 声明关联：本地 npm Tool {n_local} 行，成功关联 {n_joined} 行")
    print("=" * 62)
    tot_ro = sum(ro_by_tier.values())
    print(f"\n声明 readOnly=true 的 Tool {tot_ro} 行，所在包的写能力：")
    for t in ("none_found", "remote_or_db_possible", "local_write_found", "dynamic_unknown"):
        print(f"  {t}: {ro_by_tier[t]} 行 ({pct(ro_by_tier[t], tot_ro)})，来自 {len(ro_pkgs[t])} 个包")
    tot_of = sum(open_false.values())
    print(f"\n声明 openWorld=false 的 Tool {tot_of} 行：")
    for k in ("pkg_has_net", "pkg_no_net_found"):
        print(f"  {k}: {open_false[k]} 行 ({pct(open_false[k], tot_of)})")
    print("  （pkg_has_net 只说明包里有联网能力，不等于这个工具联网，需要人工或动态验证）")
    tot_oc = sum(over_cons.values())
    print(f"\n声明 readOnly=false 且 destructive=true 的 Tool {tot_oc} 行，所在包的写能力：")
    for t in ("none_found", "remote_or_db_possible", "local_write_found", "dynamic_unknown"):
        print(f"  {t}: {over_cons[t]} 行 ({pct(over_cons[t], tot_oc)})")
    print("  （none_found 的这一行：包里看不到任何写能力，却声明了会破坏数据，可能是过度保守）")

    if cross:
        print("\n阶段 1 分层 × 包级写能力（仅 readOnly=true 的本地 Tool）：")
        stiers = ["RO_A", "RO_B", "RO_INTERNAL", "RO_C"]
        wt = ["none_found", "remote_or_db_possible", "local_write_found", "dynamic_unknown"]
        print("  " + f"{'':<12}" + "".join(f"{t:>24}" for t in wt))
        for s in stiers:
            print("  " + f"{s:<12}" + "".join(f"{cross[(s, t)]:>24}" for t in wt))

    stats.update({
        "tool_join": {"local_npm_tool_rows": n_local, "joined": n_joined},
        "readonly_true_by_pkg_tier": dict(ro_by_tier),
        "openworld_false_by_pkg_net": dict(open_false),
        "readonly_false_destructive_true_by_pkg_tier": dict(over_cons),
        "static_tier_x_pkg_tier": {f"{a}|{b}": v for (a, b), v in cross.items()},
    })
    Path("npm_capability_stats_v1.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n输出：npm_capability_profile_v1.jsonl, npm_tool_static_evidence_v1.jsonl, npm_capability_stats_v1.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
