#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 3a：下载本地候选 npm 包的源码，供后续静态分析使用。

安全原则：
  - 只下载 tarball，不运行 npm install，不执行包里的任何代码或脚本。
  - 手动逐个读取 tar 成员，只保存文本类文件（.js/.mjs/.cjs/.ts/.json/.md 等），
    拒绝符号链接、硬链接、含 ".." 的路径、node_modules 目录。
  - 下载后校验注册表给出的完整性哈希（integrity / shasum）。

输入：annotation_unified_v1.jsonl（脚本 11 输出，取 source=local 且 package_registry=npm 的行）
      可选 local_probe_queue_v1.json（当某行缺少 package_version 时用来补查）
输出：
  npm_sources/<包名>@<版本>/...        解压后的文本文件
  npm_source_manifest_v1.jsonl         每个包一行记录（支持断点续跑）

用法：
  python3 14_fetch_npm_sources.py --limit 30      # 先试 30 个包
  python3 14_fetch_npm_sources.py                 # 全量
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures as cf
import hashlib
import io
import json
import os
import random
import shutil
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_REGISTRY = "https://registry.npmjs.org"
TEXT_EXT = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".tsx", ".jsx", ".json", ".md"}
JS_EXT = {".js", ".mjs", ".cjs"}
TS_EXT = {".ts", ".mts", ".cts", ".tsx"}
MAX_TARBALL = 50 * 1024 * 1024      # 压缩包上限
MAX_FILE = 2 * 1024 * 1024          # 单个文件上限
MAX_TOTAL = 80 * 1024 * 1024        # 单个包解压上限


class NotFound(Exception):
    pass


class TooLarge(Exception):
    pass


# ------------------------------------------------------------------ 网络
def http_get(url: str, timeout: int = 60, tries: int = 4, max_bytes: int | None = None) -> bytes:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "MCP-Annotation-Research/1.0",
                "Accept": "application/json, */*",
            })
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if max_bytes is None:
                    return r.read()
                data = r.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise TooLarge(url)
                return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(url)
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = e
        time.sleep(min(2 ** attempt, 15) + random.random())
    assert last is not None
    raise last


def quote_pkg(name: str) -> str:
    return urllib.parse.quote(name, safe="@")      # @scope/name -> @scope%2Fname


def verify_integrity(data: bytes, dist: dict) -> bool | None:
    """True/False 表示校验结果；None 表示注册表没有提供哈希。"""
    integrity = dist.get("integrity")
    if isinstance(integrity, str) and "-" in integrity:
        algo, _, b64 = integrity.split(" ")[0].partition("-")
        if algo in ("sha512", "sha256", "sha384", "sha1"):
            digest = hashlib.new(algo, data).digest()
            return base64.b64encode(digest).decode() == b64
    shasum = dist.get("shasum")
    if isinstance(shasum, str) and shasum:
        return hashlib.sha1(data).hexdigest() == shasum.lower()
    return None


# ------------------------------------------------------------------ 安全解压
def safe_extract(data: bytes, dest: Path) -> dict:
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    skipped: Counter = Counter()
    n_files = js_files = ts_files = 0
    max_js = total = 0
    has_map = False

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf:
            if not m.isfile():                       # 目录、符号链接、硬链接、设备文件都跳过
                skipped["non_regular_file"] += 1
                continue
            parts = [p for p in m.name.split("/") if p not in ("", ".")]
            if len(parts) < 2:
                skipped["top_level_stray"] += 1
                continue
            rel = parts[1:]                          # 去掉第一层目录（通常是 package/）
            if ".." in parts:                        # 任何位置出现 .. 都拒绝
                skipped["unsafe_path"] += 1
                continue
            if "node_modules" in rel:
                skipped["node_modules"] += 1
                continue
            name = rel[-1]
            ext = os.path.splitext(name)[1].lower()
            if ext == ".map":
                has_map = True
                continue
            if ext not in TEXT_EXT:
                skipped["other_extension"] += 1
                continue
            if m.size > MAX_FILE:
                skipped["file_too_big"] += 1
                continue
            if total + m.size > MAX_TOTAL:
                skipped["total_cap"] += 1
                continue
            target = root.joinpath(*rel).resolve()
            if root not in target.parents:
                skipped["unsafe_path"] += 1
                continue
            f = tf.extractfile(m)
            if f is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with f, open(target, "wb") as out:
                shutil.copyfileobj(f, out)

            total += m.size
            n_files += 1
            if ext in JS_EXT:
                js_files += 1
                max_js = max(max_js, m.size)
            elif ext in TS_EXT and not name.endswith(".d.ts"):
                ts_files += 1

    return {
        "files_extracted": n_files, "js_files": js_files, "ts_files": ts_files,
        "max_js_bytes": max_js, "extracted_bytes": total,
        "has_sourcemap": has_map, "skipped": dict(skipped),
    }


# ------------------------------------------------------------------ 单个包
def fetch_one(identifier: str, version: str | None, exact: bool, args) -> dict:
    rec = {
        "identifier": identifier, "requested_version": version,
        "version_exact": exact, "status": "pending", "error": None,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    try:
        ver_part = urllib.parse.quote(version, safe="") if version else "latest"
        meta = json.loads(http_get(f"{args.registry}/{quote_pkg(identifier)}/{ver_part}"))
        dist = meta.get("dist") or {}
        scripts = meta.get("scripts") or {}
        rec.update({
            "resolved_version": meta.get("version"),
            "tarball_url": dist.get("tarball"),
            "bin": meta.get("bin"), "main": meta.get("main"), "type": meta.get("type"),
            "dependencies": sorted((meta.get("dependencies") or {}).keys()),
            "has_install_scripts": any(k in scripts for k in ("preinstall", "install", "postinstall")),
            "repository": (meta.get("repository") or {}).get("url")
            if isinstance(meta.get("repository"), dict) else meta.get("repository"),
        })
        if not dist.get("tarball"):
            rec["status"] = "no_tarball_url"
            return rec

        data = http_get(dist["tarball"], timeout=120, max_bytes=MAX_TARBALL)
        rec["tarball_bytes"] = len(data)
        ok = verify_integrity(data, dist)
        rec["integrity_ok"] = ok
        if ok is False:
            rec["status"] = "integrity_failed"
            return rec

        safe_id = identifier.replace("/", "__")
        dest = Path(args.out_dir) / f"{safe_id}@{rec['resolved_version']}"
        rec.update(safe_extract(data, dest))
        rec["extract_dir"] = str(dest)
        rec["status"] = "ok"
    except NotFound:
        rec["status"] = "not_found"
    except TooLarge:
        rec["status"] = "too_large"
    except tarfile.TarError as e:
        rec["status"] = "bad_tarball"
        rec["error"] = str(e)[:200]
    except Exception as e:                      # 网络错误等：下次续跑时会重试
        rec["status"] = "error"
        rec["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return rec


# ------------------------------------------------------------------ 读取任务
def load_targets(unified: Path, queue: Path) -> tuple[dict, dict]:
    queue_map: dict[tuple, str] = {}
    if queue.exists():
        for row in json.loads(queue.read_text(encoding="utf-8")):
            if isinstance(row, dict) and row.get("packageVersion"):
                queue_map.setdefault(
                    (row.get("candidate_name"), row.get("candidate_version"),
                     row.get("identifier")), row["packageVersion"])

    targets: dict[tuple, dict] = {}
    tool_rows: Counter = Counter()
    with unified.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("source") != "local" or r.get("package_registry") != "npm":
                continue
            ident = r.get("package_identifier")
            if not ident:
                continue
            ver = r.get("package_version")
            exact = bool(ver)
            if not ver:
                ver = queue_map.get((r.get("server_name"), r.get("server_version"), ident))
                exact = bool(ver)
            key = (ident, ver)
            targets.setdefault(key, {"exact": exact})
            tool_rows[key] += 1
    return targets, tool_rows


def load_done(manifest: Path) -> set:
    done = set()
    if manifest.exists():
        with manifest.open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # error 状态下次重试；其余状态视为已完成
                if r.get("status") not in ("error", "pending"):
                    done.add((r["identifier"], r["requested_version"]))
    return done


def summarize(manifest: Path) -> None:
    last: dict[tuple, dict] = {}
    with manifest.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            last[(r["identifier"], r["requested_version"])] = r
    recs = list(last.values())
    st = Counter(r["status"] for r in recs)
    ok = [r for r in recs if r["status"] == "ok"]
    print("\n" + "=" * 60)
    print(f"下载汇总：{len(recs)} 个包配置")
    print("=" * 60)
    for k, v in st.most_common():
        print(f"  {k}: {v}")
    if not ok:
        return
    n = len(ok)
    big = sum(1 for r in ok if r["max_js_bytes"] > 500_000)
    few = sum(1 for r in ok if 0 < r["js_files"] <= 3)
    print(f"\n成功包 {n} 个：")
    print(f"  含 TypeScript 源文件：{sum(r['ts_files'] > 0 for r in ok)}")
    print(f"  最大 JS 文件超过 500KB（疑似打包/压缩）：{big}")
    print(f"  JS 文件不超过 3 个（疑似单文件打包）：{few}")
    print(f"  没有任何 JS 文件：{sum(r['js_files'] == 0 for r in ok)}")
    print(f"  带 source map：{sum(bool(r['has_sourcemap']) for r in ok)}")
    print(f"  声明了 install 类脚本：{sum(bool(r['has_install_scripts']) for r in ok)}")
    print(f"  版本与探测时不一定一致（version_exact=false）：{sum(not r['version_exact'] for r in ok)}")
    print(f"  完整性校验：通过 {sum(r.get('integrity_ok') is True for r in ok)}，"
          f"注册表未提供 {sum(r.get('integrity_ok') is None for r in ok)}")
    deps = Counter(d for r in ok for d in r.get("dependencies") or [])
    print("  最常见的依赖（前 12）：", ", ".join(f"{d}({c})" for d, c in deps.most_common(12)))
    print(f"  解压文件总量：{sum(r['extracted_bytes'] for r in ok) / 1e6:.1f} MB")


# ------------------------------------------------------------------ 主流程
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unified", default="annotation_unified_v1.jsonl")
    ap.add_argument("--queue", default="local_probe_queue_v1.json")
    ap.add_argument("--out-dir", default="npm_sources")
    ap.add_argument("--manifest", default="npm_source_manifest_v1.jsonl")
    ap.add_argument("--registry", default=DEFAULT_REGISTRY)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="只处理随机抽取的前 N 个包（试跑用）")
    ap.add_argument("--seed", type=int, default=20260101)
    args = ap.parse_args()

    unified = Path(args.unified)
    if not unified.exists():
        raise SystemExit(f"找不到 {unified}")

    targets, tool_rows = load_targets(unified, Path(args.queue))
    print(f"本地 npm 包配置：{len(targets)} 个（对应 {sum(tool_rows.values())} 行 Tool 数据）")
    print(f"其中缺少精确版本、只能取最新版的：{sum(not t['exact'] for t in targets.values())}")

    manifest = Path(args.manifest)
    done = load_done(manifest)
    todo = [k for k in sorted(targets, key=lambda k: (k[0], k[1] or "")) if k not in done]
    if args.limit:
        random.Random(args.seed).shuffle(todo)
        todo = todo[:args.limit]
    print(f"已完成 {len(done)} 个，本次待处理 {len(todo)} 个\n")

    Path(args.out_dir).mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    counter = Counter()

    def work(key):
        ident, ver = key
        rec = fetch_one(ident, ver, targets[key]["exact"], args)
        rec["tool_rows"] = tool_rows[key]
        with lock:
            with manifest.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            counter[rec["status"]] += 1
            n = sum(counter.values())
            if n % 50 == 0 or n == len(todo):
                print(f"  进度 {n}/{len(todo)}  {dict(counter)}")

    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(work, todo))

    if manifest.exists():
        summarize(manifest)
    print(f"\n清单文件：{manifest}\n源码目录：{args.out_dir}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
