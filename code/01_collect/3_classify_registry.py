
import json
from collections import Counter, defaultdict
from pathlib import Path

INPUT_FILE = Path("server_index.json")


def classify_server(item):
    remotes = item.get("remotes") or []
    packages = item.get("packages") or []

    remote_types = sorted({
        r.get("type", "unknown")
        for r in remotes
        if isinstance(r, dict)
    })

    remote_urls = [
        r.get("url")
        for r in remotes
        if isinstance(r, dict)
        and isinstance(r.get("url"), str)
        and r.get("url").startswith(("http://", "https://"))
    ]

    if remote_urls and packages:
        run_mode = "remote_and_package"
    elif remote_urls:
        run_mode = "remote_candidate"
    elif packages:
        run_mode = "package_candidate"
    else:
        run_mode = "unknown"

    result = dict(item)
    result["run_mode"] = run_mode
    result["remote_types"] = remote_types
    result["remote_urls"] = sorted(set(remote_urls))

    # 这是静态分类，不代表远程地址已成功连接
    result["probe_status"] = "not_tested"

    return result


def main():
    if not INPUT_FILE.exists():
        print(f"找不到文件：{INPUT_FILE.resolve()}")
        return

    with INPUT_FILE.open("r", encoding="utf-8") as f:
        records = json.load(f)

    if not isinstance(records, list):
        raise ValueError("输入 JSON 顶层应为列表")

    print(f"原始记录数：{len(records)}")

    # 第一层去重：完全相同的 name + version 只保留一条
    # 不同版本仍然保留，避免丢失历史版本信息
    unique = {}
    duplicate_count = 0

    for item in records:
        if not isinstance(item, dict):
            continue

        name = item.get("name")
        version = item.get("version")

        if not name:
            continue

        key = (name, version or "unknown")

        if key in unique:
            duplicate_count += 1
            continue

        unique[key] = item

    classified = [
        classify_server(item)
        for item in unique.values()
    ]

    # 统计同一个 Server 名称有多少个版本
    versions_by_name = defaultdict(set)

    for item in classified:
        versions_by_name[item["name"]].add(
            item.get("version") or "unknown"
        )

    stats = Counter(item["run_mode"] for item in classified)

    # 所有去重后的记录：保留不同版本
    Path("registry_classified.json").write_text(
        json.dumps(classified, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 候选远程 Server：后续小批量测试
    remote_candidates = [
        item for item in classified
        if item["run_mode"] in (
            "remote_candidate",
            "remote_and_package",
        )
    ]

    Path("remote_candidates.json").write_text(
        json.dumps(remote_candidates, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 需要本地安装/启动的候选项
    package_candidates = [
        item for item in classified
        if item["run_mode"] == "package_candidate"
    ]

    Path("package_candidates.json").write_text(
        json.dumps(package_candidates, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"重复的 name + version 记录数：{duplicate_count}")
    print(f"去重后记录数：{len(classified)}")
    print(f"不同 Server 名称数：{len(versions_by_name)}")
    print(
        "具有多个版本的 Server 数：",
        sum(len(v) > 1 for v in versions_by_name.values()),
    )
    print("\n运行方式初步分类：")

    for mode, count in sorted(stats.items()):
        print(f"  {mode}: {count}")

    print("\n输出文件：")
    print("  registry_classified.json")
    print("  remote_candidates.json")
    print("  package_candidates.json")


if __name__ == "__main__":
    main()

