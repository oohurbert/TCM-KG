#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中医智能查询系统 · 03 数据校验（进 Neo4j 之前先跑这个）

用法：
    python 03_validate.py                      # 校验当前目录的 csv/
    python 03_validate.py --dir D:\\tcm\\data\\csv
    python 03_validate.py --strict             # 有 WARN 也返回非零

设计原则：纯标准库，不依赖 pandas / neo4j，装了 Python 3.11 就能跑。
         目的不是「尽量通过」，而是「把错数据拦在入库之前」。
"""

import argparse
import csv
import io
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# ---------------------------------------------------------------- 基础设施

ERRORS, WARNS, INFOS = [], [], []
FILE_BOM = {}
FILE_ROWS = {}

FILES = [
    "books.csv", "chapters.csv", "clauses.csv", "formulas.csv", "herbs.csv",
    "formula_herb.csv", "symptoms.csv", "symptom_clause.csv",
    "formula_symptom.csv", "aliases.csv", "herbs_bencao.csv",
    "pulse.csv", "tongue.csv", "tongue_area.csv",
]

REQUIRED = {
    "books.csv":           ["book_id", "name", "edition"],
    "chapters.csv":        ["chapter_id", "book_id", "chapter_no", "name"],
    "clauses.csv":         ["clause_id", "book_id", "chapter_no", "chapter_id_fk", "no", "text"],
    "formulas.csv":        ["formula_id", "name", "clause_ids", "primary_text"],
    "herbs.csv":           ["herb_id", "name"],
    "formula_herb.csv":    ["formula_id", "herb_id", "seq", "dosage_raw"],
    "symptoms.csv":        ["symptom_id", "name"],
    "symptom_clause.csv":  ["symptom_id", "clause_id"],
    "formula_symptom.csv": ["formula_id", "symptom_id"],
    "aliases.csv":         ["alias_id", "target_id", "text"],
    "herbs_bencao.csv":    ["herb_id", "name", "bc_text"],
    "pulse.csv":           ["pulse_id", "name", "feature", "indication"],
    "tongue.csv":          ["tongue_id", "name", "axis", "value", "area"],
    "tongue_area.csv":     ["area_id", "name", "zang"],
}

UID_RX = re.compile(r"^(SHL|JG|BCAO|NJS|LINGSHU|F|H|S|A|CH|BK):[^\s,]+$")


def say(level, code, msg):
    bucket = {"E": ERRORS, "W": WARNS, "I": INFOS}[level]
    bucket.append((code, msg))


def load(base: Path):
    for fn in FILES:
        p = base / fn
        if not p.exists():
            say("E", "E0", f"{fn} 不存在")
            FILE_ROWS[fn] = []
            continue
        raw = p.read_bytes()
        FILE_BOM[fn] = raw.startswith(b"\xef\xbb\xbf")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            say("E", "E1", f"{fn} 不是合法 UTF-8（{e.reason}），先转码再导")
            FILE_ROWS[fn] = []
            continue
        text = text.lstrip("\ufeff")
        rows = list(csv.DictReader(io.StringIO(text)))
        # 列名带 BOM 残留 → 整列读空，这是最隐蔽的坑，单独查
        if rows and any((k or "").startswith("\ufeff") for k in rows[0].keys()):
            say("E", "E1", f"{fn} 列名带 BOM 残留，整列会读成空值")
        FILE_ROWS[fn] = rows


def rows(fn):
    return FILE_ROWS.get(fn, [])


def val(r, k):
    return (r.get(k) or "").strip()


# ---------------------------------------------------------------- 检查项

def check_encoding():
    for fn, has_bom in FILE_BOM.items():
        if has_bom:
            say("W", "W-bom", f"{fn} 带 UTF-8 BOM（Excel 打开不乱码的好处）。"
                              f"本项目 loader 用 utf-8-sig 读，已兼容；若将来换 Neo4j LOAD CSV 必须去 BOM")


def check_columns():
    for fn, need in REQUIRED.items():
        rs = rows(fn)
        if not rs:
            continue
        have = set(rs[0].keys())
        missing = [c for c in need if c not in have]
        if missing:
            say("E", "E2", f"{fn} 缺列：{', '.join(missing)}")


def check_uid_unique():
    """步骤 10 用 MATCH (t) WHERE t.uid=$id 做全局定位，uid 必须跨表唯一。"""
    seen = defaultdict(list)
    id_cols = {
        "books.csv": "book_id", "chapters.csv": "chapter_id", "clauses.csv": "clause_id",
        "formulas.csv": "formula_id", "herbs.csv": "herb_id", "symptoms.csv": "symptom_id",
        "aliases.csv": "alias_id",
    }
    for fn, col in id_cols.items():
        for r in rows(fn):
            uid = val(r, col)
            if not uid:
                say("E", "E3", f"{fn} 有空 {col}")
                continue
            if not UID_RX.match(uid):
                say("W", "W0", f"{fn} 的 id 格式不规范：{uid}（建议 前缀:内容，如 SHL:12 / F:桂枝汤）")
            seen[uid].append(fn)
    dup = {u: f for u, f in seen.items() if len(f) > 1}
    for u, f in list(dup.items())[:10]:
        say("E", "E3", f"uid 冲突：{u} 同时出现在 {', '.join(f)}")


def check_fk():
    cids = {val(r, "clause_id") for r in rows("clauses.csv")}
    fids = {val(r, "formula_id") for r in rows("formulas.csv")}
    hids = {val(r, "herb_id") for r in rows("herbs.csv")}
    # P1.3 起本草层单独一个文件（《神农本草经》条目），一并算作合法药
    hids |= {val(r, "herb_id") for r in rows("herbs_bencao.csv")}
    sids = {val(r, "symptom_id") for r in rows("symptoms.csv")}

    for r in rows("formula_herb.csv"):
        if val(r, "formula_id") not in fids:
            say("E", "E4", f"formula_herb 引用了不存在的方：{val(r,'formula_id')}")
        if val(r, "herb_id") not in hids:
            say("E", "E4", f"formula_herb 引用了不存在的药：{val(r,'herb_id')}")

    for r in rows("symptom_clause.csv"):
        if val(r, "symptom_id") not in sids:
            say("E", "E4", f"symptom_clause 引用了不存在的症状：{val(r,'symptom_id')}")
        if val(r, "clause_id") not in cids:
            say("E", "E4", f"symptom_clause 引用了不存在的条文：{val(r,'clause_id')}")

    for r in rows("formula_symptom.csv"):
        if val(r, "formula_id") not in fids:
            say("E", "E4", f"formula_symptom 引用了不存在的方：{val(r,'formula_id')}")
        if val(r, "symptom_id") not in sids:
            say("E", "E4", f"formula_symptom 引用了不存在的症状：{val(r,'symptom_id')}")

    # formulas.clause_ids 里的每一条
    for r in rows("formulas.csv"):
        for cid in [x.strip() for x in val(r, "clause_ids").split(";") if x.strip()]:
            if cid not in cids:
                say("E", "E4", f"方 {val(r,'formula_id')} 引用了不存在的条文 {cid}")

    # aliases.target_id
    allids = cids | fids | hids | sids
    allids |= {val(r, "term_id") for r in rows("terms.csv")} if rows("terms.csv") else set()
    for r in rows("aliases.csv"):
        if val(r, "target_id") not in allids:
            say("E", "E4", f"aliases 指向不存在实体：{val(r,'target_id')}")
        src = val(r, "source_clause_id")
        if src and src not in cids:
            say("E", "E4", f"aliases 的出处条文不存在：{src}")

    # chapter_id_fk 与外键
    chids = {val(r, "chapter_id") for r in rows("chapters.csv")}
    for r in rows("clauses.csv"):
        if val(r, "chapter_id_fk") and val(r, "chapter_id_fk") not in chids:
            say("E", "E4", f"条文 {val(r,'clause_id')} 的 chapter_id_fk 不存在：{val(r,'chapter_id_fk')}")


def check_clause_numbering():
    """条文号连续性。P0 是切片录入，有缺口是正常的，所以只报 INFO。"""
    groups = defaultdict(list)
    for r in rows("clauses.csv"):
        no = val(r, "no")
        if no.isdigit():
            groups[(val(r, "book_id"), val(r, "chapter_no"))].append(int(no))
    for (bk, ch), nos in groups.items():
        nos = sorted(set(nos))
        if not nos:
            continue
        gaps = [n for n in range(nos[0], nos[-1] + 1) if n not in set(nos)]
        if gaps:
            head = gaps[:8]
            say("I", "I1", f"{bk} 第{ch}篇 条文号缺口 {len(gaps)} 处：{head}"
                          f"（切片录入属正常；若为全量录入则需修）")
        if len(nos) != len({int(val(r,'no')) for r in rows('clauses.csv')
                            if val(r,'book_id') == bk and val(r,'chapter_no') == ch and val(r,'no').isdigit()}):
            say("W", "W1", f"{bk} 第{ch}篇 存在重复条文号")


def check_fk_counts():
    real = Counter(val(r, "formula_id") for r in rows("formula_herb.csv"))
    for r in rows("formulas.csv"):
        fid = val(r, "formula_id")
        claim = val(r, "herb_count")
        if claim.isdigit() and int(claim) != real.get(fid, 0):
            say("W", "W2", f"方 {fid} 的 herb_count={claim}，实际组成 {real.get(fid,0)} 味")
        if real.get(fid, 0) == 0:
            say("E", "E5", f"方 {fid}（{val(r,'name')}）没有任何药物组成")


def check_required_values():
    for r in rows("clauses.csv"):
        if not val(r, "text"):
            say("E", "E6", f"条文 {val(r,'clause_id')} 原文为空")
    for r in rows("formula_herb.csv"):
        if not val(r, "dosage_raw"):
            say("W", "W3", f"{val(r,'formula_id')} 中 {val(r,'herb_id')} 缺原文剂量")
        dg = val(r, "dosage_g")
        if dg:
            try:
                float(dg)
            except ValueError:
                say("E", "E6", f"{val(r,'formula_id')}-{val(r,'herb_id')} 的 dosage_g 不是数字：{dg}")
    for r in rows("aliases.csv"):
        if not val(r, "text"):
            say("E", "E6", f"别名 {val(r,'alias_id')} 文本为空")


def check_formula_name_in_text():
    """方名应能在其条文原文或 primary_text 中找到。找不到多半是录错了方名。"""
    clause_text = {val(r, "clause_id"): val(r, "text") for r in rows("clauses.csv")}
    for r in rows("formulas.csv"):
        name = val(r, "name")
        if not name:
            continue
        pool = val(r, "primary_text")
        for cid in [x.strip() for x in val(r, "clause_ids").split(";") if x.strip()]:
            pool += clause_text.get(cid, "")
        # 古书方名常出现在方后、或条文只写“宜某汤”，故只截前 3 字比对，命中率高且够用
        if not val(r, "clause_ids").strip():
            continue            # 还没录条文的方（教材口径那批）不参与「方名是否在条文里」的检查
        SAME = {"麻杏石甘汤": "麻黄", "理中汤": "理中丸", "金匮肾气丸": "肾气丸"}
        probe = SAME.get(name, name)[:3]
        if probe not in pool:
            say("W", "W4", f"方名「{name}」在其条文中找不到（{val(r,'clause_ids')}），核对是否录错")


def check_alias_conflict():
    by_text = defaultdict(set)
    for r in rows("aliases.csv"):
        by_text[val(r, "text")].add(val(r, "target_id"))
    for text, targets in by_text.items():
        if len(targets) > 1:
            say("W", "W5", f"别名「{text}」同时指向 {len(targets)} 个实体：{sorted(targets)[:4]}"
                           f"（查询时会产生歧义）")


def check_orphan_symptom():
    linked = {val(r, "symptom_id") for r in rows("symptom_clause.csv")}
    for r in rows("symptoms.csv"):
        if val(r, "symptom_id") not in linked:
            say("W", "W6", f"症状「{val(r,'name')}」未关联任何条文（{val(r,'symptom_id')}）")


def check_dup_clause_text():
    seen = defaultdict(list)
    for r in rows("clauses.csv"):
        t = val(r, "text")
        if t:
            seen[t].append(val(r, "clause_id"))
    for t, ids in seen.items():
        if len(ids) > 1:
            say("W", "W7", f"条文原文重复：{ids}（疑似重复录入或错挂号）")


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".", help="CSV 所在目录")
    ap.add_argument("--strict", action="store_true", help="WARN 也视为失败")
    args = ap.parse_args()

    base = Path(args.dir)
    if not base.exists():
        print(f"目录不存在：{base}")
        return 2

    load(base)

    print("=" * 72)
    print(" 中医智能查询系统 · 数据体检报告")
    print(f" 目录：{base.resolve()}")
    print("=" * 72)

    print("\n[ 文件概况 ]")
    for fn in FILES:
        rs = rows(fn)
        bom = "  ← 带 BOM" if FILE_BOM.get(fn) else ""
        print(f"  {fn:<22} {len(rs):>6} 行{bom}")

    for fn in ("check_encoding", "check_columns", "check_uid_unique", "check_fk",
               "check_required_values", "check_fk_counts", "check_formula_name_in_text",
               "check_alias_conflict", "check_orphan_symptom", "check_dup_clause_text",
               "check_clause_numbering"):
        globals()[fn]()

    def dump(title, bucket, mark):
        print(f"\n{title}（{len(bucket)}）")
        if not bucket:
            print("  无")
            return
        for code, msg in bucket[:25]:
            for i, line in enumerate(msg.split("\n")):
                print(f"  {mark} [{code}] {line}" if i == 0 else f"           {line}")
        if len(bucket) > 25:
            print(f"  …… 另有 {len(bucket)-25} 条同类问题")

    dump("阻断项 ERROR（必须修完才能入库）", ERRORS, "✗")
    dump("提醒项 WARN（建议人工核一遍）", WARNS, "!")
    dump("提示项 INFO", INFOS, "·")

    print("\n" + "-" * 72)
    if ERRORS:
        print(f"结论：不通过。{len(ERRORS)} 个阻断项，{len(WARNS)} 个提醒项。")
        return 1
    if WARNS and args.strict:
        print(f"结论：strict 模式不通过。{len(WARNS)} 个提醒项。")
        return 1
    print(f"结论：可入库。{len(WARNS)} 个提醒项建议人工确认。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
