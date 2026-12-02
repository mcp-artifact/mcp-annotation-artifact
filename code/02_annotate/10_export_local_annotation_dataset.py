#!/usr/bin/env python3
"""
Export successful local npm/stdio MCP probe results into a Tool-level JSONL dataset.

Input:
  local_npm_probe_results_v1.jsonl
Output:
  local_annotation_dataset_v1.jsonl

One output line per Tool. Does not execute MCP servers or call any business tools.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

DEFAULT_INPUT = "local_npm_probe_results_v1.jsonl"
DEFAULT_OUTPUT = "local_annotation_dataset_v1.jsonl"

HINTS = {
    "read_only_hint": "readOnlyHint",
    "destructive_hint": "destructiveHint",
    "idempotent_hint": "idempotentHint",
    "open_world_hint": "openWorldHint",
}

CORE_FIELDS = [
    "server_name",
    "server_version",
    "server_url",
    "tool_name",
    "description",
    "input_schema",
    "annotations",
    "annotation_fields",
    "sdk_annotations_field_set",
    "raw_wire_verified",
]
PROVENANCE_FIELDS = [
    "server_type",
    "transport_type",
    "package_registry",
    "package_identifier",
]


def read_jsonl(path: Path) -> Iterable[tuple[int, dict[str, Any]]]:
    with path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(item, dict):
                raise ValueError(f"{path}:{line_no}: expected a JSON object")
            yield line_no, item


def make_annotation_fields(annotations: Any) -> dict[str, dict[str, Any]]:
    """Preserve the difference between null, {}, and a non-empty annotations object."""
    result: dict[str, dict[str, Any]] = {}
    if annotations is None:
        for output_key in HINTS:
            result[output_key] = {
                "state": "annotations_unavailable_in_saved_data",
                "value": None,
            }
        return result

    if not isinstance(annotations, dict):
        for output_key in HINTS:
            result[output_key] = {
                "state": "annotations_not_object",
                "value": None,
            }
        return result

    for output_key, wire_key in HINTS.items():
        if wire_key in annotations:
            result[output_key] = {
                "state": "present",
                "value": annotations[wire_key],
            }
        else:
            result[output_key] = {
                "state": "missing_hint",
                "value": None,
            }
    return result


def normalize_record(server: dict[str, Any], tool: dict[str, Any]) -> dict[str, Any]:
    annotations = tool.get("annotations")

    # Registry identifiers are used as provenance, not substituted for a URL.
    registry = server.get("registryType")
    identifier = server.get("identifier")

    record = {
        "server_name": server.get("candidate_name"),
        "server_version": server.get("candidate_version"),
        "server_url": None,  # stdio servers do not have a remote MCP URL
        "tool_name": tool.get("name"),
        "description": tool.get("description"),
        "input_schema": tool.get("inputSchema"),
        "annotations": annotations,
        "annotation_fields": make_annotation_fields(annotations),
        # True means the parsed/saved model has a non-null annotations value.
        # It does NOT prove that the raw protocol response contained the field.
        "sdk_annotations_field_set": annotations is not None,
        "raw_wire_verified": False,
        "server_type": "local",
        "transport_type": server.get("transport") or "stdio",
        "transport_type": (
            server.get("transport", {}).get("type", "stdio")
            if isinstance(server.get("transport"), dict)
            else (server.get("transport") or "stdio")
        ),
        "package_registry": registry,
        "package_identifier": identifier,
    }
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description="Export successful local MCP Tools to JSONL.")
    parser.add_argument("--input", default=DEFAULT_INPUT, help=f"Input JSONL (default: {DEFAULT_INPUT})")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help=f"Output JSONL (default: {DEFAULT_OUTPUT})")
    parser.add_argument(
        "--append",
        action="store_true",
        help="Append to the output instead of replacing it. Use only when intentionally accumulating datasets.",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    if not input_path.exists():
        raise SystemExit(f"Input file not found: {input_path}")

    mode = "a" if args.append else "w"
    servers_seen = 0
    successful_servers = 0
    tools_exported = 0
    tools_with_annotations = 0
    statuses: Counter[str] = Counter()
    errors: list[str] = []
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open(mode, encoding="utf-8") as out:
        for line_no, server in read_jsonl(input_path):
            servers_seen += 1
            status = str(server.get("status", "unknown"))
            statuses[status] += 1

            if status != "success":
                continue

            tools = server.get("tools")
            if not isinstance(tools, list):
                errors.append(f"line {line_no}: status=success but tools is not a list")
                continue

            successful_servers += 1
            for index, tool in enumerate(tools):
                if not isinstance(tool, dict):
                    errors.append(f"line {line_no}, tool #{index}: tool is not an object")
                    continue

                record = normalize_record(server, tool)
                if not record["tool_name"]:
                    errors.append(f"line {line_no}, tool #{index}: missing tool name")
                    continue

                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                tools_exported += 1
                ann = record["annotations"]
                if isinstance(ann, dict) and len(ann) > 0:
                    tools_with_annotations += 1

    print("=" * 60)
    print("Local MCP ToolAnnotations dataset export")
    print("=" * 60)
    print(f"Input file: {input_path}")
    print(f"Output file: {output_path}")
    print(f"Input records read: {servers_seen}")
    print(f"Input status counts: {dict(statuses)}")
    print(f"Successful server records: {successful_servers}")
    print(f"Tools exported: {tools_exported}")
    print(f"Tools with non-empty annotations dict: {tools_with_annotations}")
    if tools_exported:
        print(f"Non-empty annotation coverage: {tools_with_annotations / tools_exported:.2%}")
    print(f"Core schema fields: {len(CORE_FIELDS)}")
    print(f"Additional provenance fields: {len(PROVENANCE_FIELDS)}")
    print(f"Total output fields: {len(CORE_FIELDS) + len(PROVENANCE_FIELDS)}")
    print(f"Raw protocol independently verified: no (raw_wire_verified=false)")
    print(f"Warnings: {len(errors)}")
    for err in errors[:20]:
        print(f"  WARNING: {err}")
    if len(errors) > 20:
        print(f"  ... {len(errors) - 20} more warnings")

    if tools_exported == 0:
        print("WARNING: No Tool records exported. Check the input status values and tools field.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
