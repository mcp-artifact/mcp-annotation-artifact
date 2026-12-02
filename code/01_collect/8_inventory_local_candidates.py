import json
from collections import Counter
from pathlib import Path

INPUT = Path("latest_local_candidates.json")
QUEUE = Path("local_probe_queue_v1.json")
REPORT = Path("local_probe_inventory_v1.json")


def main():
    records = json.loads(INPUT.read_text(encoding="utf-8"))

    queue = []
    registry_types = Counter()
    transports = Counter()
    runtime_hints = Counter()
    env_requirements = Counter()
    missing_identifiers = 0
    duplicate_keys = Counter()

    for record in records:
        packages = record.get("packages") or []

        # 每个包配置都保留，避免把一个 Server 的不同启动方式丢掉。
        if not packages:
            queue.append({
                "candidate_name": record.get("name"),
                "candidate_version": record.get("version"),
                "registryType": None,
                "identifier": None,
                "packageVersion": None,
                "transport": None,
                "status": "unsupported_pending_adapter",
                "reason": "no_package_configuration",
            })
            continue

        for package in packages:
            if not isinstance(package, dict):
                continue

            registry = package.get("registryType") or "unknown"
            identifier = package.get("identifier")
            version = package.get("version")
            transport = (package.get("transport") or {}).get("type") or "unknown"
            runtime_hint = package.get("runtimeHint")
            env_vars = package.get("environmentVariables") or []

            registry_types[registry] += 1
            transports[transport] += 1
            runtime_hints[str(runtime_hint or "<missing>")] += 1

            required_names = [
                item.get("name", "<unnamed>")
                for item in env_vars
                if isinstance(item, dict) and item.get("isRequired") is True
            ]
            env_requirements["has_required_env" if required_names else "no_required_env"] += 1

            if not identifier:
                missing_identifiers += 1

            key = (record.get("name"), record.get("version"),
                   registry, identifier, version, transport)
            duplicate_keys[key] += 1

            queue.append({
                "candidate_name": record.get("name"),
                "candidate_version": record.get("version"),
                "description": record.get("description"),
                "repository": record.get("repository"),
                "registryType": registry,
                "identifier": identifier,
                "packageVersion": version,
                "registryBaseUrl": package.get("registryBaseUrl"),
                "transport": package.get("transport"),
                "runtimeHint": runtime_hint,
                "packageArguments": package.get("packageArguments"),
                "runtimeArguments": package.get("runtimeArguments"),
                "environmentVariables": env_vars,
                "fileSha256": package.get("fileSha256"),
                "status": "pending",
                "attempts": 0,
            })

    duplicate_count = sum(n - 1 for n in duplicate_keys.values() if n > 1)

    report = {
        "input_file": str(INPUT),
        "registry_candidate_records": len(records),
        "queue_entries": len(queue),
        "package_registry_types": dict(registry_types.most_common()),
        "transport_types": dict(transports.most_common()),
        "runtime_hints": dict(runtime_hints.most_common()),
        "environment_requirements": dict(env_requirements.most_common()),
        "missing_identifiers": missing_identifiers,
        "duplicate_package_configurations": duplicate_count,
        "note": (
            "Inventory only. No packages installed or executed. "
            "Queue entries are package configurations, not guaranteed unique servers."
        ),
    }

    QUEUE.write_text(
        json.dumps(queue, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    REPORT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n完整候选队列：{QUEUE}")
    print(f"清单统计报告：{REPORT}")


if __name__ == "__main__":
    main()
