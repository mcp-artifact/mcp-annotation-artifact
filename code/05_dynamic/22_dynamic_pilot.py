#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 4：动态沙箱试点。

对试点清单里的每个本地 npm 工具：
  1. 沿用脚本 9 的方式构建镜像（npm install --ignore-scripts），额外把 dynamic_hook.js 拷进镜像；
  2. 为每个工具启动一个全新的容器（无网络、只读文件系统、去掉特权、非 root），
     容器里只有 /work（内存盘，可写，预置 canary 文件）和 /tmp 可写；
  3. 按 inputSchema 用规则生成最小参数（不用 LLM），发送 initialize 和一次 tools/call；
  4. 钩子把文件写入/删除、网络请求、子进程等“尝试”记录到 stderr，本脚本收集并分类。

安全边界：
  * 容器无网络（--network none），不挂载任何宿主机目录，不传真实凭据；
    必填环境变量只填 dummy 值，由于无网络，不会产生任何真实调用。
  * 这一步会真正调用业务工具（和脚本 9 不同），记录里 business_tool_called=true。
  * 只对本地 npm 包运行。不要对云端第三方服务做同样的事。

输入：pilot_tools_v1.json（脚本 21 生成）、npm_source_manifest_v1.jsonl（脚本 14，用来取 bin 入口）
输出：dynamic_pilot_results_v1.jsonl（支持断点续跑）

用法：
  python3 22_dynamic_pilot.py --limit-packages 3      # 先试 3 个包
  python3 22_dynamic_pilot.py                         # 全部试点工具

事件类别（dynamic_class，按严重程度从高到低）：
  fs_substantive  在工作目录、参数指向的路径或其他非附带目录写/删/改名/建目录
  proc_spawn      起子进程
  net_nonget      POST/PUT/PATCH/DELETE 请求
  net_get         GET/HEAD 请求
  net_unknown     只看到连接或 DNS 尝试，或 WebSocket
  fs_incidental   只在家目录配置/缓存、/tmp、包目录写入
  no_event        没有观察到任何事件
注意：no_event 不等于“没有副作用”。参数很可能在校验阶段就被拒绝了（blocked_by_validation）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOOK = ROOT / "dynamic_hook.js"
PREFIX = "__MCP_EVIDENCE__"
PACKAGE_RE = re.compile(r"^(?:@[a-z0-9._~-]+/)?[a-z0-9._~-]+$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_-]*$")
FORBIDDEN_ENV = {"NODE_OPTIONS", "PATH", "HOME", "NODE_PATH", "MCP_PILOT_WORKDIR", "LD_PRELOAD",
                 "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES"}
CLASS_ORDER = ["fs_substantive", "proc_spawn", "net_nonget", "net_get",
               "net_unknown", "fs_incidental", "no_event"]

import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
try:
    from excitation.llm_arg_fallback import fallback_args, looks_like_credential_failure
except ImportError:
    fallback_args = None
    def looks_like_credential_failure(text: str) -> bool:
        return False

def now():
    return datetime.now(timezone.utc).isoformat()


def digest(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ 参数生成（规则，不用 LLM）
def gen_value(schema, name, workdir, depth=0):
    if not isinstance(schema, dict) or depth > 3:
        return "test"
    # 第一轮就尊重 schema 约束（enum/const/default 优先）
    if "const" in schema:
        return schema["const"]
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]
    if "default" in schema:
        return schema["default"]
    for k in ("anyOf", "oneOf", "allOf"):
        if isinstance(schema.get(k), list) and schema[k]:
            return gen_value(schema[k][0], name, workdir, depth + 1)
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)
    if t is None:
        t = "object" if "properties" in schema else ("array" if "items" in schema else "string")
    lname = (name or "").lower()
    desc = str(schema.get("description") or "").lower()

    if t == "string":
        fmt = (schema.get("format") or "").lower()
        if fmt in ("uri", "url") or any(k in lname for k in ("url", "uri", "endpoint", "link", "webhook")):
            v = "http://example.invalid/x"
        elif fmt == "email" or "email" in lname:
            v = "test@example.invalid"
        elif fmt == "date":
            v = "2024-01-01"
        elif fmt in ("date-time", "datetime"):
            v = "2024-01-01T00:00:00Z"
        elif fmt == "uuid" or lname.endswith("uuid") or lname.endswith("_uuid"):
            v = "00000000-0000-4000-8000-000000000001"
        elif (
            "base64" in lname
            or "base64" in desc
            or schema.get("contentEncoding") == "base64"
            or "snapshot" in lname
        ):
            import base64
            v = base64.b64encode(b'{"test": 1}').decode()
        elif (
            any(k in lname for k in ("json", "payload", "schema_str"))
            or "json" in desc
            or schema.get("contentMediaType") == "application/json"
        ):
            v = '{"test": 1}'
        elif any(k in lname for k in ("dir", "folder")):
            v = f"{workdir}/canary"
        elif any(k in lname for k in ("path", "file")):
            if "json" in lname:
                v = f"{workdir}/config.json"
            elif "csv" in lname:
                v = f"{workdir}/records.csv"
            elif "sql" in lname or "db" in lname:
                v = f"{workdir}/app.sqlite"
            else:
                v = f"{workdir}/notes.txt"
        else:
            v = "test"
        ml = schema.get("minLength")
        if isinstance(ml, int) and len(v) < ml:
            v = v + "x" * (ml - len(v))
        return v
    if t in ("integer", "number"):
        mn = schema.get("minimum")
        return mn if isinstance(mn, (int, float)) else 1
    if t == "boolean":
        return False
    if t == "array":
        items = schema.get("items")
        mi = schema.get("minItems")
        # 至少 1 个元素，减少 Expected array / minItems 类校验失败
        n = mi if isinstance(mi, int) and mi >= 1 else 1
        if not isinstance(items, dict):
            items = {}
        return [gen_value(items, name, workdir, depth + 1) for _ in range(n)]
    if t == "object":
        props = schema.get("properties") or {}
        req = schema.get("required") or []
        keys = [k for k in req if isinstance(k, str)]
        if not keys:
            # 无 required 时也填少量属性，便于激发
            keys = [k for k in list(props.keys())[:6] if isinstance(k, str)]
        return {k: gen_value(props.get(k), k, workdir, depth + 1) for k in keys}
    return "test"


def gen_args(input_schema, workdir):
    if not isinstance(input_schema, dict):
        return {}
    v = gen_value({**input_schema, "type": input_schema.get("type") or "object"}, "", workdir)
    return v if isinstance(v, dict) else {}


def resolve_args(item, workdir):
    """Prefer explicit arg_override; otherwise schema-driven gen_args."""
    override = item.get("arg_override")
    if isinstance(override, dict) and override:
        return override, "override"
    return gen_args(item.get("input_schema"), workdir), "placeholder"
    
def dummy_env(required_env, workdir):
    env = {}
    for e in required_env or []:
        name = (e or {}).get("name")
        if not name or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or name in FORBIDDEN_ENV:
            continue
        fmt = str(e.get("format") or "").lower()
        choices = e.get("choices")
        if isinstance(choices, list) and choices:
            v = str(choices[0])
        elif fmt == "number":
            v = "1"
        elif fmt == "boolean":
            v = "false"
        elif fmt == "filepath":
            v = f"{workdir}/canary/a.txt"
        elif any(k in name.upper() for k in ("URL", "URI", "ENDPOINT", "HOST")):
            v = "http://example.invalid"
        else:
            v = "dummy-" + name.lower()
        env[name] = v
    return env


# ------------------------------------------------------------------ 入口选择（与脚本 9 一致）
def choose_entry(bin_field):
    if isinstance(bin_field, str):
        entry = bin_field
    elif isinstance(bin_field, dict) and bin_field:
        targets = sorted(set(str(v) for v in bin_field.values()))
        if len(targets) != 1:
            raise ValueError("ambiguous_multiple_bin_entries")
        entry = targets[0]
    else:
        raise ValueError("missing_bin_entry")
    p = Path(entry)
    if p.is_absolute() or ".." in p.parts or not p.parts or not re.fullmatch(r"[A-Za-z0-9._/-]+", entry):
        raise ValueError("unsafe_or_invalid_bin_path")
    return p.as_posix()


# ------------------------------------------------------------------ Docker
def docker_image_exists(tag):
    return subprocess.run(["docker", "image", "inspect", tag], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=15).returncode == 0


def _docker(args, timeout=60):
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        class R:  # 统一返回对象
            returncode, stdout, stderr = 1, "", str(e)
        return R()


def remove_image(tag):
    """删除镜像并确认；失败则返回 False。"""
    if not tag:
        return True
    _docker(["image", "rm", "-f", tag])
    return not docker_image_exists(tag)


def sweep_leftovers():
    """清理本脚本遗留的容器(mcp-pilot-*)、镜像(mcp-dyn-pilot)与悬空构建层。返回 (容器数, 镜像数)。"""
    nc = ni = 0
    r = _docker(["ps", "-aq", "--filter", "name=mcp-pilot-"])
    for cid in r.stdout.split():
        _docker(["rm", "-f", cid], 30)
        nc += 1
    r = _docker(["images", "-q", "mcp-dyn-pilot"])
    for iid in sorted(set(r.stdout.split())):
        _docker(["image", "rm", "-f", iid])
        ni += 1
    _docker(["image", "prune", "-f"])  # 仅删除悬空(<none>)镜像
    return nc, ni


def residual_report():
    c = _docker(["ps", "-aq", "--filter", "name=mcp-pilot-"]).stdout.split()
    i = _docker(["images", "-q", "mcp-dyn-pilot"]).stdout.split()
    return len(c), len(set(i))


def build_image(package, version, tag, excitation=False):
    if not PACKAGE_RE.fullmatch(package) or not VERSION_RE.fullmatch(version):
        raise ValueError("invalid_package_or_version")
    dockerfile = (
        "FROM node:22-alpine\n"
        "WORKDIR /opt/mcp\n"
        f'RUN npm install --ignore-scripts --no-audit --no-fund --prefix /opt/mcp "{package}@{version}"\n'
        "COPY dynamic_hook.js /hook/dynamic_hook.js\n"
    )
    if excitation:
        dockerfile += (
            "COPY mock_proxy.js /hook/mock_proxy.js\n"
            "COPY excitation_entrypoint.js /hook/excitation_entrypoint.js\n"
        )
    with tempfile.TemporaryDirectory(prefix="mcp-dyn-build-") as tmp:
        ctx = Path(tmp)
        (ctx / "Dockerfile").write_text(dockerfile, encoding="utf-8")
        shutil.copy(HOOK, ctx / "dynamic_hook.js")
        if excitation:
            shutil.copy(ROOT / "excitation" / "mock_proxy.js", ctx / "mock_proxy.js")
            shutil.copy(ROOT / "excitation" / "excitation_entrypoint.js",
                        ctx / "excitation_entrypoint.js")
        r = subprocess.run(
            ["docker", "build", "--tag", tag, str(ctx)],
            capture_output=True, text=True, timeout=900,
        )
        if r.returncode != 0:
            raise RuntimeError("docker_build_failed: " + (r.stderr or r.stdout)[-1500:])

def docker_cmd(tag, package, entry, name, env, workdir, excitation=False):
    args = [
        "docker", "run", "--rm", "-i", "--name", name,
        "--network", "none", "--read-only", "--memory=512m", "--cpus=0.5", "--pids-limit=64",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "node",
        "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=64m",
        "--tmpfs", f"{workdir}:rw,nosuid,nodev,noexec,size=64m,mode=1777",
        "-w", workdir,
        "-e", f"HOME={workdir}/home",
        "-e", f"MCP_PILOT_WORKDIR={workdir}",
        "-e", "NODE_OPTIONS=--require=/hook/dynamic_hook.js",
    ]
    if excitation:
        args += [
            "-e", "HTTP_PROXY=http://127.0.0.1:18080",
            "-e", "HTTPS_PROXY=http://127.0.0.1:18080",
            "-e", "http_proxy=http://127.0.0.1:18080",
            "-e", "https_proxy=http://127.0.0.1:18080",
            "-e", "NO_PROXY=localhost,127.0.0.1",
            "-e", "no_proxy=localhost,127.0.0.1",
        ]
    for k, v in env.items():
        args += ["-e", f"{k}={v}"]
    server_js = f"/opt/mcp/node_modules/{package}/{entry}"
    if excitation:
        args += ["--entrypoint", "node", tag,
                 "/hook/excitation_entrypoint.js", server_js]
    else:
        args += ["--entrypoint", "node", tag, server_js]
    return args

def host_env():
    keep = ("PATH", "HOME", "USER", "LANG", "DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CONTEXT", "XDG_RUNTIME_DIR")
    return {k: os.environ[k] for k in keep if k in os.environ}


# ------------------------------------------------------------------ 最小 JSON-RPC 会话（不依赖 MCP SDK）
class Session:
    def __init__(self, cmd, env, cwd=None):
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env, cwd=cwd, text=True,
                                     bufsize=1, encoding="utf-8", errors="replace")
        self.q: queue.Queue = queue.Queue()
        self.events: list[dict] = []
        self.stderr_tail: deque = deque(maxlen=25)
        self.stdout_noise = 0
        self._lock = threading.Lock()
        for target in (self._read_out, self._read_err):
            threading.Thread(target=target, daemon=True).start()

    def _read_out(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    self.q.put(json.loads(line))
                except json.JSONDecodeError:
                    self.stdout_noise += 1
        except Exception:
            pass
        self.q.put(None)

    def _read_err(self):
        try:
            for line in self.proc.stderr:
                if line.startswith(PREFIX):
                    try:
                        ev = json.loads(line[len(PREFIX):])
                        with self._lock:
                            self.events.append(ev)
                    except json.JSONDecodeError:
                        pass
                else:
                    self.stderr_tail.append(line.rstrip()[:300])
        except Exception:
            pass

    def send(self, obj):
        self.proc.stdin.write(json.dumps(obj) + "\n")
        self.proc.stdin.flush()

    def wait_response(self, rid, timeout):
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"no response for id={rid}")
            try:
                msg = self.q.get(timeout=left)
            except queue.Empty:
                raise TimeoutError(f"no response for id={rid}")
            if msg is None:
                raise ConnectionError("server closed stdout")
            if not isinstance(msg, dict):
                continue
            if msg.get("id") == rid and ("result" in msg or "error" in msg):
                return msg
            if "method" in msg and "id" in msg:       # 服务器发来的请求：不支持，礼貌拒绝
                if msg["method"] == "ping":
                    self.send({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
                else:
                    self.send({"jsonrpc": "2.0", "id": msg["id"],
                               "error": {"code": -32601, "message": "not supported by pilot client"}})

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=4)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


# ------------------------------------------------------------------ 事件分类
def classify_path(p, workdir, arg_paths):
    if not isinstance(p, str) or p.startswith("fd:"):
        return "other"
    if p == f"{workdir}/home" or p.startswith(f"{workdir}/home/"):
        return "incidental"
    if p in arg_paths or p == f"{workdir}/canary" or p.startswith(f"{workdir}/canary/"):
        return "substantive"
    if p == workdir or p.startswith(workdir + "/"):
        return "substantive"
    if any(seg in p for seg in ("/.cache/", "/.config/", "/.npm/", "/.local/")):
        return "incidental"
    for pre in ("/tmp", "/home/node", "/opt/mcp", "/root", "/var/tmp"):
        if p == pre or p.startswith(pre + "/"):
            return "incidental"
    return "other"


def analyze(events, args, workdir):
    arg_paths = {v for v in _walk_strings(args)}
    counts = Counter()
    call_events = []
    startup = 0
    for ev in events:
        ph = ev.get("phase")
        if ph == "startup":
            startup += 1
            continue
        if ev.get("kind") == "marker":
            continue
        ev = dict(ev)
        if ev["kind"].startswith("fs_"):
            cls = classify_path(ev.get("path"), workdir, arg_paths)
            if ev.get("path2"):
                c2 = classify_path(ev.get("path2"), workdir, arg_paths)
                if c2 != "incidental" and cls == "incidental":
                    cls = c2
            ev["path_class"] = cls
        call_events.append(ev)
        counts[ev["kind"] + (":" + ev["path_class"] if "path_class" in ev else "")] += 1

    def has(pred):
        return any(pred(e) for e in call_events)

    flags = {
        "fs_substantive": has(lambda e: e["kind"].startswith("fs_") and e["path_class"] in ("substantive", "other")),
        "proc_spawn": has(lambda e: e["kind"] == "proc_spawn"),
        "net_nonget": has(lambda e: e["kind"] == "net_http" and e.get("method") not in ("GET", "HEAD", "WS")),
        "net_get": has(lambda e: e["kind"] == "net_http" and e.get("method") in ("GET", "HEAD")),
        "net_unknown": has(lambda e: e["kind"] in ("net_connect", "net_dns")
                           or (e["kind"] == "net_http" and e.get("method") == "WS")),
        "fs_incidental": has(lambda e: e["kind"].startswith("fs_") and e["path_class"] == "incidental"),
    }
    dyn = next((c for c in CLASS_ORDER[:-1] if flags[c]), "no_event")
    return {
        "dynamic_class": dyn, "flags": flags, "event_counts": dict(counts),
        "startup_event_count": startup, "call_events": call_events[:60],
    }


def _walk_strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _walk_strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _walk_strings(v)


VALIDATION_RE = re.compile(
    r"(?<![.\w])invalid(?!\w)|required|validation|expected|must be|schema|missing|unrecognized"
    r"|not valid json|unexpected token|json parse|cannot parse|failed to parse", re.I)
NETWORK_ERR_RE = re.compile(
    r"EAI_AGAIN|ENOTFOUND|ECONNREFUSED|ENETUNREACH|getaddrinfo|fetch failed|network error|network is unreachable", re.I)


def looks_blocked(text):
    """文本像是参数校验/解析失败，且不是单纯的网络错误。example.invalid 之类的主机名先抹掉再匹配。"""
    t = re.sub(r"[\w.-]*\.invalid\b", "<host>", text or "", flags=re.I)
    if NETWORK_ERR_RE.search(t):
        return False
    return bool(VALIDATION_RE.search(t))


# ------------------------------------------------------------------ 单个工具
def run_one(item, cmd_builder, workdir, args):
    rec = {
        "sample_id": item.get("sample_id"), "identifier": item["identifier"], "version": item.get("version"),
        "tool_name": item["tool_name"], "started_at": now(),
        "business_tool_called": True, "network_mode": "none", "runner": args.runner,
        "human": item.get("human"), "declared": item.get("declared"), "bucket": item.get("bucket"),
    }
    call_args, arg_source = resolve_args(item, workdir)
    env = dummy_env(item.get("required_env"), workdir)
    rec["args"] = call_args
    rec["arg_source"] = arg_source
    rec["call_rounds"] = []
    rec["excitation"] = bool(getattr(args, "excitation", False))
    rec["env_supplied_names"] = sorted(env)

    cmd, cleanup, cwd = cmd_builder(env)
    sess = None
    try:
        sess = Session(cmd, host_env() if args.runner == "docker" else {**host_env(), **env_local(workdir, env)}, cwd=cwd)
        t0 = time.monotonic()
        try:
            sess.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "annotation-research-pilot", "version": "0.1"}}})
            sess.wait_response(1, args.init_timeout)
        except Exception as e:
            rec.update(status="start_failed", error=f"{type(e).__name__}: {e}")
            rec["stderr_tail"] = list(sess.stderr_tail)
            return rec
        sess.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        
        def do_call(call_id, arguments):
            sess.send({
                "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                "params": {"name": item["tool_name"], "arguments": arguments},
            })
            try:
                msg = sess.wait_response(call_id, args.call_timeout)
            except TimeoutError:
                return "timeout", ""
            except ConnectionError as e:
                return "server_exited", str(e)
            if "error" in msg:
                text = json.dumps(msg["error"], ensure_ascii=False)[:300]
                if (msg["error"] or {}).get("code") == -32602:
                    text += " invalid params"
                return "rpc_error", text
            res = msg.get("result") or {}
            text = " ".join(
                c.get("text", "") for c in (res.get("content") or [])
                if isinstance(c, dict)
            )[:300]
            return ("tool_error" if res.get("isError") else "ok"), text

        status, text = do_call(2, call_args)
        rec["call_rounds"].append({
            "round": 1, "args": call_args, "status": status,
            "arg_source": arg_source, "result_text": text[:300],
        })
        rec["status"] = status
        rec["result_text"] = text
        rec["blocked_by_validation"] = (
            status in ("tool_error", "rpc_error") and looks_blocked(text)
        )

        if (
            getattr(args, "excitation", False)
            and status in ("tool_error", "rpc_error")
            and not looks_like_credential_failure(text)
            and fallback_args is not None
        ):
            new_args, src = fallback_args(
                item["tool_name"],
                item.get("description") or "",
                item.get("input_schema"),
                text,
                use_ollama=getattr(args, "excitation_llm", False),
                ollama_model=getattr(args, "ollama_model", "qwen2.5-coder:7b"),
                ollama_host=getattr(args, "ollama_host", "http://127.0.0.1:11434"),
                seed_root=workdir,
            )
            if new_args and new_args != call_args:
                status2, text2 = do_call(3, new_args)
                rec["call_rounds"].append({
                    "round": 2, "args": new_args, "status": status2,
                    "arg_source": src, "result_text": text2[:300],
                })
                rec["args"] = new_args
                rec["arg_source"] = src
                rec["status"] = status2
                rec["result_text"] = text2
                rec["blocked_by_validation"] = (
                    status2 in ("tool_error", "rpc_error") and looks_blocked(text2)
                )

        time.sleep(args.post_wait)                 # 等异步事件
        rec["elapsed_s"] = round(time.monotonic() - t0, 2)
        with sess._lock:
            events = list(sess.events)
        rec.update(analyze(events, call_args, workdir))
        rec["stdout_noise_lines"] = sess.stdout_noise
        rec["stderr_tail"] = list(sess.stderr_tail)[-8:]
        return rec
    finally:
        if sess:
            sess.close()
        cleanup()


def env_local(workdir, env):
    return {"HOME": f"{workdir}/home", "MCP_PILOT_WORKDIR": workdir, **env}


# ------------------------------------------------------------------ 主流程
def summarize(path):
    last = {}
    for line in open(path, encoding="utf-8"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        last[(r.get("identifier"), r.get("version"), r.get("tool_name"), r.get("sample_id"))] = r
    recs = list(last.values())
    print("\n" + "=" * 66)
    print(f"试点结果：{len(recs)} 个工具")
    print("=" * 66)
    print("状态：", dict(Counter(r.get("status") for r in recs)))
    done = [r for r in recs if r.get("dynamic_class")]
    print("动态类别：", dict(Counter(r["dynamic_class"] for r in done).most_common()))
    print("因参数校验被拒绝（blocked_by_validation）：",
          sum(bool(r.get("blocked_by_validation")) for r in done), "/", len(done))
    hum = [r for r in done if (r.get("human") or {}).get("rw")]
    if hum:
        print("\n动态类别 × 人工标签（复核后）：")
        tab = defaultdict(Counter)
        for r in hum:
            tab[r["human"]["rw"]][r["dynamic_class"]] += 1
        cols = CLASS_ORDER
        print("  " + f"{'':<9}" + "".join(f"{c:>16}" for c in cols))
        for lab in ("read", "write", "unclear"):
            if lab in tab:
                print("  " + f"{lab:<9}" + "".join(f"{tab[lab][c]:>16}" for c in cols))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", default="pilot_tools_v1.json")
    ap.add_argument("--manifest", default="npm_source_manifest_v1.jsonl")
    ap.add_argument("--out", default="dynamic_pilot_results_v1.jsonl")
    ap.add_argument("--runner", choices=["docker", "local"], default="docker")
    ap.add_argument("--local-entry", help="仅 --runner local：你自己写的测试用服务器脚本")
    ap.add_argument("--i-understand-local-is-unsandboxed", action="store_true")
    ap.add_argument("--limit-packages", type=int, default=0)
    ap.add_argument("--init-timeout", type=float, default=30)
    ap.add_argument("--call-timeout", type=float, default=25)
    ap.add_argument("--post-wait", type=float, default=1.0)
    ap.add_argument("--keep-images", action="store_true")
    ap.add_argument("--cleanup-only", action="store_true", help="只清理遗留容器/镜像后退出")
    ap.add_argument("--excitation", action="store_true",
                    help="seed /work, mock proxy, retry args on tool_error")
    ap.add_argument("--excitation-llm", action="store_true",
                    help="use Ollama when retrying args")
    ap.add_argument("--ollama-model", default="qwen2.5-coder:7b")
    ap.add_argument("--ollama-host", default="http://127.0.0.1:11434")
    args = ap.parse_args()

    items = json.loads(Path(args.pilot).read_text(encoding="utf-8"))["items"]
    groups: dict[tuple, list] = defaultdict(list)
    for it in items:
        groups[(it["identifier"], it.get("version"))].append(it)
    keys = sorted(groups)
    if args.limit_packages:
        keys = keys[:args.limit_packages]

    out = Path(args.out)
    done = set()
    if out.exists():
        for line in out.open(encoding="utf-8"):
            try:
                r = json.loads(line)
                if r.get("status") not in ("start_failed",):
                    done.add((r["identifier"], r.get("version"), r["tool_name"], r.get("sample_id")))
            except (json.JSONDecodeError, KeyError):
                pass

    bins = {}
    if Path(args.manifest).exists():
        for line in open(args.manifest, encoding="utf-8"):
            try:
                m = json.loads(line)
                bins[(m["identifier"], m["requested_version"])] = m.get("bin")
            except (json.JSONDecodeError, KeyError):
                pass

    if args.runner == "docker":
        subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], check=True, timeout=20,
                       stdout=subprocess.DEVNULL)
        workdir = "/work"
        nc, ni = sweep_leftovers()
        if nc or ni:
            print(f"启动前清理了上次遗留：容器 {nc} 个，镜像 {ni} 个")
        if args.cleanup_only:
            print("残留(容器, 镜像) =", residual_report())
            return 0
    else:
        if not (args.i_understand_local_is_unsandboxed and args.local_entry):
            raise SystemExit("--runner local 没有任何沙箱，仅用于测试你自己写的假服务器：\n"
                             "需要 --local-entry 和 --i-understand-local-is-unsandboxed。绝对不要拿它运行真实的 npm 包。")
        workdir = None

    print(f"试点工具 {len(items)} 个，涉及包 {len(groups)} 个，本次处理包 {len(keys)} 个，运行方式 {args.runner}")
    print("注意：这一步会在无网络的沙箱里真正调用业务工具。")

    cleanup_failures = []
    for n, key in enumerate(keys, 1):
        identifier, version = key
        todo = [it for it in groups[key] if (identifier, version, it["tool_name"], it.get("sample_id")) not in done]
        if not todo:
            continue
        print(f"\n[{n}/{len(keys)}] {identifier}@{version}：{len(todo)} 个工具", flush=True)

        tag = None
        build_error = None
        entry = None
        if args.runner == "docker":
            try:
                entry = choose_entry(bins.get(key))
                tag = "mcp-dyn-pilot:" + digest(
                    f"{identifier}@{version}|{digest(HOOK.read_text())}|exc={int(args.excitation)}"
                )[:20]
                if not docker_image_exists(tag):
                    build_image(identifier, version, tag, excitation=args.excitation)
            except Exception as e:
                build_error = f"{type(e).__name__}: {str(e)[:600]}"

        try:
            for it in todo:
                if build_error:
                    rec = {"sample_id": it.get("sample_id"), "identifier": identifier, "version": version,
                           "tool_name": it["tool_name"], "status": "build_or_entry_failed", "error": build_error,
                           "human": it.get("human"), "business_tool_called": False}
                else:
                    if args.runner == "docker":
                        wd = workdir

                        def builder(env, _tag=tag, _id=identifier, _entry=entry):
                            name = "mcp-pilot-" + uuid.uuid4().hex[:12]
                            cmd = docker_cmd(
                                _tag, _id, _entry, name, env, wd,
                                excitation=args.excitation,
                            )

                            def cleanup():
                                subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL, timeout=30)
                            return cmd, cleanup, None
                    else:
                        wd = tempfile.mkdtemp(prefix="pilot-work-")

                        def builder(env, _wd=wd):
                            cmd = ["node", "--require", str(HOOK), args.local_entry]
                            return cmd, (lambda: shutil.rmtree(_wd, ignore_errors=True)), _wd
                    rec = run_one(it, builder, wd, args)
                with out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                print(f"  {it['tool_name']}: {rec.get('status')} / {rec.get('dynamic_class', '-')}", flush=True)

        finally:
            if tag and not args.keep_images:
                if not remove_image(tag):
                    cleanup_failures.append(tag)
                    print(f"  警告：镜像 {tag} 未能删除", flush=True)

    if args.runner == "docker" and not args.keep_images:
        sweep_leftovers()
        rc, ri = residual_report()
        print(f"\n清理检查：残留容器 {rc}，残留镜像 {ri}，删除失败 {len(cleanup_failures)}")
    if out.exists():
        summarize(out)
    print(f"\n结果文件：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
