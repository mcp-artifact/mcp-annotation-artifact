#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多版本小批量：每个 (package, version) 一次 Docker 生命周期
  npm metadata → bin entry（对齐脚本 9）
  build_image + dynamic_hook（对齐脚本 22）
  initialize → tools/list → 最多 MAX_TOOLS 次 tools/call + analyze
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import importlib.util

# The pilot module sits at the project root in the original layout and under
# code/05_dynamic/ in the artifact layout; accept both.
PILOT_CANDIDATES = [
    ROOT / "22_dynamic_pilot.py",
    ROOT / "code" / "05_dynamic" / "22_dynamic_pilot.py",
]
PILOT = next((p for p in PILOT_CANDIDATES if p.exists()), None)
if PILOT is None:
    raise SystemExit(
        "22_dynamic_pilot.py not found; looked in: "
        + ", ".join(str(p) for p in PILOT_CANDIDATES)
    )

spec = importlib.util.spec_from_file_location("pilot22", PILOT)
pilot22 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot22)

SAMPLE_DEFAULT = Path("multiversion_ann/sample_packages_v1.json")
OUT_DEFAULT = Path("out_multiversion/multiversion_runs_v1.jsonl")
MAX_TOOLS = 3
NPM_REGISTRY = "https://registry.npmjs.org"
CONNECT_TIMEOUT = 20
WORKDIR = "/work"


def already_done(path: Path) -> set[tuple[str, str]]:
    done = set()
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            o = json.loads(line)
            # 成功或明确不可用的都跳过；failed 可重试
            if o.get("status") in ("ok", "list_empty", "blocked_ambiguous_or_invalid_entry",
                                     "metadata_version_missing", "metadata_not_found"):
                done.add((o.get("package") or "", o.get("version") or ""))
        except Exception:
            pass
    return done


def get_npm_metadata(package_name: str, version: str) -> dict:
    """与脚本 9 一致：只读官方 registry，取精确版本 metadata。"""
    if not pilot22.PACKAGE_RE.fullmatch(package_name):
        raise ValueError("invalid_npm_package_name")
    if not pilot22.VERSION_RE.fullmatch(version):
        raise ValueError("invalid_package_version")

    encoded_name = urllib.parse.quote(package_name, safe="@/")
    url = f"{NPM_REGISTRY}/{encoded_name}"
    request = urllib.request.Request(
        url, headers={"User-Agent": "multiversion-ann-research/1.0"}
    )
    with urllib.request.urlopen(request, timeout=CONNECT_TIMEOUT) as response:
        if response.status != 200:
            raise RuntimeError(f"npm_http_{response.status}")
        data = json.load(response)

    metadata = (data.get("versions") or {}).get(version)
    if not isinstance(metadata, dict):
        raise LookupError("exact_version_not_found")
    return metadata


def tool_row_from_mcp_tool(t: dict) -> dict:
    ann = t.get("annotations") or {}
    if not isinstance(ann, dict):
        ann = {}
    return {
        "name": t.get("name"),
        "description": t.get("description"),
        "inputSchema": t.get("inputSchema") or t.get("input_schema") or {},
        "readOnlyHint": ann.get("readOnlyHint", t.get("readOnlyHint")),
        "destructiveHint": ann.get("destructiveHint", t.get("destructiveHint")),
        "idempotentHint": ann.get("idempotentHint", t.get("idempotentHint")),
        "openWorldHint": ann.get("openWorldHint", t.get("openWorldHint")),
        "annotations_raw": ann,
    }


def run_one_version(identifier: str, version: str, args) -> dict:
    rec = {
        "package": identifier,
        "version": version,
        "status": "failed",
        "entry": None,
        "tools_list": [],
        "calls": [],
        "error": None,
        "elapsed_s": None,
    }
    t0 = time.monotonic()
    tag = None
    sess = None
    container_name = "mcp-mv-" + uuid.uuid4().hex[:12]

    try:
        # ----- 1) 与脚本 9：metadata + 唯一 bin -----
        metadata = get_npm_metadata(identifier, version)
        entry = pilot22.choose_entry(metadata.get("bin"))
        rec["entry"] = entry

        # ----- 2) 与脚本 22：带 hook 的镜像 -----
        tag = "mcp-dyn-pilot:" + pilot22.digest(
            f"{identifier}@{version}|{pilot22.digest(pilot22.HOOK.read_text())}|mv1"
        )[:20]
        if not pilot22.docker_image_exists(tag):
            pilot22.build_image(identifier, version, tag, excitation=False)

        # ----- 3) 启动容器（docker_cmd 与 22 完全一致）-----
        env = {}  # 无真实凭据；多版本 list 阶段不需要 dummy required_env
        cmd = pilot22.docker_cmd(
            tag, identifier, entry, container_name, env, WORKDIR, excitation=False
        )
        sess = pilot22.Session(cmd, pilot22.host_env())

        # ----- 4) initialize（对齐 22 run_one）-----
        sess.send({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "multiversion-ann", "version": "0.1"},
            },
        })
        sess.wait_response(1, args.init_timeout)
        sess.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

        # ----- 5) tools/list -----
        sess.send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        list_msg = sess.wait_response(2, args.init_timeout)
        if "error" in list_msg:
            rec["status"] = "list_error"
            rec["error"] = json.dumps(list_msg["error"], ensure_ascii=False)[:500]
            return rec

        tools_raw = (list_msg.get("result") or {}).get("tools") or []
        tools = [tool_row_from_mcp_tool(t) for t in tools_raw if isinstance(t, dict) and t.get("name")]
        rec["tools_list"] = tools
        if not tools:
            rec["status"] = "list_empty"
            rec["error"] = "empty_tools_list"
            return rec

        # ----- 6) 同容器内最多 MAX_TOOLS 次 call + analyze（对齐 22）-----
        for i, t in enumerate(tools[:MAX_TOOLS]):
            schema = t.get("inputSchema") or {}
            call_args = pilot22.gen_args(schema, WORKDIR)
            call_id = 10 + i
            # 清空本轮前事件（保留 startup；analyze 会跳过 phase=startup）
            # 不强制 clear，与 22 单工具一容器略有不同；多 tool 时事件可能累积
            # 为更干净：每个 tool 记录 call 前后 event 切片
            with sess._lock:
                n_before = len(sess.events)

            try:
                sess.send({
                    "jsonrpc": "2.0",
                    "id": call_id,
                    "method": "tools/call",
                    "params": {"name": t["name"], "arguments": call_args},
                })
                msg = sess.wait_response(call_id, args.call_timeout)
            except TimeoutError:
                rec["calls"].append({
                    "tool_name": t["name"],
                    "args": call_args,
                    "status": "timeout",
                    "dynamic_class": None,
                    "blocked_by_validation": None,
                    "result_text": "",
                })
                continue
            except ConnectionError as e:
                rec["calls"].append({
                    "tool_name": t["name"],
                    "args": call_args,
                    "status": "server_exited",
                    "dynamic_class": None,
                    "blocked_by_validation": None,
                    "result_text": str(e)[:300],
                })
                break

            if "error" in msg:
                text = json.dumps(msg["error"], ensure_ascii=False)[:300]
                status = "rpc_error"
                if (msg["error"] or {}).get("code") == -32602:
                    text += " invalid params"
            else:
                res = msg.get("result") or {}
                text = " ".join(
                    c.get("text", "") for c in (res.get("content") or [])
                    if isinstance(c, dict)
                )[:300]
                status = "tool_error" if res.get("isError") else "ok"

            time.sleep(args.post_wait)
            with sess._lock:
                events = list(sess.events[n_before:])

            analysis = pilot22.analyze(events, call_args, WORKDIR)
            rec["calls"].append({
                "tool_name": t["name"],
                "args": call_args,
                "status": status,
                "dynamic_class": analysis.get("dynamic_class"),
                "flags": analysis.get("flags"),
                "event_counts": analysis.get("event_counts"),
                "blocked_by_validation": (
                    status in ("tool_error", "rpc_error") and pilot22.looks_blocked(text)
                ),
                "result_text": text[:300],
            })

        rec["status"] = "ok"
        rec["stderr_tail"] = list(sess.stderr_tail)[-8:]
    except LookupError as e:
        rec["status"] = "metadata_version_missing"
        rec["error"] = str(e)
    except ValueError as e:
        # ambiguous bin / invalid name
        rec["status"] = "blocked_ambiguous_or_invalid_entry"
        rec["error"] = str(e)
    except urllib.error.HTTPError as e:
        rec["status"] = "metadata_not_found" if e.code == 404 else "metadata_http_error"
        rec["error"] = f"HTTP {e.code}"
    except Exception as e:
        rec["status"] = "failed"
        rec["error"] = f"{type(e).__name__}: {str(e)[:800]}"
        if sess is not None:
            rec["stderr_tail"] = list(sess.stderr_tail)[-12:]
    finally:
        rec["elapsed_s"] = round(time.monotonic() - t0, 2)
        if sess is not None:
            try:
                sess.close()
            except Exception:
                pass
        try:
            subprocess_rm = __import__("subprocess")
            subprocess_rm.run(
                ["docker", "rm", "-f", container_name],
                stdout=subprocess_rm.DEVNULL,
                stderr=subprocess_rm.DEVNULL,
                timeout=30,
            )
        except Exception:
            pass
        if tag and not args.keep_images:
            try:
                pilot22.remove_image(tag)
            except Exception:
                pass
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=Path, default=SAMPLE_DEFAULT)
    ap.add_argument("--out", type=Path, default=OUT_DEFAULT)
    ap.add_argument("--limit-packages", type=int, default=0)
    ap.add_argument("--init-timeout", type=float, default=35)
    ap.add_argument("--call-timeout", type=float, default=25)
    ap.add_argument("--post-wait", type=float, default=1.0)
    ap.add_argument("--keep-images", action="store_true")
    args = ap.parse_args()

    if not pilot22.HOOK.exists():
        raise SystemExit(f"missing dynamic_hook.js at {pilot22.HOOK}")

    doc = json.loads(args.sample.read_text(encoding="utf-8"))
    packages = doc["packages"]
    if args.limit_packages > 0:
        packages = packages[: args.limit_packages]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    done = already_done(args.out)

    import subprocess
    subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        check=True, timeout=20, stdout=subprocess.DEVNULL,
    )
    try:
        nc, ni = pilot22.sweep_leftovers()
        if nc or ni:
            print(f"启动前清理遗留：容器 {nc} 镜像 {ni}")
    except Exception:
        pass

    print(f"packages={len(packages)} done_keys={len(done)} out={args.out}")

    with args.out.open("a", encoding="utf-8") as f:
        for i, item in enumerate(packages, 1):
            pkg = item["package"]
            versions = item.get("versions") or []
            print(f"\n[{i}/{len(packages)}] {pkg} {versions}", flush=True)
            for ver in versions:
                if (pkg, ver) in done:
                    print(f"  skip {pkg}@{ver}", flush=True)
                    continue
                print(f"  run {pkg}@{ver} ...", flush=True)
                rec = run_one_version(pkg, ver, args)
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                print(
                    f"  -> {rec['status']} entry={rec.get('entry')} "
                    f"tools={len(rec.get('tools_list') or [])} "
                    f"calls={len(rec.get('calls') or [])} "
                    f"err={rec.get('error')}",
                    flush=True,
                )

    try:
        print("残留(容器,镜像)=", pilot22.residual_report())
    except Exception:
        pass


if __name__ == "__main__":
    main()