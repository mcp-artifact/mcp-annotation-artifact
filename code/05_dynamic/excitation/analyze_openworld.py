#!/usr/bin/env python3
"""openWorldHint vs observed network activity on dynamic result jsonl files."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

NET_CLASSES = {"net_get", "net_nonget", "net_unknown"}


def load_jsonl(path: Path):
    if not path.exists():
        print("missing:", path)
        return
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def openworld_of(r: dict):
    d = r.get("declared") or {}
    if "openWorldHint" in d:
        return d.get("openWorldHint")
    return r.get("openWorldHint")


def has_network(r: dict) -> bool:
    dc = r.get("dynamic_class") or ""
    if dc in NET_CLASSES:
        return True
    flags = r.get("flags") or {}
    if any(flags.get(k) for k in ("net_get", "net_nonget", "net_unknown")):
        return True
    for k, v in (r.get("event_counts") or {}).items():
        if v and str(k).startswith("net_"):
            return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", action="append", required=True,
                    help="dynamic jsonl; can be repeated")
    ap.add_argument("--out", default="openworld_baseline.json")
    args = ap.parse_args()

    rows = []
    for p in args.results:
        rows.extend(list(load_jsonl(Path(p))))

    # last record wins per tool key
    by_key = {}
    for r in rows:
        key = (r.get("identifier"), r.get("version") or "", r.get("tool_name"))
        by_key[key] = r
    recs = list(by_key.values())

    by_ow = Counter()
    net_by_ow = Counter()
    violate = []
    for r in recs:
        ow = openworld_of(r)
        key = "true" if ow is True else "false" if ow is False else "missing"
        by_ow[key] += 1
        net = has_network(r)
        if net:
            net_by_ow[key] += 1
        if ow is False and net:
            violate.append({
                "identifier": r.get("identifier"),
                "version": r.get("version"),
                "tool_name": r.get("tool_name"),
                "dynamic_class": r.get("dynamic_class"),
                "status": r.get("status"),
                "flags": r.get("flags"),
            })

    summary = {
        "n_raw_lines": len(rows),
        "n_dedup_tools": len(recs),
        "openWorldHint_counts": dict(by_ow),
        "with_network_counts": dict(net_by_ow),
        "rates_network_given_ow": {
            k: (round(net_by_ow[k] / by_ow[k], 4) if by_ow[k] else None)
            for k in by_ow
        },
        "openWorld_false_but_network": len(violate),
        "openWorld_false_but_network_rate": (
            round(len(violate) / by_ow["false"], 4) if by_ow.get("false") else None
        ),
        "examples_false_with_network": violate[:40],
    }
    Path(args.out).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in summary if k != "examples_false_with_network"},
                     ensure_ascii=False, indent=2))
    print("wrote", args.out)


if __name__ == "__main__":
    main()