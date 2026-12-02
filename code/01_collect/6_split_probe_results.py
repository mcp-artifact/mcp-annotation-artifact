
import json
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

INPUT_FILE = BASE_DIR / "probe_results_v3.jsonl"
SUCCESS_FILE = BASE_DIR / "probe_success_v3.jsonl"
FAILURE_FILE = BASE_DIR / "probe_failure_triage_v3.jsonl"
SUMMARY_FILE = BASE_DIR / "probe_failure_triage_summary_v3.json"


AUTH_TERMS = (
    "missing authorization",
    "authorization required",
    "authorization header",
    "bearer token",
    "missing bearer",
    "missing authentication",
    "authentication required",
    "authentication is required",
    "access token is required",
    "missing access token",
    "missing x-api-key",
    "api key required",
    "not authenticated",
    "unauthorized",
    "invalid token",
    "invalid_token",
    "token not found or expired",
    "oauth",
    "401",
)

RATE_LIMIT_TERMS = (
    "rate limit",
    "too many requests",
    "request limit reached",
    "quota exceeded",
    "500/day for anonymous",
)

VERSION_TERMS = (
    "unsupported protocol version",
    "unsupported protocol",
    "protocol version",
)

CONNECTION_TERMS = (
    "connection error",
    "connection closed",
    "connection refused",
    "remoteprotocolerror",
    "server disconnected",
    "name or service not known",
    "temporary failure in name resolution",
    "tlsv1 alert",
    "ssl alert",
    "certificate is expired",
    "certificate name does not match",
    "certificate is not trusted",
    "certificate is revoked",
    "handshake failure",
)

def classify(record):
    status = str(record.get("status", "")).lower()
    error = str(record.get("error") or "").lower()
    message = f"{status}\n{error}"

    if status == "success":
        return "success"

    # 明确的拒绝访问优先于普通认证缺失
    if status == "access_denied" or "forbidden origin" in message:
        return "access_denied"

    if any(term in message for term in RATE_LIMIT_TERMS):
        return "rate_limited"

    # 原始状态也是证据，不能只依赖错误文本
    if status == "auth_required" or any(
        term in message for term in AUTH_TERMS
    ):
        return "auth_needed"

    if any(term in message for term in VERSION_TERMS):
        return "protocol_version_incompatible"

    if status == "timeout" or "timed out" in message or "timeout" in message:
        return "timeout"

    if status == "connection_error" or any(
        term in message for term in CONNECTION_TERMS
    ):
        return "connection_problem"

    # 不使用宽泛的 "not found" 作为唯一条件，
    # 避免将 "token not found" 误判为端点不存在
    if (
        "server not found or inactive" in message
        or "mcp error: not found" in message
        or "404" in message
        or "endpoint not found" in message
    ):
        return "endpoint_unavailable"

    if "method not found" in message or "redirect to " in message:
        return "endpoint_or_method_mismatch"

    if "session not found" in message or "session expired" in message:
        return "session_error"

    return "other_failure"

def write_jsonl(path, records):
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main():
    if not INPUT_FILE.exists():
        print(f"找不到输入文件：{INPUT_FILE}")
        return

    # 同一个 URL 保留文件中最后出现的记录
    latest = {}

    with INPUT_FILE.open("r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            if not line.strip():
                continue

            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                print(f"警告：第 {line_number} 行 JSON 无效，已跳过")
                continue

            url = record.get("url")
            if url:
                latest[url] = record

    success_records = []
    failure_records = []
    category_counts = Counter()
    status_counts = Counter()

    for record in latest.values():
        category = classify(record)
        status_counts[str(record.get("status", "missing"))] += 1

        if category == "success":
            # 成功数据保留原始记录结构，不添加失败分类字段
            success_records.append(record)
        else:
            item = dict(record)
            item["triage_category"] = category
            failure_records.append(item)
            category_counts[category] += 1

    # 输出成功记录，供脚本 11 使用
    write_jsonl(SUCCESS_FILE, success_records)

    # 输出全部失败记录及其细分类别
    write_jsonl(FAILURE_FILE, failure_records)

    summary = {
        "source_file": INPUT_FILE.name,
        "unique_url_count": len(latest),
        "success_count": len(success_records),
        "failure_count": len(failure_records),
        "failure_categories": dict(sorted(category_counts.items())),
        "original_status_counts": dict(sorted(status_counts.items())),
        "note": (
            "失败类别依据已保存的状态和错误文本进行启发式分类；"
            "分类不代表已确认服务器根本原因。"
        ),
    }

    SUMMARY_FILE.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("=" * 55)
    print("MCP 探测结果统一分类完成")
    print("=" * 55)
    print(f"唯一 URL 总数：{len(latest)}")
    print(f"成功记录数：{len(success_records)}")
    print(f"失败记录数：{len(failure_records)}")

    print("\n失败类别统计：")
    for category, count in sorted(category_counts.items()):
        print(f"{category}: {count}")

    print("\n原始状态统计：")
    for status, count in sorted(status_counts.items()):
        print(f"{status}: {count}")

    print(f"\n成功数据：{SUCCESS_FILE}")
    print(f"失败明细：{FAILURE_FILE}")
    print(f"汇总统计：{SUMMARY_FILE}")


if __name__ == "__main__":
    main()
