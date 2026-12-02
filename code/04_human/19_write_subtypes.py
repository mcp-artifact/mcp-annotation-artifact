#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
write 子类型标注表：生成与检查。

背景：人工共识里的 write 采用了较宽的口径（含产生外部产物、计费/配额、缓存刷新、
鉴权会话、向第三方传输数据）。为了同时报告“严格口径”和“宽口径”，
对共识为 write 的行再标一个主类型。

子类型（同时符合多个时，选列表里靠前的）：
  data      创建/修改/删除用户或业务数据                    → 严格
  action    触发外部动作（发消息/邮件、下单、部署、执行命令）  → 严格
  artifact  产生外部产物（文件/报告/图片等），不改已有数据     → 仅副作用
  transfer  主要效果是把数据交给第三方处理                    → 仅副作用
  cache     刷新缓存/快照/索引                               → 仅副作用
  auth      建立或刷新鉴权会话、登录、令牌                    → 仅副作用
  billing   主要副作用是消耗计费或配额                        → 仅副作用
  other     以上都不是（在 notes 写原因）                    → 单独报告

用法：
  python3 19_write_subtypes.py --make                          生成 write_subtype_sheet_v1.csv
  python3 19_write_subtypes.py --check write_subtype_sheet_v1.csv   检查填写
  python3 19_write_subtypes.py --list-other write_subtype_sheet_v1.csv   列出所有 other 及其备注

生成的表是盲的：不含分层、不含声明的 hint。
"""
import argparse
import csv
import random
from collections import Counter

CODES = ("data", "action", "artifact", "transfer", "cache", "auth", "billing", "other")
STRICT = {"data", "action"}


def read_csv(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def make(args):
    cons = read_csv(args.consensus)
    lab = {r["sample_id"]: r for r in read_csv(args.labels)}
    rows = [c for c in cons if c.get("how") != "unresolved" and c.get("read_or_write") == "write"]
    random.Random(args.seed).shuffle(rows)
    with open("write_subtype_sheet_v1.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sample_id", "source", "server_id", "tool_name", "description",
                    "parameters", "write_subtype", "notes"])
        for c in rows:
            d = lab.get(c["sample_id"], {})
            w.writerow([c["sample_id"], c["source"], d.get("server_id", ""), d.get("tool_name", ""),
                        d.get("description", ""), d.get("parameters", ""), "", ""])
    print(f"共识为 write 的 {len(rows)} 行 → write_subtype_sheet_v1.csv")
    print("下拉选项（小写英文）：" + ",".join(CODES))


def check(path):
    rows = read_csv(path)
    problems, cnt = [], Counter()
    for r in rows:
        v = (r.get("write_subtype") or "").strip().lower()
        if not v:
            continue
        if v not in CODES:
            problems.append(f"{r['sample_id']}: 取值无效 {v!r}")
        else:
            cnt[v] += 1
            if v == "other" and not (r.get("notes") or "").strip():
                problems.append(f"{r['sample_id']}: 选了 other 但 notes 为空")
    done = sum(cnt.values())
    print(f"总行数 {len(rows)}，已标 {done}，未标 {len(rows) - done}")
    if done:
        print("分布：", dict(cnt.most_common()))
        strict = sum(v for k, v in cnt.items() if k in STRICT)
        print(f"严格口径（data+action）占已标的 {strict / done:.0%}；"
              f"仅副作用 {sum(v for k, v in cnt.items() if k not in STRICT and k != 'other') / done:.0%}；"
              f"other {cnt['other'] / done:.0%}")
    if problems:
        print(f"\n发现 {len(problems)} 个问题：")
        for p in problems[:25]:
            print("  -", p)
        return 1
    print("\n没有发现格式问题。")
    return 0


def list_other(path):
    rows = [r for r in read_csv(path) if (r.get("write_subtype") or "").strip().lower() == "other"]
    print(f"other 共 {len(rows)} 行（云端 {sum(r['source'] == 'cloud' for r in rows)}，"
          f"本地 {sum(r['source'] == 'local' for r in rows)}）\n")
    for r in rows:
        print(f"{r['sample_id']} [{r['source']}] {r['tool_name']} | {(r.get('notes') or '').strip()[:100]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--make", action="store_true")
    ap.add_argument("--check")
    ap.add_argument("--list-other", dest="list_other")
    ap.add_argument("--consensus", default="human_labels_consensus_v1.csv")
    ap.add_argument("--labels", default="static_review_labeling_v1_a.csv")
    ap.add_argument("--seed", type=int, default=20260101)
    args = ap.parse_args()
    if args.make:
        make(args)
        return 0
    if args.check:
        return check(args.check)
    if args.list_other:
        list_other(args.list_other)
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
