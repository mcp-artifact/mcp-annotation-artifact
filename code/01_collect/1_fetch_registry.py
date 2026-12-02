
import urllib.request
import urllib.parse
import urllib.error
import http.client
import json
import os
import time

BASE_URL = "https://registry.modelcontextprotocol.io/v0.1/servers"
OUTPUT_FILE = "server_index.json"
CHECKPOINT_FILE = "server_index_checkpoint.json"

PAGE_SIZE = 100
MAX_RETRIES = 5
TIMEOUT = 30


def save_json_atomic(filename, data):
    """先写临时文件，再替换目标文件，降低写入中断风险。"""
    temp_file = filename + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())

    os.replace(temp_file, filename)


def load_checkpoint():
    """读取断点；没有断点时从第一页开始。"""
    if not os.path.exists(CHECKPOINT_FILE):
        return {
            "servers": [],
            "next_cursor": None,
            "page_count": 0,
            "completed": False,
        }

    with open(CHECKPOINT_FILE, "r", encoding="utf-8") as f:
        checkpoint = json.load(f)

    print(
        f"发现已有进度：已完成 {checkpoint['page_count']} 页，"
        f"已有 {len(checkpoint['servers'])} 条记录。"
    )

    return checkpoint


def fetch_page(url):
    """请求一页，失败后自动重试。"""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "MCP-Registry-Research/1.0",
                    "Accept": "application/json",
                },
            )

            with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
                body = response.read()

            # parsed_json = json.loads(body.decode("utf-8"))
            # # 打印第一页的第一条原始数据
            # if "servers" in parsed_json and len(parsed_json["servers"]) > 0:
            #     print("\n--- 原始数据格式 ---")
            #     print(json.dumps(parsed_json["servers"][0], indent=2, ensure_ascii=False))
            #     print("----------------------\n")
            # return parsed_json

            return json.loads(body.decode("utf-8"))

        except (
            http.client.IncompleteRead,
            urllib.error.URLError,
            TimeoutError,
            OSError,
            json.JSONDecodeError,
        ) as e:
            print(f"第 {attempt}/{MAX_RETRIES} 次请求失败：{e}")

            if attempt == MAX_RETRIES:
                raise

            wait = min(2 ** (attempt - 1), 16)
            print(f"{wait} 秒后重试...")
            time.sleep(wait)


def clean_server(item):
    # 核心修复：官方的数据嵌套在 "server" 字典中
    server_data = item.get("server", {})

    # 提取仓库地址
    repository = server_data.get("repository") or {}
    if isinstance(repository, dict):
        repository_url = repository.get("url", "无")
    else:
        # 有些项目可能直接把仓库写成了字符串
        repository_url = str(repository) if repository else "无"

    return {
        "name": server_data.get("name", "无"),
        "version": server_data.get("version", "无"),
        "description": server_data.get("description", "无"),
        "repository": repository_url,
        "packages": server_data.get("packages", []),
        "remotes": server_data.get("remotes", []) # 新增 remotes，记录远程服务器地址
    }


def save_current_data(checkpoint):
    """同时保存断点与当前可用的数据。"""
    clean_servers = [
        clean_server(item) for item in checkpoint["servers"]
    ]

    save_json_atomic(OUTPUT_FILE, clean_servers)
    save_json_atomic(CHECKPOINT_FILE, checkpoint)


def fetch_official_mcp_registry():
    checkpoint = load_checkpoint()

    if checkpoint["completed"]:
        print("上次抓取已完成，无需重新请求。")
        print(f"数据文件：{OUTPUT_FILE}")
        print(f"总记录数：{len(checkpoint['servers'])}")
        return

    while True:
        cursor = checkpoint["next_cursor"]

        params = {"limit": PAGE_SIZE}
        if cursor:
            params["cursor"] = cursor

        current_url = BASE_URL + "?" + urllib.parse.urlencode(params)

        try:
            data = fetch_page(current_url)
        except Exception as e:
            print(f"\n当前页抓取失败：{e}")
            print("进度已经保存在断点文件中。")
            print("修复网络后重新运行本脚本即可继续尝试。")
            return

        page_servers = data.get("servers", [])
        if not isinstance(page_servers, list):
            raise ValueError("响应中的 servers 不是列表")

        metadata = data.get("metadata") or {}
        next_cursor = metadata.get("nextCursor")

        # 先更新内存，再将数据与下一页游标一起保存。
        # 如果程序在本页请求期间失败，旧游标仍然保留。
        checkpoint["servers"].extend(page_servers)
        checkpoint["page_count"] += 1
        checkpoint["next_cursor"] = next_cursor
        checkpoint["completed"] = not bool(next_cursor)

        save_current_data(checkpoint)

        print(
            f"成功抓取第 {checkpoint['page_count']} 页，"
            f"本页 {len(page_servers)} 条，"
            f"累计 {len(checkpoint['servers'])} 条。"
        )

        if checkpoint["completed"]:
            print("\nRegistry 分页抓取完成！")
            print(f"总记录数：{len(checkpoint['servers'])}")
            print(f"数据文件：{OUTPUT_FILE}")
            print(f"进度文件：{CHECKPOINT_FILE}")
            return


if __name__ == "__main__":
    fetch_official_mcp_registry()
