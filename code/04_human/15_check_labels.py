#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查人工标注表是否填写规范（只读，不会修改你的文件）。

用法：
  python3 15_check_labels.py                       # 默认检查 static_review_labeling_v1.csv
  python3 15_check_labels.py 我的标注文件.csv

检查内容：
  1. 三列的取值必须是规定的小写英文词（拼写错误、多余空格、大小写都会报出来）
  2. read_or_write = read     → deletes_or_overwrites 必须留空
  3. read_or_write = write    → deletes_or_overwrites 必须填写
  4. read_or_write = unclear  → deletes_or_overwrites 建议留空
  5. 只要标了 read_or_write，就必须填 reaches_external
并统计进度和各取值的数量。
"""
import csv
import sys
from collections import Counter
from pathlib import Path

RW = {"read", "write", "unclear"}
YNU = {"yes", "no", "unclear"}


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "static_review_labeling_v1_2.csv")
    if not path.exists():
        raise SystemExit(f"找不到文件：{path}")

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    need = {"sample_id", "read_or_write", "deletes_or_overwrites", "reaches_external"}
    if not rows or not need <= set(rows[0].keys()):
        raise SystemExit("表头不对：请确认没有改动或删除列名，并且保存为 CSV")

    problems: list[str] = []
    rw_count, del_count, ext_count = Counter(), Counter(), Counter()
    done = 0

    for r in rows:
        sid = r["sample_id"]
        rw = (r["read_or_write"] or "")
        de = (r["deletes_or_overwrites"] or "")
        ex = (r["reaches_external"] or "")

        if not rw and not de and not ex:
            continue                                  # 还没标，不算错
        done += 1

        if rw not in RW:
            problems.append(f"{sid}: read_or_write 取值无效 {rw!r}（只能是 read / write / unclear）")
        else:
            rw_count[rw] += 1
        if ex not in YNU:
            problems.append(f"{sid}: reaches_external 取值无效或漏填 {ex!r}（只能是 yes / no / unclear）")
        else:
            ext_count[ex] += 1

        if rw == "read" and de:
            problems.append(f"{sid}: read 的行 deletes_or_overwrites 应留空，现在是 {de!r}")
        if rw == "write" and not de:
            problems.append(f"{sid}: write 的行必须填 deletes_or_overwrites")
        if de:
            if de not in YNU:
                problems.append(f"{sid}: deletes_or_overwrites 取值无效 {de!r}（只能是 yes / no / unclear）")
            else:
                del_count[de] += 1
        if rw == "unclear" and de:
            problems.append(f"{sid}: read_or_write=unclear 时建议把 deletes_or_overwrites 留空（提示）")

    total = len(rows)
    print(f"总行数 {total}，已标 {done}（{done / total:.0%}），未标 {total - done}")
    if done:
        print(f"read_or_write：{dict(rw_count)}")
        print(f"deletes_or_overwrites（只统计填了的）：{dict(del_count)}")
        print(f"reaches_external：{dict(ext_count)}")
        n_rw = sum(rw_count.values())
        if n_rw:
            print(f"unclear 占 read_or_write 的 {rw_count['unclear'] / n_rw:.0%}")
    if problems:
        print(f"\n发现 {len(problems)} 个问题（只显示前 25 个）：")
        for p in problems[:25]:
            print("  -", p)
        return 1
    print("\n没有发现格式问题。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
