import json, re
from collections import Counter

for cap in ("net_write_method", "child_process", "fs_write"):
    c, n_pk = Counter(), 0
    for line in open("npm_capability_profile_v1.jsonl", encoding="utf-8"):
        p = json.loads(line)
        ev = p["evidence"].get(cap, [])
        if not ev:
            continue
        n_pk += 1
        c.update({re.sub(r"\d+", "N", e.split(": ", 1)[-1]).strip() for e in ev})
    print(f"\n== {cap}：{n_pk} 个包有证据；出现在最多个包里的片段 ==")
    for snip, k in c.most_common(8):
        print(f"{k:>5}  {snip}")
