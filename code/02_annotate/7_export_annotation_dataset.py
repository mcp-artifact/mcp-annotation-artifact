import json
from pathlib import Path

INPUT_FILE = Path("probe_success_v3.jsonl")
OUTPUT_FILE = Path("annotation_dataset_v3.jsonl")

ANNOTATION_FIELDS = [
    # "read_only_hint",
    # "destructive_hint",
    # "idempotent_hint",
    # "open_world_hint",
    "readOnlyHint",
    "destructiveHint",
    "idempotentHint",
    "openWorldHint",
]


def main():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(INPUT_FILE.resolve())

    dataset = []

    with INPUT_FILE.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue

            result = json.loads(line)

            if result.get("status") != "success":
                continue

            for tool in result.get("tools", []):
                annotations = tool.get("_annotations_value")

                if annotations is None:
                    annotations = tool.get("annotations")

                if not isinstance(annotations, dict):
                    annotations = None

                fields = {}

                for field in ANNOTATION_FIELDS:
                    if annotations is None:
                        state = "annotations_unavailable_in_saved_data"
                        value = None
                    elif field not in annotations:
                        state = "key_absent_in_saved_object"
                        value = None
                    elif annotations[field] is None:
                        state = "explicit_null_in_saved_object"
                        value = None
                    elif isinstance(annotations[field], bool):
                        state = "boolean"
                        value = annotations[field]
                    else:
                        state = "unexpected_type"
                        value = annotations[field]

                    fields[field] = {
                        "state": state,
                        "value": value,
                    }

                dataset.append({
                    "server_name": (
                        (result.get("server_info") or {}).get("name")
                        or result.get("server_name")
                    ),
                    "server_version": (
                        (result.get("server_info") or {}).get("version")
                        or result.get("server_version")
                    ),
                    "server_url": result.get("url"),
                    "tool_name": tool.get("name"),
                    "description": tool.get("description"),
                    "input_schema": tool.get(
                        "inputSchema",
                        tool.get("input_schema"),
                    ),
                    "annotations": annotations,
                    "annotation_fields": fields,
                    "sdk_annotations_field_set": tool.get(
                        "_annotations_field_present_in_model"
                    ),
                    "raw_wire_verified": False,
                })

    with OUTPUT_FILE.open("w", encoding="utf-8") as f:
        for row in dataset:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"导出 Tool 数量：{len(dataset)}")
    print(f"输出文件：{OUTPUT_FILE.resolve()}")
    print("注意：当前数据来自 SDK 解析结果，尚未验证原始协议响应。")


if __name__ == "__main__":
    main()
