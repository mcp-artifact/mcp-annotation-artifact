#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
两位标注者的一致性分析、仲裁表生成、共识标签合并。

重要：本脚本不读取答案表（static_review_key_v1.csv），仲裁过程保持对分层盲。

步骤 1：算一致性并生成仲裁表
  python3 16_agreement_adjudication.py --a 标注者1.csv --b 标注者2.csv

步骤 2：两人对 adjudication_sheet_v1.csv 里的 final_ 开头的两列达成一致并填写后
  python3 16_agreement_adjudication.py --a 标注者1.csv --b 标注者2.csv \
      --finalize adjudication_sheet_v1.csv

输出：
  agreement_report_v1.json          一致性数字
  adjudication_sheet_v1.csv         需要仲裁的行（read_or_write 不一致，或都标 write 但 deletes 不一致）
  human_labels_consensus_v1.csv     （仅步骤 2）共识标签

reaches_external 不进入仲裁：先看一致性，再决定是否重新定义后重标。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import Counter
from pathlib import Path

RW = ("read", "write", "unclear")
YNU = ("yes", "no", "unclear")
LABEL_COLS = ("read_or_write", "deletes_or_overwrites", "reaches_external")


def load(path: str) -> dict[str, dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        r = dict(r)
        for c in LABEL_COLS:
            r[c] = (r.get(c) or "").strip().lower()
        out[r["sample_id"]] = r
    return out


def kappa(pairs: list[tuple[str, str]], cats) -> float:
    n = len(pairs)
    if n == 0:
        return float("nan")
    po = sum(a == b for a, b in pairs) / n
    ca = Counter(a for a, _ in pairs)
    cb = Counter(b for _, b in pairs)
    pe = sum((ca[c] / n) * (cb[c] / n) for c in cats)
    if pe >= 1:
        return float("nan")
    return (po - pe) / (1 - pe)


def band(k: float) -> str:
    if math.isnan(k):
        return "无法计算"
    if k < 0.2:
        return "很低"
    if k < 0.4:
        return "较低"
    if k < 0.6:
        return "中等"
    if k < 0.8:
        return "较高"
    return "很高"


def matrix(pairs, cats) -> list[list[int]]:
    c = Counter(pairs)
    return [[c[(a, b)] for b in cats] for a in cats]


def print_matrix(m, cats, name_a="标注者A", name_b="标注者B") -> None:
    w = max(len(x) for x in cats) + 2
    print(f"    行={name_a}，列={name_b}")
    print("    " + " " * w + "".join(f"{c:>{w}}" for c in cats))
    for cat, row in zip(cats, m):
        print("    " + f"{cat:<{w}}" + "".join(f"{v:>{w}}" for v in row))


def analyse(a: dict, b: dict, col: str, cats, restrict=None, title: str = "") -> dict:
    ids = [i for i in a if i in b and (restrict is None or restrict(a[i], b[i]))]
    pairs = [(a[i][col], b[i][col]) for i in ids]
    valid = [(x, y) for x, y in pairs if x in cats and y in cats]
    n = len(valid)
    agree = sum(x == y for x, y in valid)
    k = kappa(valid, cats)
    print(f"\n[{title or col}] 参与比较 {n} 行")
    print(f"  逐行一致 {agree}/{n} = {agree / n:.1%}" if n else "  无数据")
    print(f"  Cohen's κ = {k:.3f}（{band(k)}；档位只是常用参考）")
    print_matrix(matrix(valid, cats), cats)
    # 边缘分布能给出一致率上限
    if n:
        ca = Counter(x for x, _ in valid)
        cb = Counter(y for _, y in valid)
        bound = 1 - sum(abs(ca[c] - cb[c]) for c in cats) / (2 * n)
        print(f"  仅由两人各取值占比差异决定的一致率上限：{bound:.1%}")
    by_src = {}
    for src in ("cloud", "local"):
        sub = [(a[i][col], b[i][col]) for i in ids
               if a[i].get("source") == src and a[i][col] in cats and b[i][col] in cats]
        if sub:
            by_src[src] = {"n": len(sub), "agree": round(sum(x == y for x, y in sub) / len(sub), 4),
                           "kappa": round(kappa(sub, cats), 4)}
    if by_src:
        print("  按来源：" + "；".join(
            f"{s} n={v['n']} 一致 {v['agree']:.1%} κ={v['kappa']:.3f}" for s, v in by_src.items()))
    return {"n": n, "agree": round(agree / n, 4) if n else None,
            "kappa": None if math.isnan(k) else round(k, 4),
            "matrix": matrix(valid, cats), "by_source": by_src}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True, help="标注者 1 的 CSV")
    ap.add_argument("--b", required=True, help="标注者 2 的 CSV")
    ap.add_argument("--finalize", help="填好 final_ 两列的仲裁表，用来合并共识标签")
    args = ap.parse_args()

    a, b = load(args.a), load(args.b)
    if set(a) != set(b):
        raise SystemExit(f"两份文件的 sample_id 不一致：仅A有 {len(set(a) - set(b))}，仅B有 {len(set(b) - set(a))}")
    print(f"两份文件共 {len(a)} 行，sample_id 完全对应")

    # ---------------- 一致性
    report = {}
    report["read_or_write_3class"] = analyse(a, b, "read_or_write", RW, title="read_or_write（三类）")

    both_decided = lambda x, y: x["read_or_write"] in ("read", "write") and y["read_or_write"] in ("read", "write")
    report["read_or_write_binary"] = analyse(
        a, b, "read_or_write", ("read", "write"), restrict=both_decided,
        title="read_or_write（只比较两人都判了 read/write 的行）")

    rw_pairs = [(a[i]["read_or_write"], b[i]["read_or_write"]) for i in a]
    direct = sum(1 for x, y in rw_pairs if {x, y} == {"read", "write"})
    one_unclear = sum(1 for x, y in rw_pairs if x != y and "unclear" in (x, y))
    both_unclear = sum(1 for x, y in rw_pairs if x == y == "unclear")
    print(f"\n  分歧类型：直接冲突(read vs write) {direct}；一方 unclear 一方有判断 {one_unclear}；两人都 unclear {both_unclear}")
    report["disagreement_types"] = {"direct_conflict": direct, "one_unclear": one_unclear,
                                    "both_unclear": both_unclear}

    both_write = lambda x, y: x["read_or_write"] == "write" and y["read_or_write"] == "write"
    report["deletes_or_overwrites"] = analyse(
        a, b, "deletes_or_overwrites", YNU, restrict=both_write,
        title="deletes_or_overwrites（只比较两人都标 write 的行）")
    report["reaches_external"] = analyse(a, b, "reaches_external", YNU, title="reaches_external")

    Path("agreement_report_v1.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------- 仲裁表
    def needs(i: str) -> bool:
        x, y = a[i], b[i]
        if x["read_or_write"] != y["read_or_write"]:
            return True
        return (x["read_or_write"] == "write"
                and x["deletes_or_overwrites"] != y["deletes_or_overwrites"])

    if not args.finalize:
        todo = [i for i in a if needs(i)]
        with open("adjudication_sheet_v1.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sample_id", "source", "server_id", "tool_name", "description", "parameters",
                        "a_read_or_write", "b_read_or_write", "a_deletes", "b_deletes",
                        "a_notes", "b_notes",
                        "final_read_or_write", "final_deletes_or_overwrites", "adjudication_note"])
            for i in todo:
                x, y = a[i], b[i]
                w.writerow([i, x.get("source"), x.get("server_id"), x.get("tool_name"),
                            x.get("description"), x.get("parameters"),
                            x["read_or_write"], y["read_or_write"],
                            x["deletes_or_overwrites"], y["deletes_or_overwrites"],
                            x.get("notes", ""), y.get("notes", ""), "", "", ""])
        ext_dis = [i for i in a if a[i]["reaches_external"] != b[i]["reaches_external"]]
        random.Random(20260101).shuffle(ext_dis)
        with open("external_disagreement_sample_v1.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sample_id", "source", "server_id", "tool_name", "description", "parameters",
                        "a_external", "b_external", "discussion_note"])
            for i in ext_dis[:40]:
                x, y = a[i], b[i]
                w.writerow([i, x.get("source"), x.get("server_id"), x.get("tool_name"),
                            x.get("description"), x.get("parameters"),
                            x["reaches_external"], y["reaches_external"], ""])
        print(f"\nreaches_external 分歧 {len(ext_dis)} 行，随机导出 {min(40, len(ext_dis))} 行 → external_disagreement_sample_v1.csv")
        print(f"\n需要仲裁 {len(todo)} 行 → adjudication_sheet_v1.csv")
        print("请两人一起讨论，在 final_read_or_write 和 final_deletes_or_overwrites 两列填写最终结论。")
        print("取值：read/write/unclear 和 yes/no/unclear；最终仍无法判断就填 unclear。")
        print("仲裁完成之前，不要打开答案表。")
        return 0

    # ---------------- 合并共识
    final = {}
    with open(args.finalize, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            final[r["sample_id"]] = {
                "rw": (r.get("final_read_or_write") or "").strip().lower(),
                "del": (r.get("final_deletes_or_overwrites") or "").strip().lower(),
            }
    problems = []
    out_rows = []
    for i in a:
        x, y = a[i], b[i]
        how = "agreed"
        rw, de = x["read_or_write"], x["deletes_or_overwrites"]
        if needs(i):
            fin = final.get(i)
            if fin is None or fin["rw"] not in RW:
                problems.append(f"{i}: 仲裁表缺少有效的 final_read_or_write")
                how, rw, de = "unresolved", "", ""
            else:
                how, rw = "adjudicated", fin["rw"]
                if rw == "write":
                    de = fin["del"] if fin["del"] in YNU else x["deletes_or_overwrites"] if x["deletes_or_overwrites"] == y["deletes_or_overwrites"] else ""
                    if de not in YNU:
                        problems.append(f"{i}: 共识为 write 但 final_deletes_or_overwrites 无效")
                        how = "unresolved"
                else:
                    de = ""
        elif rw != "write":
            de = ""
        ext_agreed = x["reaches_external"] if x["reaches_external"] == y["reaches_external"] else ""
        out_rows.append([i, x.get("source"), rw, de, how,
                         x["reaches_external"], y["reaches_external"], ext_agreed])
    with open("human_labels_consensus_v1.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sample_id", "source", "read_or_write", "deletes_or_overwrites", "how",
                    "external_a", "external_b", "external_agreed"])
        w.writerows(out_rows)
    c = Counter(r[4] for r in out_rows)
    rwc = Counter(r[2] for r in out_rows)
    print(f"\n共识标签：{dict(c)}")
    print(f"共识 read_or_write 分布：{dict(rwc)}")
    if problems:
        print(f"\n发现 {len(problems)} 个问题：")
        for p in problems[:25]:
            print("  -", p)
        return 1
    print("\n已写出 human_labels_consensus_v1.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
