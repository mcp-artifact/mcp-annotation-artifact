
import json
from collections import defaultdict
from pathlib import Path

try:
    from packaging.version import Version, InvalidVersion
except ImportError:
    raise SystemExit(
        "缺少 packaging 库，请运行：python3 -m pip install packaging"
    )

BASE_DIR = Path(__file__).resolve().parent
INPUT_FILE = BASE_DIR / "registry_classified.json"

ALL_FILE = BASE_DIR / "latest_server_candidates.json"
CLOUD_FILE = BASE_DIR / "latest_cloud_candidates.json"
LOCAL_FILE = BASE_DIR / "latest_local_candidates.json"
UNKNOWN_FILE = BASE_DIR / "latest_unknown_candidates.json"
REVIEW_FILE = BASE_DIR / "latest_version_review.json"


def parse_version(value):
    """解析版本号；无法解析时返回 None。"""
    if not isinstance(value, str) or not value.strip():
        return None

    try:
        return Version(value.strip())
    except InvalidVersion:
        return None


def save_json(path, data):
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def classify_run_mode(record):
    """根据 packages 和 remotes 判断运行方式。"""
    remotes = record.get("remotes") or []
    packages = record.get("packages") or []

    remote_urls = [
        remote.get("url").strip()
        for remote in remotes
        if isinstance(remote, dict)
        and isinstance(remote.get("url"), str)
        and remote.get("url").strip()
        and remote.get("url").strip().lower().startswith(
            ("http://", "https://")
        )
    ]

    if remote_urls and packages:
        mode = "remote_and_package"
    elif remote_urls:
        mode = "remote_candidate"
    elif packages:
        mode = "package_candidate"
    else:
        mode = "unknown"

    return mode, remote_urls


def main():
    with INPUT_FILE.open("r", encoding="utf-8") as f:
        records = json.load(f)

    groups = defaultdict(list)
    for record in records:
        name = record.get("name")
        if name:
            groups[name].append(record)

    selected = []
    review_records = []
    auto_selected_groups = 0
    review_groups = 0

    for name, versions in groups.items():
        parsed = [
            (record, parse_version(record.get("version")))
            for record in versions
        ]

        # 只有同一 Server 的所有版本号都能解析，
        # 才自动选择最高版本。
        if all(version is not None for _, version in parsed):
            newest_record, newest_version = max(
                parsed, key=lambda item: item[1]
            )

            item = dict(newest_record)
            item["version_selection_status"] = "selected_by_version"
            item["version_selection_reason"] = (
                f"最高可解析版本：{newest_version}"
            )
            selected.append(item)
            auto_selected_groups += 1

        else:
            # 版本不确定：整组单独保存，不进入已确定版本数据集
            review_groups += 1

            for record, version in parsed:
                item = dict(record)
                item["version_selection_status"] = "needs_review"

                if version is None:
                    item["version_selection_reason"] = (
                        "version 缺失或无法解析"
                    )
                else:
                    item["version_selection_reason"] = (
                        "同名 Server 存在无法解析的版本，"
                        "暂不自动确定最新版本"
                    )

                review_records.append(item)

    cloud_candidates = []
    local_candidates = []
    unknown_candidates = []

    # 只对已经确定最高版本的记录分类
    for record in selected:
        item = dict(record)
        run_mode, remote_urls = classify_run_mode(item)

        item["run_mode"] = run_mode
        item["remote_urls"] = remote_urls

        if run_mode in ("remote_candidate", "remote_and_package"):
            item["candidate_category"] = "cloud"
            cloud_candidates.append(item)

        elif run_mode == "package_candidate":
            item["candidate_category"] = "local"
            local_candidates.append(item)

        else:
            item["candidate_category"] = "unknown"
            item["run_mode_status"] = "unknown_no_remote_or_package"
            unknown_candidates.append(item)

    # 保存互斥数据集
    save_json(ALL_FILE, selected)
    save_json(CLOUD_FILE, cloud_candidates)
    save_json(LOCAL_FILE, local_candidates)
    save_json(UNKNOWN_FILE, unknown_candidates)
    save_json(REVIEW_FILE, review_records)

    print(f"原始记录数：{len(records)}")
    print(f"不同 Server 名称数：{len(groups)}")
    print(f"自动选出最高版本的 Server 组数：{auto_selected_groups}")
    print(f"待检查版本的 Server 组数：{review_groups}")
    print(f"待检查版本记录数：{len(review_records)}")
    print()
    print(f"已确定版本的候选记录数：{len(selected)}")
    print(f"云端候选记录数：{len(cloud_candidates)}")
    print(f"本地候选记录数：{len(local_candidates)}")
    print(f"运行方式未知记录数：{len(unknown_candidates)}")
    print()
    print("输出文件：")
    print(f"  {ALL_FILE.name}")
    print(f"  {CLOUD_FILE.name}")
    print(f"  {LOCAL_FILE.name}")
    print(f"  {UNKNOWN_FILE.name}")
    print(f"  {REVIEW_FILE.name}")


if __name__ == "__main__":
    main()

