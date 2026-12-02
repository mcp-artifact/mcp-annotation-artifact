import traceback
import asyncio
import json
from pathlib import Path

from mcp import ClientSession

# 兼容不同版本的 MCP Python SDK
try:
    from mcp.client.streamable_http import streamable_http_client
except ImportError:
    from mcp.client.streamable_http import streamablehttp_client as streamable_http_client


async def fetch_tool_annotations(server_url: str):
    print(f"正在尝试连接 MCP Server: {server_url}")

    try:
        async with streamable_http_client(server_url) as streams:
            # 新版通常返回两个流，部分旧版返回三个元素
            read_stream, write_stream = streams[0], streams[1]

            print("HTTP 通信管道已建立，正在初始化 MCP 会话...")

            async with ClientSession(read_stream, write_stream) as session:
                init_result = await session.initialize()
                print(f"初始化成功，Server 信息：{init_result.server_info}")
                print("正在请求 tools/list...")
                response = await session.list_tools()

                extracted_tools = []

                for tool in response.tools:
                    # Pydantic 模型转为可 JSON 序列化的数据
                    if hasattr(tool, "model_dump"):
                        raw = tool.model_dump(
                            mode="json",
                            by_alias=True,
                            exclude_none=True,
                        )
                    else:
                        raw = {}

                    tool_data = {
                        "name": raw.get("name", getattr(tool, "name", "")),
                        "description": raw.get(
                            "description",
                            getattr(tool, "description", None),
                        ),
                        "inputSchema": raw.get(
                            "inputSchema",
                            raw.get("input_schema"),
                        ),
                        "annotations": raw.get("annotations") or {},
                    }

                    extracted_tools.append(tool_data)

                return extracted_tools
    except Exception as e:
    	print(f"连接或通信失败：{type(e).__name__}: {e}")
    	traceback.print_exception(e)
    	return None

async def main():
    # target_url = "https://radar.pccswart.co.za/mcp/"
    target_url = "https://developers.openai.com/mcp"

    results = await fetch_tool_annotations(target_url)

    if results is None:
        print("本次未获取到工具列表。")
        return

    print(f"\n成功获取 {len(results)} 个工具的定义！")
    print(json.dumps(results, indent=2, ensure_ascii=False))

    output_file = Path("sample_annotations.json")
    output_file.write_text(
        json.dumps(results, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"\n数据已保存到：{output_file.resolve()}")


if __name__ == "__main__":
    asyncio.run(main())

