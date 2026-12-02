
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
18_batch_probe_local.py

真实执行 npm + stdio MCP Server 探测：
1. 读取 local_probe_queue_v1.json
2. 查询官方 npm Registry 元数据
3. 只接受具有唯一、明确入口的 npm 包
4. 使用 Docker 构建安装镜像，禁用 npm lifecycle scripts
5. 在无网络、非 root、只读容器中执行 initialize + tools/list
6. 保存独立 JSONL 结果，支持断点续跑

不会调用任何业务 Tool，不传入 API Key 或 Token。
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parent
QUEUE_FILE = ROOT / "local_probe_queue_v1.json"
RESULT_FILE = ROOT / "local_npm_probe_results_v1.jsonl"
REPORT_FILE = ROOT / "local_npm_probe_report_v1.json"

NPM_REGISTRY = "https://registry.npmjs.org"
CONNECT_TIMEOUT = 20
PROBE_TIMEOUT = 35

# 仅允许 npm 包名及版本号中常见的安全字符。
PACKAGE_RE = re.compile(
    r"^(?:@[a-z0-9._~-]+/)?[a-z0-9._~-]+$"
)
VERSION_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9.+_-]*$"
)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def task_id(row):
    identity = "|".join([
        str(row.get("candidate_name", "")),
        str(row.get("candidate_version", "")),
        str(row.get("registryType", "")),
        str(row.get("identifier", "")),
        str(row.get("packageVersion", "")),
        str((row.get("transport") or {}).get("type", "")),
    ])
    return digest(identity)


def append_jsonl(path, obj):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_completed(path):
    """所有已有结果都视为已处理，避免重复安装和探测。"""
    done = set()
    if not path.exists():
        return done

    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
                if row.get("task_id"):
                    done.add(row["task_id"])
            except json.JSONDecodeError:
                continue
    return done


def get_npm_metadata(package_name, version):
    """只访问官方 npm Registry，不执行包代码。"""
    if not PACKAGE_RE.fullmatch(package_name):
        raise ValueError("invalid_npm_package_name")

    if not VERSION_RE.fullmatch(version):
        raise ValueError("invalid_package_version")

    encoded_name = urllib.parse.quote(package_name, safe="@/")
    url = f"{NPM_REGISTRY}/{encoded_name}"

    request = urllib.request.Request(
        url,
        headers={"User-Agent": "local-mcp-annotation-research/1.0"},
    )

    with urllib.request.urlopen(
        request, timeout=CONNECT_TIMEOUT
    ) as response:
        if response.status != 200:
            raise RuntimeError(f"npm_http_{response.status}")
        data = json.load(response)

    metadata = (data.get("versions") or {}).get(version)
    if not isinstance(metadata, dict):
        raise LookupError("exact_version_not_found")

    return metadata


def choose_entry(metadata):
    """
    只接受明确的单一启动入口。
    多入口且目标不明确时不猜测。
    """
    bin_field = metadata.get("bin")

    if isinstance(bin_field, str):
        entry = bin_field
    elif isinstance(bin_field, dict) and bin_field:
        targets = sorted(set(str(v) for v in bin_field.values()))
        if len(targets) != 1:
            raise ValueError("ambiguous_multiple_bin_entries")
        entry = targets[0]
    else:
        raise ValueError("missing_bin_entry")

    entry_path = Path(entry)

    if (
        entry_path.is_absolute()
        or ".." in entry_path.parts
        or not entry_path.parts
        or not re.fullmatch(r"[A-Za-z0-9._/-]+", entry)
    ):
        raise ValueError("unsafe_or_invalid_bin_path")

    return entry_path.as_posix()


def image_tag(package_name, version):
    return "local-mcp-probe:" + digest(
        package_name + "@" + version
    )[:20]


def docker_image_exists(tag):
    result = subprocess.run(
        ["docker", "image", "inspect", tag],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
    )
    return result.returncode == 0


def build_image(package_name, version, tag):
    """
    单独的安装阶段：
    - 不挂载宿主机目录
    - 不传入宿主机环境变量或密钥
    - 禁止 npm lifecycle scripts
    - 运行阶段再切换为无网络隔离
    """
    if not PACKAGE_RE.fullmatch(package_name):
        raise ValueError("invalid_npm_package_name")
    if not VERSION_RE.fullmatch(version):
        raise ValueError("invalid_package_version")

    dockerfile = f"""\
FROM node:22-alpine
WORKDIR /opt/mcp
RUN npm install --ignore-scripts --no-audit --no-fund \\
    --prefix /opt/mcp "{package_name}@{version}"
"""

    import tempfile

    with tempfile.TemporaryDirectory(prefix="mcp-build-") as temp:
        context = Path(temp)
        (context / "Dockerfile").write_text(
            dockerfile, encoding="utf-8"
        )

        command = [
            "docker", "build",
            "--tag", tag,
            str(context),
        ]

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=900,
        )

        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "")[-4000:]
            raise RuntimeError(
                "docker_build_failed: " + detail
            )


async def probe_image(tag, package_name, entry):
    """
    仅 initialize 和 tools/list。
    不调用 list_tools() 返回的任何工具。
    bin 入口相对于具体 npm 包目录，而不是 node_modules 根目录。
    """
    package_entry = (
        "/opt/mcp/node_modules/" + package_name + "/" + entry
    )
    docker_args = [
        "run", "--rm", "-i",
        "--network", "none",
        "--read-only",
        "--memory=512m",
        "--cpus=0.5",
        "--pids-limit=64",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "node",
        "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=64m",
        "--entrypoint", "node",
        tag,
        package_entry,
    ]

    params = StdioServerParameters(
        command="docker",
        args=docker_args,
        env={},  # 不传入 API Key、Token 或其他宿主机环境变量
    )

    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init_result = await asyncio.wait_for(
                session.initialize(), timeout=PROBE_TIMEOUT
            )

            tools_result = await asyncio.wait_for(
                session.list_tools(), timeout=PROBE_TIMEOUT
            )

            tool_rows = []
            for tool in tools_result.tools:
                # 保留 SDK 能提供的完整字段，包括 annotations。
                if hasattr(tool, "model_dump"):
                    item = tool.model_dump(
                        mode="json",
                        by_alias=True,
                        exclude_none=False,
                    )
                else:
                    item = {
                        "name": getattr(tool, "name", None),
                        "description": getattr(tool, "description", None),
                        "inputSchema": getattr(tool, "inputSchema", None),
                        "annotations": getattr(tool, "annotations", None),
                    }
                tool_rows.append(item)

            if hasattr(init_result, "model_dump"):
                init_data = init_result.model_dump(
                    mode="json",
                    by_alias=True,
                    exclude_none=False,
                )
            else:
                init_data = str(init_result)

            return {
                "initialize": init_data,
                "tools": tool_rows,
                "tool_count": len(tool_rows),
            }


def process_one(row):
    result = {
        "task_id": task_id(row),
        "candidate_name": row.get("candidate_name"),
        "candidate_version": row.get("candidate_version"),
        "registryType": row.get("registryType"),
        "identifier": row.get("identifier"),
        "packageVersion": row.get("packageVersion"),
        "transport": row.get("transport"),
        "started_at": now(),
        "status": "started",
        "environment_supplied": False,
        "business_tools_called": False,
    }

    try:
        package_name = str(row.get("identifier") or "")
        version = str(row.get("packageVersion") or "")

        metadata = get_npm_metadata(package_name, version)
        result["npm_metadata"] = {
            "name": metadata.get("name"),
            "version": metadata.get("version"),
            "engines": metadata.get("engines"),
            "os": metadata.get("os"),
            "cpu": metadata.get("cpu"),
            "bin": metadata.get("bin"),
            "has_install_scripts": bool(
                (metadata.get("scripts") or {}).get("install")
                or (metadata.get("scripts") or {}).get("preinstall")
                or (metadata.get("scripts") or {}).get("postinstall")
            ),
        }

        entry = choose_entry(metadata)
        result["entry"] = entry

        tag = image_tag(package_name, version)
        result["image_tag"] = tag

        if not docker_image_exists(tag):
            build_image(package_name, version, tag)

        data = asyncio.run(probe_image(tag, package_name, entry))

        result.update(data)
        result["status"] = "success"
        result["finished_at"] = now()
        return result

    except urllib.error.HTTPError as exc:
        result["status"] = (
            "metadata_not_found" if exc.code == 404
            else "metadata_http_error"
        )
        result["error"] = f"HTTP {exc.code}"

    except urllib.error.URLError as exc:
        result["status"] = "metadata_network_error"
        result["error"] = str(exc.reason)

    except LookupError as exc:
        result["status"] = "metadata_version_missing"
        result["error"] = str(exc)

    except ValueError as exc:
        result["status"] = "blocked_ambiguous_or_invalid_entry"
        result["error"] = str(exc)

    except subprocess.TimeoutExpired:
        result["status"] = "build_timeout"
        result["error"] = "Docker build timed out"

    except Exception as exc:
        result["status"] = "probe_or_build_failed"
        result["error"] = f"{type(exc).__name__}: {str(exc)[:3000]}"

    result["finished_at"] = now()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--max-tasks", type=int, default=0,
        help="最多处理多少条新任务；0 表示处理全部剩余任务",
    )
    parser.add_argument(
        "--retry-failures", action="store_true",
        help="重试之前已有结果的失败任务",
    )
    args = parser.parse_args()

    if not QUEUE_FILE.exists():
        raise FileNotFoundError(QUEUE_FILE)

    # 确认 Docker daemon 可用。
    subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        check=True, timeout=20,
    )

    with QUEUE_FILE.open(encoding="utf-8") as f:
        queue = json.load(f)

    # 本版只处理 npm + stdio；其他类型保留在队列中，后续由对应适配器处理。
    tasks = [
        row for row in queue
        if row.get("registryType") == "npm"
        and (row.get("transport") or {}).get("type") == "stdio"
    ]

    existing = {}
    if RESULT_FILE.exists():
        with RESULT_FILE.open(encoding="utf-8") as f:
            for line in f:
                try:
                    obj = json.loads(line)
                    existing[obj.get("task_id")] = obj
                except json.JSONDecodeError:
                    continue

    pending = []
    for row in tasks:
        tid = task_id(row)
        previous = existing.get(tid)
        if previous is None:
            pending.append(row)
        elif args.retry_failures and previous.get("status") != "success":
            pending.append(row)

    if args.max_tasks > 0:
        pending = pending[:args.max_tasks]

    print(f"包级队列总数：{len(queue)}")
    print(f"npm + stdio 任务数：{len(tasks)}")
    print(f"已有结果数：{len(existing)}")
    print(f"本轮待处理数：{len(pending)}")
    print("业务 Tool 调用：禁用")
    print("凭据注入：禁用")
    print(f"结果文件：{RESULT_FILE}")

    started = time.monotonic()

    for index, row in enumerate(pending, 1):
        print(
            f"\n[{index}/{len(pending)}] "
            f"{row.get('identifier')}@{row.get('packageVersion')} "
            f"({row.get('candidate_name')})",
            flush=True,
        )

        result = process_one(row)
        append_jsonl(RESULT_FILE, result)
        existing[result["task_id"]] = result

        # 结果已持久化，删除本任务的临时探测镜像，避免批量运行时
        # 数千个镜像持续占用磁盘。原有 local-mcp-pretrip 镜像不受影响。
        tag = result.get("image_tag")
        if tag:
            cleanup = subprocess.run(
                ["docker", "image", "rm", tag],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if cleanup.returncode != 0:
                print(
                    "镜像清理提示：",
                    (cleanup.stderr or cleanup.stdout)[-500:],
                    flush=True,
                )

        print(
            f"状态：{result['status']}；"
            f"Tool 数：{result.get('tool_count', 0)}",
            flush=True,
        )
        if result.get("error"):
            print("原因：", result["error"][:500], flush=True)

        # 低速顺序执行，避免同时构建大量不可信包。
        time.sleep(0.2)

    statuses = {}
    total_tools = 0
    annotated_tools = 0
    for obj in existing.values():
        status = obj.get("status", "unknown")
        statuses[status] = statuses.get(status, 0) + 1

        if status == "success":
            for tool in obj.get("tools", []):
                total_tools += 1
                annotations = tool.get("annotations")
                if isinstance(annotations, dict) and annotations:
                    annotated_tools += 1

    report = {
        "generated_at": now(),
        "queue_file": QUEUE_FILE.name,
        "result_file": RESULT_FILE.name,
        "queue_total": len(queue),
        "npm_stdio_tasks": len(tasks),
        "results_record_count": len(existing),
        "status_counts": statuses,
        "successful_tool_count": total_tools,
        "tools_with_nonempty_annotations": annotated_tools,
        "annotation_coverage": (
            annotated_tools / total_tools if total_tools else None
        ),
        "this_run_processed": len(pending),
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "business_tools_called": False,
        "credentials_supplied": False,
        "limitations": [
            "本脚本只处理 npm + stdio。",
            "入口不明确的包会被跳过。",
            "安装禁用 npm lifecycle scripts。",
            "initialize 或 tools/list 失败不代表服务器一定不是 MCP Server。",
            "annotations 统计基于 SDK 解析后的结果，尚未与原始协议响应逐字段核验。",
        ],
    }

    REPORT_FILE.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n========== 本轮报告 ==========")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
