#!/usr/bin/env python3
import argparse, json, random
from pathlib import Path

def load_jsonl(p):
    rows = []
    path = Path(p)
    if not path.exists():
        return rows
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows

def ro(r):
    return (r.get("declared") or {}).get("readOnlyHint")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", action="append", default=[])
    ap.add_argument("--tools", default="expanded_npm_tools_v1.json")
    ap.add_argument("--pilot-fallback", default="pilot_tools_v1.json")
    ap.add_argument("--out", default="excitation_tools_500.json")
    ap.add_argument("--n-true", type=int, default=300)
    ap.add_argument("--n-false", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    random.seed(args.seed)

    paths = args.results or [
        "round2_dynamic_results_v1.jsonl",
        "round3_dynamic_results_v1.jsonl",
        "dynamic_pilot_results_v1.jsonl",
    ]
    rows = []
    for p in paths:
        rows.extend(load_jsonl(p))

    true_err = [r for r in rows if ro(r) is True and r.get("status") == "tool_error"]
    false_err = [r for r in rows if ro(r) is False and r.get("status") == "tool_error"]
    false_any = [r for r in rows if ro(r) is False]
    random.shuffle(true_err)
    random.shuffle(false_err)
    random.shuffle(false_any)

    selected = true_err[: args.n_true]
    selected.extend(false_err[: args.n_false])
    if sum(1 for x in selected if ro(x) is False) < args.n_false:
        have = {(x.get("identifier"), x.get("version"), x.get("tool_name")) for x in selected}
        for r in false_any:
            key = (r.get("identifier"), r.get("version"), r.get("tool_name"))
            if key in have:
                continue
            selected.append(r)
            if sum(1 for x in selected if ro(x) is False) >= args.n_false:
                break

    schema_index = {}
    for cand in [args.tools, args.pilot_fallback]:
        p = Path(cand)
        if not p.exists():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        items = data["items"] if isinstance(data, dict) else data
        for it in items:
            schema_index[(it.get("identifier"), it.get("version") or "", it.get("tool_name"))] = it

    out_items = []
    for r in selected:
        key = (r.get("identifier"), r.get("version") or "", r.get("tool_name"))
        base = dict(schema_index.get(key) or {})
        if not base:
            base = {
                "identifier": r.get("identifier"),
                "version": r.get("version") or "",
                "tool_name": r.get("tool_name"),
                "input_schema": r.get("input_schema") or {},
                "declared": r.get("declared") or {},
                "description": r.get("description") or "",
            }
        base["excitation"] = {
            "enabled": True,
            "prior_status": r.get("status"),
            "prior_dynamic_class": r.get("dynamic_class"),
        }
        out_items.append(base)

    out = {"items": out_items, "stats": {
        "n": len(out_items),
        "true": sum(1 for x in out_items if (x.get("declared") or {}).get("readOnlyHint") is True),
        "false": sum(1 for x in out_items if (x.get("declared") or {}).get("readOnlyHint") is False),
    }}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out["stats"])
    print("wrote", args.out)

if __name__ == "__main__":
    main()
