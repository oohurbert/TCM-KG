#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中医智能查询系统 · 数据管理（P5）
=====================================================================
一条铁律：**data/*.csv 是真源，图库是它算出来的。**
所以增改删一律落在 CSV 上，然后立刻重建图库——
如果直接改图库，下次 import 一跑就被 CSV 覆盖回去了（这是最容易踩的坑）。

- 写前自动备份到 data/.history/，每次改动追加一行 data/.history/changelog.csv
- 保存时校验：主键非空 + 引用列必须指向已存在的节点（不许留悬空外键）
- 删行要"被引用了还删"必须 force=1，删完做整体重建（清空 + 重导）
=====================================================================
"""

import csv
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import tcm

DATA = tcm.ROOT / "data"
HIST = DATA / ".history"

# ---------------------------------------------------------------- 表注册
# kind=node：一行一个节点；kind=edge：一行一条关系
# key：节点表主键列；边表的 key_cols 是"哪几列一起定位这一行"
T = {}


def node(file, title, label, key, prefix="", refs=None, longcols=(), note=""):
    T[file] = dict(file=file, title=title, kind="node", label=label, key=key,
                   prefix=prefix, refs=refs or {}, longcols=list(longcols), note=note)


def edge(file, title, a, b, rel, weight=None, note="", la=None, lb=None):
    T[file] = dict(file=file, title=title, kind="edge", a=a, b=b, rel=rel,
                   weight=weight, note=note, la=la, lb=lb)


# ---- 节点表
node("symptoms.csv", "症状", "Symptom", "symptom_id", "S:", note="症状名用规范名，别名走「别名」表")
node("formulas.csv", "方剂", "Formula", "formula_id", "F:", refs={"book_id": "Book"})
node("herbs.csv", "药物", "Herb", "herb_id", "H:")
node("herbs_tb.csv", "药物（教材新增）", "Herb", "herb_id", "H:",
     note="《方剂学》教材组成中出现、库内原先没有的药；性味归经待补，毒性标待校")
node("syndrome_tb.csv", "证候（教材层）", "Syndrome", "syndrome_id", "SYN:TB:",
     note="教材主治证名独立成层，不占国标代码；病机原子按证名拆分，标待校")
node("syndrome_std.csv", "证候（国家标准）", "Syndrome", "syndrome_id", "SYN:",
     note="GB/T 16751.2-2021 对齐补入，带标准代码与定义原文；system=国家标准")
edge("syndrome_isa.csv", "证→标准证（细化自）", "child_id", "parent_id", "SYN_IS_A",
     note="教材证更具体时挂到标准证下，不合并节点")
node("pathogenesis_tb.csv", "病机原子（教材层）", "Pathogenesis", "pathogenesis_id", "",
     note="教材证名拆分出的病位·病性，供教材证挂靠")
node("formula_tb.csv", "方剂（教材层）", "Formula", "formula_id", "F:",
     longcols=["efficacy", "indication", "usage", "mechanism", "analysis", "features",
               "application", "differentiation", "song", "cases", "quotes", "comp_raw"],
     note="教材 405 方（233 正方 + 172 附方）；归纳性内容标「教材（待校）」，与原文分开显示")
node("herbs_bencao.csv", "本经原文·药", "Herb", "herb_id", "H:",
     longcols=["indication", "bc_text"], note="与 drugs 表同一批节点，补本经字段")
node("clauses.csv", "条文", "Clause", "clause_id", "", refs={"chapter_id_fk": "Chapter"},
     longcols=["text", "text_plain"], note="原文不得改写；赵开美宋本按条号排")
node("chapters.csv", "篇章", "Chapter", "chapter_id", "CHP:", refs={"book_id": "Book"})
node("books.csv", "书目", "Book", "book_id", "")
node("aliases.csv", "别名", "Alias", "alias_id", "A:", refs={"source_clause_id": "Clause"},
     note="target_id 可指 症状/药/方")
node("herb_alias.csv", "药别名", "Alias", "alias_id", "A:", refs={"target_id": "Herb"})
node("pulse.csv", "脉象", "Pulse", "pulse_id", "PU:", longcols=["feature", "indication"])
node("tongue.csv", "舌象", "Tongue", "tongue_id", "T:", longcols=["note"])
node("tongue_area.csv", "舌部位", "TongueArea", "area_id", "TA:")
node("pulse_part.csv", "脉部位", "PulsePart", "part_id", "PP:")
node("decoction.csv", "煎服法", "Decoction", "decoction_id", "DEC:", refs={"formula_id": "Formula"})
node("aftercare.csv", "服后调护", "Aftercare", "aftercare_id", "AFT:", refs={"formula_id": "Formula"})
node("reaction.csv", "药后反应", "Reaction", "reaction_id", "RCT:", refs={"formula_id": "Formula"})
node("contra.csv", "禁忌", "Contraindication", "contra_id", "CTR:", refs={"formula_id": "Formula"})

# ---- 关系表（一行一条边）
edge("formula_herb.csv", "方→组成药", "formula_id", "herb_id", "CONTAINS")
edge("formula_tb_herb.csv", "方→组成药（教材）", "formula_id", "herb_id", "TB_HERB")
edge("formula_syndrome.csv", "方→主治证", "formula_id", "syndrome_id", "TREATS")
edge("formula_symptom.csv", "方→主治症", "formula_id", "symptom_id", "IND_S")
edge("formula_disease.csv", "方→主治病", "formula_id", "disease_id", "IND_D", la="Formula", lb="Disease")
edge("disease_pathogenesis.csv", "病→病机原子", "disease_id", "pathogenesis_id", "D_MANIFESTS",
     "weight", la="Disease", lb="Pathogenesis")
edge("symptom_clause.csv", "症→条文", "symptom_id", "clause_id", "APPEARS_IN")
edge("syndrome_pulse.csv", "证→典型脉", "syndrome_id", "pulse_id", "HAS_PULSE", "weight")
edge("syndrome_tongue.csv", "证→典型舌", "syndrome_id", "tongue_id", "HAS_TONGUE", "weight")
edge("tongue_part.csv", "舌→构成要素", "tongue_id", "part_id", "T_HAS")
edge("pulse_nature.csv", "脉→病性", "pulse_id", "nature", "PU_NAT", "weight")
edge("pulse_loc.csv", "脉→病位", "pulse_id", "location", "PU_LOC", "weight")
edge("tongue_nature.csv", "舌→病性", "tongue_id", "nature", "T_NAT", "weight")
edge("tongue_loc.csv", "舌→病位", "tongue_id", "location", "T_LOC", "weight")
edge("herb_prep.csv", "饮片→基原药（炮制）", "prep_id", "base_id", "PAOZHI",
     la="Herb", lb="Herb", note="一行一个炮制规格：炙甘草/生甘草、炮附子/生附子")
edge("herb_meridian.csv", "药→归经", "herb_id", "meridian", "H_MERIDIAN")
edge("clause_pulse.csv", "条文→脉", "clause_id", "pulse_id", "MENTIONS_PULSE")
edge("clause_tongue.csv", "条文→舌", "clause_id", "tongue_id", "MENTIONS_TONGUE")

# ---- 本体层（P5 由代码搬成 CSV，可增改）
node("location.csv", "病位", "Location", "location_id", "LOC:", note="脏腑/部位/六经/三焦/官窍")
node("nature.csv", "病性", "Nature", "nature_id", "NAT:", note="八纲/六淫/病理产物")
node("syndrome.csv", "证候", "Syndrome", "syndrome_id", "SYN:", refs={"disease_id": "Disease"},
     note="新增即进入辨证候选池")
node("pathogenesis.csv", "病机原子", "Pathogenesis", "pathogenesis_id", "P:",
     refs={"location": "Location", "nature": "Nature"}, note="病位·病性 的组合，证候靠它打分")
node("disease.csv", "病名", "Disease", "disease_id", "DIS:", note="按《中医病证分类与代码》GB/T 15657")
node("qualifier.csv", "症状修饰", "SymptomQualifier", "qualifier_id", "Q:")
edge("location_part_of.csv", "病位→上位病位", "location_id", "parent_id", "PART_OF",
     la="Location", lb="Location")
edge("zangxiang.csv", "病位↔病位(表里/开窍)", "location_id", "target_id", "RELATES_TO",
     la="Location", lb="Location")
edge("q_nature.csv", "修饰→病性", "qualifier_id", "nature", "Q_NAT", "weight",
     la="SymptomQualifier", lb="Nature")
edge("syndrome_pathogenesis.csv", "证候→病机原子", "syndrome_id", "pathogenesis_id", "MANIFESTS",
     "weight", la="Syndrome", lb="Pathogenesis", note="权重就是辨证打分的分子")
edge("symptom_loc.csv", "症→病位", "symptom_id", "location", "S_LOC", la="Symptom", lb="Location")
edge("symptom_nature.csv", "症→病性", "symptom_id", "nature", "S_NAT", "weight",
     la="Symptom", lb="Nature")

# 列 → 引用哪张节点表（复合外键把 ';' 拆开逐个校验）
REF_LABEL = {"Book": "books.csv", "Chapter": "chapters.csv", "Clause": "clauses.csv",
             "Formula": "formulas.csv", "Herb": ("herbs.csv", "herbs_bencao.csv"),
             "Symptom": "symptoms.csv", "Syndrome": None, "Disease": "disease.csv", "Pulse": "pulse.csv",
             "Tongue": "tongue.csv", "TongueArea": "tongue_area.csv",
             "Nature": None, "Location": None}

COL_CN = {
    "symptom_id": "症状ID", "formula_id": "方ID", "herb_id": "药ID", "clause_id": "条文ID",
    "syndrome_id": "证候ID", "pulse_id": "脉ID", "tongue_id": "舌ID", "area_id": "部位ID",
    "part_id": "要素ID", "decoction_id": "煎服法ID", "aftercare_id": "调护ID",
    "reaction_id": "反应ID", "contra_id": "禁忌ID", "alias_id": "别名ID",
    "book_id": "书ID", "chapter_id": "篇ID", "chapter_id_fk": "篇ID",
    "target_id": "目标ID", "source_clause_id": "出处条文", "clause_ids": "条文ID(多)",
    "name": "名称", "text": "原文", "text_plain": "原文(纯)", "note": "备注",
    "seq": "次序", "no": "条序", "chapter_no": "篇号", "book": "底本",
    "dosage_raw": "原文剂量", "dosage_g": "折算克", "dosage_note": "折算说明",
    "prep": "炮制", "special": "特殊煎法", "as_name": "显示名", "weight": "权重",
    "source": "来源", "source_type": "录入依据", "source_text": "出处", "herb_count": "药味数",
    "efficacy": "功用", "indication": "主治", "usage": "用法", "mechanism": "证治机理",
    "analysis": "方解", "features": "配伍特点", "application": "运用", "differentiation": "鉴别",
    "song": "方歌", "cases": "医案举例", "quotes": "方论选录", "comp_raw": "组成原文",
    "tbook": "出处书", "tsec": "章节", "tkind": "类型", "tparent": "所属正方",
    "syndrome_text": "主治证名", "name_raw": "原文药名", "raw_name": "教材原名",
    "parent": "所属正方", "chapter": "章", "section": "节", "syndrome_name": "主治证名(精确)", "dose_raw": "剂量原文", "dose_g": "折算剂量",
    "nature": "病性/药性", "location": "病位", "meridian": "归经", "axis": "观察轴",
    "value": "值", "keys": "检索叫法", "alias": "别名", "position": "脉位", "rate": "至数",
    "force": "脉力", "body": "脉体", "tension": "张力", "fluency": "流利度", "rhythm": "脉律",
    "feature": "体象", "indication": "主治", "grade": "三品", "part": "部", "flavor": "味",
    "latin": "拉丁名", "bcao_grade": "三品", "toxicity": "毒性", "efficacy": "功用/功效",
    "water": "用水", "fire": "火候", "duration": "煎煮时长", "yield": "取汁",
    "strain": "过滤", "dose_each": "每服量", "temp": "服温", "raw": "方后注",
    "action": "动作", "detail": "细则", "standard": "效验", "caution": "注意",
    "kind": "类别", "manifest": "表现", "mechanism": "机理", "handling": "处置",
    "category": "归类", "zang": "候脏腑", "jiao": "三焦", "quote": "原文引", "edition": "版本",
    "provider": "录入来源", "toxicity_note": "毒性说明", "std_code": "标准代码",
    "prep_id": "饮片ID", "base_id": "基原药ID", "method": "炮制方法", "purpose": "炮制目的",
    "system": "轨（脏腑/六经/卫气营血）", "disease_id": "所属病名", "pathogenesis_id": "病机原子",
    "qualifier_id": "修饰ID", "parent_id": "上位病位", "target_id": "目标", "location_id": "病位ID",
}
NUMCOL = {"seq", "no", "dosage_g", "herb_count", "bc_seq", "weight", "chapter_no"}
BOOLCOL = {"strain"}
LONG = {"text", "text_plain", "bc_text", "indication", "feature", "raw", "detail",
        "manifest", "mechanism", "handling", "primary_text", "source_text", "standard"}


def _read(file):
    p = DATA / file
    if not p.exists():
        return [], []
    with open(p, "r", encoding="utf-8-sig", newline="") as f:
        rd = list(csv.reader(f))
    if not rd:
        return [], []
    head, body = rd[0], [r for r in rd[1:] if any(x.strip() for x in r)]
    rows = []
    for r in body:
        r = r + [""] * (len(head) - len(r))
        rows.append(dict(zip(head, r)))
    return head, rows


def _write(file, head, rows):
    HIST.mkdir(exist_ok=True)
    p = DATA / file
    if p.exists():
        shutil.copy2(p, HIST / f"{file}.{datetime.now():%Y%m%d-%H%M%S}.csv")
        olds = sorted(HIST.glob(f"{file}.*.csv"))
        for x in olds[:-50]:
            x.unlink(missing_ok=True)
    tmp = p.with_suffix(".csv.tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=head, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in head})
    tmp.replace(p)


def _log(table, op, key, detail=""):
    HIST.mkdir(exist_ok=True)
    p = HIST / "changelog.csv"
    new = not p.exists()
    with open(p, "a", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["时间", "表", "操作", "主键", "内容"])
        w.writerow([f"{datetime.now():%Y-%m-%d %H:%M:%S}", table, op, key, detail])


def _last_log():
    p = HIST / "changelog.csv"
    if not p.exists():
        return None
    with open(p, "r", encoding="utf-8-sig", newline="") as f:
        rd = list(csv.reader(f))
    if len(rd) < 2:
        return None
    return rd[-1]



def _split_key(m, key):
    if m["kind"] == "node":
        return key
    parts = key.replace("|", " + ").split(" + ")
    return (parts + ["", ""])[:2]


def _keymatch(m, r, key):
    if m["kind"] == "node":
        return r.get(m["key"], "") == key
    a, b = _split_key(m, key)
    return r.get(m["a"], "") == a and r.get(m["b"], "") == b

def undo():
    """撤销上一次写入：读 changelog 最后一行，把它反做掉。"""
    line = _last_log()
    if not line:
        return {"ok": False, "error": "没有可撤销的记录"}
    ts, table, op, key, detail = (line + [""] * 5)[:5]
    try:
        d = json.loads(detail) if detail.strip().startswith("{") else {}
    except Exception:
        d = {}
    m = T.get(table)
    if not m:
        return {"ok": False, "error": f"表 {table} 不在登记里"}
    head, body = _read(table)

    if op == "新增":
        before = d.get("before")
        if before:                      # 其实是"修改"，退回原行
            for i, r in enumerate(body):
                if _keymatch(m, r, key):
                    body[i] = before
                    break
            full = False
        else:                           # 真新增 → 删掉
            body = [r for r in body if not _keymatch(m, r, key)]
            full = m["kind"] == "edge"
    elif op == "修改":
        before = d.get("before") or {}
        for i, r in enumerate(body):
            if _keymatch(m, r, key):
                body[i] = {**r, **before}
                break
        full = False
    elif op == "删除":
        rows = d.get("rows") or []
        body.extend(rows)
        full = True
    else:
        return {"ok": False, "error": f"不认识的记录类型 {op}"}

    _write(table, head, body)
    # 把最后一行标记掉，避免连撤两次撤到同一行
    p = HIST / "changelog.csv"
    with open(p, "r", encoding="utf-8-sig", newline="") as f:
        rd = list(csv.reader(f))
    rd.pop()
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rd)
    return {"ok": True, "undone": f"{table} {op} {key}", "table": table, "full": full}


# ---------------------------------------------------------------- 元信息
def _label_ids():
    """各节点表的 id 集合：用于校验引用是否悬空（读 CSV，不必开库）"""
    out = {}
    for f, m in T.items():
        if m["kind"] != "node":
            continue
        head, rows = _read(f)
        if not head:
            continue
        k = m["key"]
        out.setdefault(m["label"], set()).update(
            str(r.get(k, "")).strip() for r in rows if str(r.get(k, "")).strip())
    return out


def tables():
    out = []
    ids = None
    for f, m in T.items():
        head, rows = _read(f)
        if not head:
            continue
        cols = []
        for c in head:
            ref = m.get("refs", {}).get(c)
            if ref is None and c in ("nature",) and f in ("pulse_nature.csv", "tongue_nature.csv"):
                ref = "Nature"
            if ref is None and c == "location":
                ref = "Location"
            if ref is None and c == "meridian":
                ref = "Location"
            if ref is None and c == "target_id":
                ref = "Herb"
            typ = "text"
            if c in NUMCOL:
                typ = "num"
            elif c in BOOLCOL:
                typ = "bool"
            elif ref:
                typ = "ref"
            cols.append(dict(name=c, cn=COL_CN.get(c, c), type=typ, ref=ref,
                             long=c in LONG, pk=(c == m.get("key")),
                             ab=(c == m.get("a") or c == m.get("b"))))
        out.append(dict(id=f, title=m["title"], kind=m["kind"], label=m.get("label", ""),
                        rel=m.get("rel", ""), key=m.get("key", ""), cols=cols,
                        rows=len(rows), note=m.get("note", ""),
                        a=m.get("a", ""), b=m.get("b", "")))
    return {"tables": out}


def rows(table, q="", limit=80, offset=0):
    m = T.get(table)
    if not m:
        raise ValueError(f"没有这张表：{table}")
    head, body = _read(table)
    if q:
        k = q.strip().lower()
        body = [r for r in body if k in " ".join(str(x) for x in r.values()).lower()]
    return {"id": table, "cols": head, "total": len(body),
            "rows": [dict(r, _i=i) for i, r in enumerate(body[offset:offset + limit])],
            "offset": offset}


def save(table, row):
    m = T.get(table)
    if not m:
        return {"ok": False, "error": f"没有这张表：{table}"}
    head, body = _read(table)
    if not head:
        return {"ok": False, "error": f"{table} 不存在或为空"}

    row = {k: ("" if row.get(k) is None else str(row.get(k)).strip()) for k in head}

    # 主键
    if m["kind"] == "node":
        k = m["key"]
        if not row.get(k):
            nm = row.get("name") or row.get("text") or ""
            if nm and m.get("prefix"):
                row[k] = m["prefix"] + nm
                if any(r.get(k) == row[k] for r in body):
                    return {"ok": False, "error": f"主键 {row[k]} 已存在，换一个名称或手填 ID"}
            else:
                return {"ok": False, "error": f"主键 {k} 不能为空（如写不出 ID，请填 name 由系统拼）"}

    # 数字 / 布尔 / 引用校验
    ids = _label_ids()
    for c in head:
        val = row.get(c, "")
        ref = (m.get("refs") or {}).get(c)
        if ref is None and c == "nature" and table in ("pulse_nature.csv", "tongue_nature.csv"):
            ref = "Nature"
        if ref is None and c in ("location", "meridian"):
            ref = "Location"
        if c in NUMCOL and val not in ("", None):
            try:
                float(val)
            except ValueError:
                return {"ok": False, "error": f"「{COL_CN.get(c, c)}」要填数字，现在是 {val}"}
        if c in BOOLCOL and val not in ("", "true", "false", "True", "False"):
            return {"ok": False, "error": f"「{COL_CN.get(c, c)}」只能填 true/false"}
        if ref and val:
            ok = ids.get(ref) or set()
            bad = [x for x in val.replace("；", ";").split(";") if x.strip() and x.strip() not in ok]
            if bad and ok:
                return {"ok": False, "error": f"「{COL_CN.get(c, c)}」引用了不存在的节点：{', '.join(bad[:4])}"}

    # 定位已有行
    if m["kind"] == "node":
        keyname = row.get(m["key"])
        idx = next((i for i, r in enumerate(body) if r.get(m["key"]) == keyname), None)
    else:
        def sig(r):
            return tuple(r.get(c, "") for c in head if c.endswith("_id") or c in ("nature", "location", "meridian"))
        keyname = " + ".join(x for x in (row.get(m["a"]), row.get(m["b"])) if x)
        idx = next((i for i, r in enumerate(body) if sig(r) == sig(row)), None)

    before = None
    if idx is None:
        body.append(row)
        op = "新增"
    else:
        before = dict(body[idx])
        body[idx] = row
        op = "修改"
    _write(table, head, body)
    _log(table, op, keyname,
         json.dumps({"before": before, "after": row}, ensure_ascii=False))
    # 边表：只改属性（权重/剂量/备注）走单表增量；改了"两端是谁"必须整体重建，
    # 否则旧边会留在库里（这个坑踩过三次）
    full = False
    if m["kind"] == "edge" and op == "修改":
        for c in (m["a"], m["b"]):
            if str((before or {}).get(c, "")) != str(row.get(c, "")):
                full = True
    return {"ok": True, "op": op, "key": keyname, "table": table,
            "label": m.get("label", ""), "full": full}


def delete(table, key, force=0):
    m = T.get(table)
    if not m:
        return {"ok": False, "error": f"没有这张表：{table}"}
    head, body = _read(table)
    hit = [r for r in body if _keymatch(m, r, key)]
    kc = m.get("key", "")
    if not hit:
        return {"ok": False, "error": "没找到这一行"}

    # 被引用检查（删节点前）
    refs = []
    if m["kind"] == "node":
        kc = m["key"]
        for f2, m2 in T.items():
            if m2["kind"] != "node":
                continue
            h2, b2 = _read(f2)
            if f2 == table:        # 自己的主键列不算"被别处引用"
                continue
            for c in h2:
                hitc = sum(1 for r in b2 if key in str(r.get(c, "")).replace("；", ";").split(";"))
                if hitc:
                    refs.append(f"{T[f2]['title']}.{COL_CN.get(c, c)}×{hitc}")
        if refs and not force:
            return {"ok": False, "need_force": True,
                    "error": "还有别处在用这个节点：" + "、".join(refs[:6]) + "（确认要删请再点一次）"}
        body = [r for r in body if r.get(kc) != key]
    else:
        body = [r for r in body if not _keymatch(m, r, key)]
    _write(table, head, body)
    _log(table, "删除", key, json.dumps({"rows": hit, "refs": refs[:6]}, ensure_ascii=False))
    return {"ok": True, "deleted": len(hit), "refs": refs, "table": table,
            "label": m.get("label", "")}


# ---------------------------------------------------------------- 重建
def rebuild(conn, full=False, only=None):
    """CSV 改完就把库重算一遍。
       only=[文件名]：只重跑这一张表（改单个节点/边用，秒级）；
       full=True：清空重建（删行必须用，否则旧边会残留）；不给参数=全量 upsert。"""
    t0 = time.time()
    tcm.migrate(conn)
    if full:
        tcm.reset_graph(conn)
        tcm.migrate(conn)
    cnt = tcm.import_data(conn, DATA, verbose=False, only=None if full else only)
    return {"ok": True, "ms": int((time.time() - t0) * 1000), "full": bool(full),
            "counts": cnt}


# ---------------------------------------------------------------- 图上/抽屉用
COL_LABEL = {
    "formula_id": "Formula", "herb_id": "Herb", "syndrome_id": "Syndrome",
    "symptom_id": "Symptom", "clause_id": "Clause", "pulse_id": "Pulse",
    "tongue_id": "Tongue", "part_id": "TongueArea", "nature": "Nature",
    "location": "Location", "location_id": "Location", "parent_id": "Location",
    "meridian": "Location", "book_id": "Book", "chapter_id": "Chapter",
    "chapter_id_fk": "Chapter", "pathogenesis_id": "Pathogenesis",
    "qualifier_id": "SymptomQualifier", "disease_id": "Disease", "prep_id": "Herb",
    "base_id": "Herb",
}


def _label(uid):
    import api
    for pre, lb in api.PREFIXES:
        if uid.startswith(pre):
            return lb
    return ""


def edge_meta():
    out = []
    for f, m in T.items():
        if m["kind"] != "edge":
            continue
        out.append(dict(file=f, rel=m["rel"], title=m["title"], a=m["a"], b=m["b"],
                        weight=m.get("weight"),
                        la=m.get("la") or COL_LABEL.get(m["a"], ""),
                        lb=m.get("lb") or COL_LABEL.get(m["b"], "")))
    return out


def rels_for(uid):
    """从某个节点出发，能连哪些关系（白名单，前端只显示这些）。"""
    label = _label(uid)
    out = []
    for e in edge_meta():
        if e["la"] == label:
            out.append(dict(table=e["file"], cn=e["title"], rel=e["rel"], dir="out",
                            other=e["lb"], col=e["a"], ocol=e["b"],
                            weight=e.get("weight") or ""))
        if e["lb"] == label:
            out.append(dict(table=e["file"], cn=e["title"], rel=e["rel"], dir="in",
                            other=e["la"], col=e["b"], ocol=e["a"],
                            weight=e.get("weight") or ""))
    # 去重（同一关系可能两张表都有）
    seen, uniq = set(), []
    for x in out:
        k = (x["table"], x["dir"])
        if k not in seen:
            seen.add(k)
            uniq.append(x)
    import api
    for x in uniq:
        x["other_cn"] = api.TYPE_CN.get(x["other"], x["other"])
        x["rel_cn"] = api.REL_CN.get(x["rel"], x["rel"])
    return {"uid": uid, "label": label, "rels": uniq}


def opts(label, q=""):
    """某类节点的候选：给下拉/搜索用（连边时选另一端）。"""
    files = [f for f, m in T.items() if m["kind"] == "node" and m.get("label") == label]
    out, seen = [], set()
    for f in files:
        head, body = _read(f)
        for r in body:
            uid = str(r.get("name" if False else [m["key"] for m in [T[f]]][0], "")).strip()
            if not uid or uid in seen:
                continue
            nm = r.get("name") or r.get("value") or r.get("text") or uid
            if q and q.lower() not in (uid + nm).lower():
                continue
            seen.add(uid)
            out.append(dict(id=uid, name=nm))
    return {"label": label, "items": out[:500]}
