
import asyncio
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


# ==================== 基本配置 ====================

BASE_DIR = Path(__file__).resolve().parent

# INPUT_FILE = BASE_DIR / "latest_cloud_candidates.json"
INPUT_FILE = BASE_DIR / os.getenv(
    "MCP_INPUT_FILE",
    "latest_cloud_candidates.json",
)
AUTH_FILE = BASE_DIR / "auth_config.json"
OUTPUT_FILE = BASE_DIR / "probe_results_v3.jsonl"

# 同时最多探测多少个 URL
CONCURRENCY = 5

# 单次探测的总超时时间
TIMEOUT_SECONDS = 40

# 首次请求之外，最多再重试 2 次
MAX_RETRIES = 2

# 每隔多少个 URL 输出一次进度
PROGRESS_INTERVAL = 25


# ==================== 文件与数据处理 ====================

def load_json(path, default=None):
    if not path.exists():
        return default

    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def normalize_record(record):
    """把 Registry 记录转换为便于保存的基本信息。"""
    return {
        "name": record.get("name"),
        "version": record.get("version"),
        "description": record.get("description"),
        "repository": record.get("repository"),
        "candidate_category": record.get("candidate_category"),
    }


def get_record_urls(record):
    """优先使用已整理的 remote_urls；必要时从 remotes 补充。"""
    urls = record.get("remote_urls") or []

    if not urls:
        urls = [
            remote.get("url")
            for remote in (record.get("remotes") or [])
            if isinstance(remote, dict)
        ]

    result = []
    for url in urls:
        if (
            isinstance(url, str)
            and url.startswith(("http://", "https://"))
        ):
            result.append(url)

    return result


def build_url_index(records):
    """
    URL 去重，但保留每个 URL 对应的全部 Registry 记录。
    同一 URL 可能被多个 Registry 条目引用。
    """
    index = {}

    for record in records:
        for url in get_record_urls(record):
            if url not in index:
                index[url] = {
                    "url": url,
                    "server_records": [],
                }

            index[url]["server_records"].append(
                normalize_record(record)
            )

    return list(index.values())


def read_previous_results():
    """
    读取历史结果。
    每个 URL 只保留最后一条记录作为当前状态。
    """
    latest = {}

    if not OUTPUT_FILE.exists():
        return latest

    with OUTPUT_FILE.open("r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            if not line.strip():
                continue

            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                print(
                    f"警告：结果文件第 {line_number} 行无法解析，已跳过"
                )
                continue

            url = item.get("url")
            if url:
                latest[url] = item

    return latest


def build_headers(auth_config):
    """
    从环境变量读取凭据。
    auth_config.json 只保存环境变量名称，不保存真实 Token。
    """
    auth_type = auth_config.get("type", "none")

    if auth_type == "none":
        return {}

    if auth_type == "bearer_env":
        env_name = auth_config.get("env")

        if not env_name:
            raise ValueError("bearer_env 缺少 env 配置")

        token = os.getenv(env_name)
        if not token:
            raise ValueError(f"环境变量 {env_name} 未设置")

        return {"Authorization": f"Bearer {token}"}

    if auth_type == "header_env":
        header_name = auth_config.get("header")
        env_name = auth_config.get("env")

        if not header_name or not env_name:
            raise ValueError(
                "header_env 必须设置 header 和 env"
            )

        token = os.getenv(env_name)
        if not token:
            raise ValueError(f"环境变量 {env_name} 未设置")

        return {header_name: token}

    if auth_type == "oauth":
        raise NotImplementedError(
            "OAuth 流程尚未实现，需要后续单独授权"
        )

    raise ValueError(f"不支持的认证类型：{auth_type}")


# ==================== 错误分类 ====================

def exception_text(exc):
    parts = [f"{type(exc).__name__}: {exc}"]

    children = getattr(exc, "exceptions", None)
    if children:
        for child in children:
            parts.append(exception_text(child))

    return "\n".join(parts)


def classify_error(message):
    """
    初步错误分类。
    该分类基于异常文本，后续仍需对部分样本人工复核。
    """
    text = message.lower()

    # OAuth 线索优先于一般协议错误
    if (
        "connect with oauth" in text
        or "authorization server" in text
        or "www-authenticate" in text
        or "oauth authorization" in text
    ):
        return "oauth_pending"

    # 优先识别常见认证错误，避免误归为 protocol_error
    auth_terms = [
        "authentication required",
        "unauthorized",
        "missing authentication token",
        "invalid or missing mcp token",
        "invalid token",
        "invalid api key",
        "api key",
        "sign in with",
        "401",
    ]

    if any(term in text for term in auth_terms):
        return "auth_required"

    if (
        "403" in text
        or "forbidden" in text
        or "insufficient_scope" in text
    ):
        return "access_denied"

    if "timeout" in text or "timed out" in text:
        return "timeout"

    if any(term in text for term in [
        "connecterror",
        "connection refused",
        "name or service not known",
        "nodename nor servname",
        "certificate verify failed",
        "ssl",
    ]):
        return "connection_error"

    if any(term in text for term in [
        "mcperror",
        "json-rpc",
        "protocol",
        "invalid request",
        "server returned an error response",
    ]):
        return "protocol_error"

    return "unknown_error"


def is_retryable(status):
    """
    仅对较可能是暂时性的问题进行有限重试。
    认证和权限问题不在当前批次内重复请求。
    """
    return status in {
        "timeout",
        "connection_error",
        "unknown_error",
    }


# ==================== Tool 数据保存 ====================

def serialize_tool(tool):
    """保存 SDK 解析后的 Tool 定义。"""
    if hasattr(tool, "model_dump"):
        data = tool.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=False,
        )
        fields_set = getattr(tool, "model_fields_set", set())

    elif isinstance(tool, dict):
        data = dict(tool)
        fields_set = set(tool.keys())

    else:
        data = {"raw_representation": repr(tool)}
        fields_set = set()

    # 仅作为 SDK 模型层面的信息，不代表原始 JSON 已被核验
    data["_annotations_field_present_in_model"] = (
        "annotations" in fields_set
    )
    data["_annotations_value"] = data.get("annotations")

    return data


# ==================== 单个 URL 探测 ====================

async def probe_once(target, auth_config):
    url = target["url"]

    result = {
        "url": url,
        "server_records": target["server_records"],
        "probed_at": utc_now(),
        "auth_mode": auth_config.get("type", "none"),
        "status": "unknown_error",
        "server_info": None,
        "protocol_version": None,
        "tool_count": None,
        "tools": [],
        "error": None,
    }

    try:
        headers = build_headers(auth_config)

        async def do_probe():
            timeout = httpx2.Timeout(
                30.0,
                read=60.0,
            )

            async with httpx2.AsyncClient(
                headers=headers,
                timeout=timeout,
            ) as http_client:
                async with streamable_http_client(
                    url,
                    http_client=http_client,
                ) as (read_stream, write_stream):

                    async with ClientSession(
                        read_stream,
                        write_stream,
                    ) as session:

                        init_result = await session.initialize()

                        result["server_info"] = {
                            "name": getattr(
                                init_result.server_info,
                                "name",
                                None,
                            ),
                            "version": getattr(
                                init_result.server_info,
                                "version",
                                None,
                            ),
                        }

                        result["protocol_version"] = getattr(
                            init_result,
                            "protocol_version",
                            None,
                        )

                        tools_result = await session.list_tools()

                        result["tools"] = [
                            serialize_tool(tool)
                            for tool in tools_result.tools
                        ]

                        result["tool_count"] = len(result["tools"])
                        result["status"] = "success"

        await asyncio.wait_for(
            do_probe(),
            timeout=TIMEOUT_SECONDS,
        )

    except asyncio.TimeoutError:
        result["status"] = "timeout"
        result["error"] = (
            f"探测超过 {TIMEOUT_SECONDS} 秒"
        )

    except NotImplementedError as exc:
        result["status"] = "oauth_pending"
        result["error"] = str(exc)

    except ValueError as exc:
        result["status"] = "auth_config_error"
        result["error"] = str(exc)

    except Exception as exc:
        message = exception_text(exc)
        result["status"] = classify_error(message)
        result["error"] = message

    return result


# ==================== 断点续采与重试 ====================

async def main():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"找不到输入文件：{INPUT_FILE.resolve()}"
        )

    records = load_json(INPUT_FILE, default=[])
    auth_configs = load_json(AUTH_FILE, default={}) or {}

    if not isinstance(records, list):
        raise ValueError("输入文件顶层应当是 JSON 数组")

    if not isinstance(auth_configs, dict):
        raise ValueError("auth_config.json 顶层应当是 JSON 对象")

    targets = build_url_index(records)
    previous = read_previous_results()

    # 成功结果永远跳过。
    # 没有配置认证的历史认证失败也先跳过，避免无意义重复请求。
    pending = []

    for target in targets:
        url = target["url"]
        old = previous.get(url)
        auth_config = auth_configs.get(url, {"type": "none"})

        if old and old.get("status") == "success":
            continue

        if (
            old
            and old.get("status") in {
                "auth_required",
                "oauth_pending",
                "access_denied",
            }
            and auth_config.get("type", "none") == "none"
        ):
            continue

        pending.append(target)

    print("=" * 60)
    print("MCP 云端全量采集 v3")
    print("=" * 60)
    print(f"Registry 候选记录数：{len(records)}")
    print(f"去重后的唯一 URL 数：{len(targets)}")
    print(f"历史结果 URL 数：{len(previous)}")
    print(
        "历史成功 URL 数："
        f"{sum(x.get('status') == 'success' for x in previous.values())}"
    )
    print(f"本轮待处理 URL 数：{len(pending)}")
    print(f"并发数：{CONCURRENCY}")
    print(f"额外重试次数：{MAX_RETRIES}")
    print(f"输出文件：{OUTPUT_FILE.resolve()}")
    print()

    if not pending:
        print("没有需要处理的 URL。")
        print("如果要重试认证失败项，请先配置对应认证方式。")
        return

    queue = asyncio.Queue()

    for target in pending:
        queue.put_nowait(target)

    write_lock = asyncio.Lock()
    progress_lock = asyncio.Lock()

    counts = Counter()
    completed = 0
    total = len(pending)

    async def save_result(result):
        async with write_lock:
            with OUTPUT_FILE.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(result, ensure_ascii=False) + "\n"
                )

    async def worker():
        nonlocal completed

        while True:
            try:
                target = queue.get_nowait()
            except asyncio.QueueEmpty:
                return

            url = target["url"]
            auth_config = auth_configs.get(
                url,
                {"type": "none"},
            )

            attempts = 0
            retry_history = []
            result = None

            while True:
                attempts += 1

                result = await probe_once(
                    target,
                    auth_config,
                )

                if result["status"] == "success":
                    break

                if (
                    not is_retryable(result["status"])
                    or attempts > MAX_RETRIES
                ):
                    break

                retry_history.append({
                    "attempt": attempts,
                    "status": result["status"],
                    "error": result.get("error"),
                })

                # 简单退避：第一次等待 2 秒，第二次等待 4 秒
                await asyncio.sleep(2 ** attempts)

            result["attempts"] = attempts
            result["retry_history"] = retry_history

            await save_result(result)

            async with progress_lock:
                completed += 1
                counts[result["status"]] += 1

                if result["status"] == "success":
                    print(
                        f"[{completed}/{total}] 成功 "
                        f"{url} | Tools={result['tool_count']}"
                    )
                else:
                    error = (result.get("error") or "").replace(
                        "\n", " "
                    )
                    print(
                        f"[{completed}/{total}] "
                        f"{result['status']} {url} | "
                        f"{error[:180]}"
                    )

                if (
                    completed % PROGRESS_INTERVAL == 0
                    or completed == total
                ):
                    print(
                        f"--- 进度 {completed}/{total}；"
                        f"本轮状态统计：{dict(counts)} ---"
                    )

            queue.task_done()

    workers = [
        asyncio.create_task(worker())
        for _ in range(CONCURRENCY)
    ]

    await asyncio.gather(*workers)

    print("\n本轮处理完成")
    print(f"本轮处理 URL 数：{completed}")
    print(f"本轮状态统计：{dict(counts)}")
    print(f"结果文件：{OUTPUT_FILE.resolve()}")
    print("历史结果和本轮结果均保留在 JSONL 文件中。")


if __name__ == "__main__":
    asyncio.run(main())
