#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中医智能查询系统 · 前端数据接口层（P1）
=====================================================================
职责：把图库里的东西整理成前端能直接画的结构。
算法（辨证打分）不在这里，统一在 tcm.ask_data —— 改评分只改 tcm.py 一处。
=====================================================================
"""

import threading

import tcm

LOCK = threading.RLock()  # 可重入：seed_graph 会在 ask 的外层锁里再取一次
_CONN = None


def conn():
    global _CONN
    if _CONN is None:
        _CONN = tcm.connect()
    return _CONN


# ---------------------------------------------------------------- 节点类型
PREFIXES = [
    ("PP:", "PulsePart"),
    ("SYN:", "Syndrome"),
    ("LOC:", "Location"),
    ("NAT:", "Nature"),
    ("Q:", "SymptomQualifier"),
    ("S:", "Symptom"),
    ("H:", "Herb"),
    ("F:", "Formula"),
    ("P:", "Pathogenesis"),
    ("A:", "Alias"),
    ("DIS:", "Disease"),
    ("DEC:", "Decoction"),
    ("AFT:", "Aftercare"),
    ("RCT:", "Reaction"),
    ("CTR:", "Contraindication"),
    ("PU:", "Pulse"),
    ("TA:", "TongueArea"),
    ("T:", "Tongue"),
    ("SHL:", "Clause"),
    ("JG:", "Clause"),
    ("BCAO:", "Clause"),
    ("NJS:", "Clause"),
    ("CHP:", "Chapter"),
]

NAME_EXPR = {
    "Symptom": "b.name", "Herb": "b.name", "Formula": "b.name", "Location": "b.name",
    "Nature": "b.name", "Syndrome": "b.name", "Pathogenesis": "b.name", "Disease": "b.name",
    "SymptomQualifier": "b.value", "Alias": "b.text", "Clause": "b.text", "Chapter": "b.name",
    "Decoction": "b.uid", "Aftercare": "b.action", "Reaction": "b.kind", "Contraindication": "b.text",
    "Pulse": "b.name", "Tongue": "b.name", "TongueArea": "b.name",
}

COLS = {
    "Symptom": ["name", "body_part", "aliases"],
    "PulsePart": ["name", "side", "pos", "zang", "note"],
    "Pulse": ["name", "keys", "alias", "position", "rate", "force", "body", "tension", "fluency", "rhythm", "feature", "indication", "source"],
    "Herb": ["name", "latin", "bcao_grade", "toxicity", "flavor", "nature", "meridian", "efficacy",
             "bc_part", "bc_seq", "indication", "bc_text", "bc_source", "source", "aliases", "note"],
    "Formula": ["name", "tkind", "tparent", "efficacy", "indication", "tbook", "tsec", "usage",
                "mechanism", "analysis", "features", "application", "differentiation",
                "song", "cases", "quotes", "comp_raw", "primary_clause_uid", "primary_text",
                "herb_count", "category", "source_text", "source_type", "aliases"],
    "Decoction": ["water", "fire", "yield", "dose_each", "temp"],
    "Aftercare": ["action", "detail", "standard", "caution"],
    "Reaction": ["kind", "manifest", "mechanism", "handling"],
    "Contraindication": ["category", "text"],
    "Clause": ["book", "chapter_no", "no", "text", "note"],
    "Syndrome": ["name", "system", "source", "std_code", "note", "def", "aliases",
                  "grp", "manifestations", "mechanism_text", "treatment"],
    "Pathogenesis": ["name"],
    "Location": ["name", "category"],
    "Nature": ["name", "grp"],
    "SymptomQualifier": ["dimension", "value"],
    "Alias": ["text", "note"],
    "Disease": ["name", "category", "std_code", "overview", "cause", "pathogenesis",
                "location_text", "path_factor", "principle", "source"],
    "Chapter": ["book_id", "no", "name"],
    "Book": ["name", "edition", "provider"],
    "Decoction": ["water", "fire", "duration", "yield", "dose_each", "temp"],
    "Aftercare": ["seq", "action", "detail", "standard", "caution"],
    "Reaction": ["kind", "manifest", "mechanism", "handling"],
    "Contraindication": ["category", "text"],
    "TreatmentMethod": ["name", "level"],
    "Pulse": ["name", "alias", "position", "rate", "force", "body", "tension", "fluency",
              "rhythm", "feature", "indication", "source"],
    "Tongue": ["name", "axis", "value", "area", "note", "source"],
    "TongueArea": ["name", "zang", "jiao", "note"],
}

# 每种节点的"可展开方向"。out = 出边，in = 入边（入边时邻居是起点）
SPEC = {
    "Symptom": {
        "out": [("S_LOC", "Location"), ("S_NAT", "Nature"), ("HAS_Q", "SymptomQualifier"),
                ("S_ALIAS", "Alias"), ("APPEARS_IN", "Clause"), ("EVIDENCE", "Syndrome")],
        "in": [("IND_S", "Formula")],
    },
    "SymptomQualifier": {"out": [("Q_NAT", "Nature")], "in": [("HAS_Q", "Symptom")]},
    "Location": {"out": [("PART_OF", "Location"), ("RELATES_TO", "Location")],
                 "in": [("S_LOC", "Symptom"), ("P_LOC", "Pathogenesis"), ("H_MERIDIAN", "Herb")]},
    "Nature": {"out": [], "in": [("S_NAT", "Symptom"), ("Q_NAT", "SymptomQualifier"), ("P_NAT", "Pathogenesis")]},
    "Syndrome": {"out": [("MANIFESTS", "Pathogenesis"), ("IN_DISEASE", "Disease"),
                         ("HAS_PULSE", "Pulse"), ("HAS_TONGUE", "Tongue"),
                         ("SYN_IS_A", "Syndrome"), ("SYN_ALIAS", "Alias")],
                 "in": [("TREATS", "Formula"), ("EVIDENCE", "Symptom"), ("SYN_IS_A", "Syndrome")]},
    "Pulse": {"out": [("PU_NAT", "Nature"), ("PU_LOC", "Location"), ("MENTIONS_PULSE", "Clause")],
              "in": [("HAS_PULSE", "Syndrome")]},
    "Tongue": {"out": [("T_AREA", "TongueArea"), ("T_HAS", "Tongue"), ("T_NAT", "Nature"),
                       ("T_LOC", "Location"), ("MENTIONS_TONGUE", "Clause")],
               "in": [("HAS_TONGUE", "Syndrome")]},
    "TongueArea": {"out": [("TA_LOC", "Location")], "in": [("T_AREA", "Tongue")]},
    "PulsePart": {"out": [("PART_LOC", "Location")], "in": []},
    "Pathogenesis": {"out": [("P_LOC", "Location"), ("P_NAT", "Nature")], "in": [("MANIFESTS", "Syndrome")]},
    "Formula": {"out": [("CONTAINS", "Herb"), ("TB_HERB", "Herb"), ("F_PREP", "Herb"), ("IND_S", "Symptom"), ("TREATS", "Syndrome"),
                        ("IND_D", "Disease"), ("HAS_DECOCTION", "Decoction"),
                        ("F_AFTERCARE", "Aftercare"), ("F_REACTION", "Reaction"),
                        ("CONTRA", "Contraindication"), ("F_ALIAS", "Alias")],
                # 注：AFTERCARE / REACTION 两张关系表名与节点表 Aftercare / Reaction 大小写撞名，
                # Kuzu 名字不区分大小写，引用时会当成节点表而报错。等"煎服法/药后反应"那批数据
                # 入库前，把 DDL 里这两张关系表改名为 F_AFTERCARE / F_REACTION 再加进来。
                "in": [("PRESCRIBES", "Clause"), ("DERIVED_FROM", "Formula"), ("MODIFIED_TO", "Formula")]},
    "Herb": {"out": [("H_ALIAS", "Alias"), ("H_MERIDIAN", "Location"), ("PAOZHI", "Herb"),
                     ("HERB_SAME_AS", "Herb"), ("SUBSTITUTE", "Herb")],
             "in": [("CONTAINS", "Formula"), ("F_PREP", "Formula"), ("TB_HERB", "Formula"), ("PAOZHI", "Herb"),
                    ("HERB_SAME_AS", "Herb"), ("SUBSTITUTE", "Herb")]},
    "Clause": {"out": [("PRESCRIBES", "Formula"), ("MENTIONS_PULSE", "Pulse"), ("MENTIONS_TONGUE", "Tongue")],
               "in": [("APPEARS_IN", "Symptom"), ("ATTESTED_IN", "Alias")]},
    "Alias": {"out": [("ATTESTED_IN", "Clause")], "in": [("S_ALIAS", "Symptom"), ("H_ALIAS", "Herb"), ("F_ALIAS", "Formula")]},
    "Disease": {"out": [("D_MANIFESTS", "Pathogenesis")], "in": [("IN_DISEASE", "Syndrome"), ("IND_D", "Formula")]},
    "Decoction": {"out": [], "in": [("HAS_DECOCTION", "Formula")]},
    "Aftercare": {"out": [], "in": [("F_AFTERCARE", "Formula")]},
    "Reaction": {"out": [], "in": [("F_REACTION", "Formula")]},
    "Contraindication": {"out": [], "in": [("CONTRA", "Formula")]},
    "Chapter": {"out": [], "in": []},
}

PROPS = {"PulsePart": ["side", "pos", "zang", "note"], "PAOZHI": ["method", "purpose", "source"],
        "TB_HERB": ["seq", "name_raw", "prep", "dose_raw", "dose_g"],
    "CONTAINS": ["seq", "dosage_raw", "dosage_g", "prep", "special", "as_name", "prep_id", "modern_prep_id", "modern_note"],
        "F_PREP": ["seq", "prep", "dosage_raw", "dosage_g"],
         "IND_S": ["source_type"], "TREATS": ["source_type"], "IND_D": ["source_type"],
         "S_NAT": ["weight"], "Q_NAT": ["weight"], "MANIFESTS": ["weight"],
         "EVIDENCE": ["source_type", "weight"], "MODIFIED_TO": ["change"],
         "HAS_DECOCTION": ["water", "fire", "yield", "dose_each", "temp", "raw"],
         "F_AFTERCARE": ["seq", "action", "detail", "standard", "caution"],
         "F_REACTION": ["kind"],
         "CONTRA": ["category", "text"],
         "HAS_PULSE": ["weight", "source"], "HAS_TONGUE": ["weight", "source"],
         "SYN_IS_A": ["level", "basis"], "HERB_SAME_AS": ["level", "basis"],
         "SUBSTITUTE": ["kind", "scope", "limit_text", "basis"],
         "MENTIONS_PULSE": ["quote"], "MENTIONS_TONGUE": ["quote"], "TA_LOC": ["kind"],
         "T_HAS": ["seq"], "T_NAT": ["weight"], "T_LOC": ["weight"],
         "PU_NAT": ["weight"], "PU_LOC": ["weight"]}

REL_CN = {
    "PAOZHI": "炮制", "F_PREP": "所用饮片", "TB_HERB": "组成·教材", "CONTAINS": "组成", "IND_S": "主治症状", "TREATS": "所治证候", "MANIFESTS": "病机原子",
    "P_LOC": "病位", "P_NAT": "病性", "S_LOC": "病位", "S_NAT": "提示病性",
    "Q_NAT": "修饰提示病性", "HAS_Q": "可用的修饰", "S_ALIAS": "别名", "H_ALIAS": "别名",
    "F_ALIAS": "别名", "APPEARS_IN": "出现条文", "PRESCRIBES": "原方条文",
    "ATTESTED_IN": "别名出处", "IN_DISEASE": "常见证型", "H_MERIDIAN": "归经",
    "PART_OF": "上级部位", "RELATES_TO": "藏象关系", "EVIDENCE": "证候证据",
    "IN_CHAPTER": "所属篇", "HAS_DECOCTION": "煎服法", "F_AFTERCARE": "服后调护",
    "F_REACTION": "药后反应", "D_MANIFESTS": "病机", "CONTRA": "禁忌", "DERIVED_FROM": "衍化自",
    "MODIFIED_TO": "加减方", "REALIZES": "治法", "IND_D": "主治病",
    "HAS_PULSE": "舌脉·脉", "HAS_TONGUE": "舌脉·舌", "MENTIONS_PULSE": "原文脉象",
    "SYN_IS_A": "细化自", "SYN_ALIAS": "教材/别名", "HERB_SAME_AS": "同物异名",
    "SUBSTITUTE": "今用代用",
    "MENTIONS_TONGUE": "原文舌象", "T_AREA": "舌部位", "TA_LOC": "候脏腑", "T_HAS": "构成要素",
    "T_NAT": "舌主病性", "T_LOC": "舌候病位", "PU_NAT": "脉主病性", "PU_LOC": "脉候病位",
}

TYPE_CN = {
    "Symptom": "症状", "Herb": "药", "Formula": "方", "Location": "病位", "Nature": "病性",
    "Syndrome": "证候", "Pathogenesis": "病机原子", "Disease": "病", "SymptomQualifier": "修饰",
    "Alias": "别名", "Clause": "条文", "Chapter": "篇", "Decoction": "煎法",
    "Aftercare": "将息法", "Reaction": "药后反应", "Contraindication": "禁忌",
    "TreatmentMethod": "治法", "Book": "底本",
    "Pulse": "脉象", "Tongue": "舌象", "TongueArea": "舌部位", "PulsePart": "脉部位",
}

# 同一条关系，从两端看说法不同（"方→证"是所治证候，"证→方"是治此证的方）
CAPTION = {
    ("TREATS", "out"): "所治证候", ("TREATS", "in"): "治此证的方",
    ("IND_S", "out"): "主治症状", ("IND_S", "in"): "主治此症的方",
    ("PRESCRIBES", "out"): "出处条文", ("PRESCRIBES", "in"): "出自此条的方",
    ("HAS_DECOCTION", "out"): "煎服法", ("HAS_DECOCTION", "in"): "所属方",
    ("F_AFTERCARE", "out"): "服后调护", ("F_AFTERCARE", "in"): "所属方",
    ("F_REACTION", "out"): "药后反应", ("F_REACTION", "in"): "所属方",
    ("CONTRA", "out"): "禁忌", ("CONTRA", "in"): "所属方",
    ("APPEARS_IN", "out"): "出现条文", ("APPEARS_IN", "in"): "出现此条文的症状",
    ("TB_HERB", "out"): "组成·教材", ("CONTAINS", "out"): "组成", ("CONTAINS", "in"): "含此药的方",
    ("F_PREP", "out"): "所用饮片（炮制规格）", ("F_PREP", "in"): "哪些方用这个炮制品",
    ("MANIFESTS", "out"): "病机原子", ("MANIFESTS", "in"): "体现此病机的证",
    ("S_LOC", "out"): "病位", ("S_LOC", "in"): "此部位的症",
    ("P_LOC", "out"): "病位", ("P_LOC", "in"): "此部位的病机",
    ("S_NAT", "out"): "提示病性", ("S_NAT", "in"): "提示此病性的症状",
    ("P_NAT", "out"): "病性", ("P_NAT", "in"): "含此病性的病机",
    ("Q_NAT", "out"): "提示病性", ("Q_NAT", "in"): "此病性下的修饰",
    ("HAS_Q", "out"): "可用的修饰", ("HAS_Q", "in"): "可用于",
    ("S_ALIAS", "in"): "别名属于", ("H_ALIAS", "in"): "别名属于", ("F_ALIAS", "in"): "别名属于",
    ("ATTESTED_IN", "out"): "别名出处",
    ("IN_DISEASE", "out"): "所属病", ("IN_DISEASE", "in"): "常见证型",
    ("IND_D", "in"): "主治此病的方",
    ("H_MERIDIAN", "out"): "归经", ("H_MERIDIAN", "in"): "归此经的药",
    ("PART_OF", "out"): "上级部位", ("PART_OF", "in"): "下级部位",
    ("RELATES_TO", "out"): "藏象关系", ("EVIDENCE", "in"): "证候证据（标准定义点名）",
    ("HAS_DECOCTION", "in"): "此煎法的方", ("CONTRA", "in"): "此禁忌的方",
    ("DERIVED_FROM", "out"): "衍化自", ("DERIVED_FROM", "in"): "衍化出",
    ("MODIFIED_TO", "out"): "加减方", ("MODIFIED_TO", "in"): "从何加减",
    ("HAS_PULSE", "out"): "典型脉象", ("HAS_PULSE", "in"): "见此脉的证",
    ("SYN_IS_A", "out"): "细化自（标准证）", ("SYN_IS_A", "in"): "下含教材证",
    ("SYN_ALIAS", "out"): "教材/别名",
    ("HERB_SAME_AS", "out"): "同物异名（古名）", ("HERB_SAME_AS", "in"): "同物异名（今分规格）",
    ("SUBSTITUTE", "out"): "今用代用（非等同）", ("SUBSTITUTE", "in"): "此药的古方原用药",
    ("HAS_TONGUE", "out"): "典型舌象", ("HAS_TONGUE", "in"): "见此舌的证",
    ("MENTIONS_PULSE", "out"): "原文脉象", ("MENTIONS_PULSE", "in"): "原条出处",
    ("MENTIONS_TONGUE", "out"): "原文舌象", ("MENTIONS_TONGUE", "in"): "原条出处",
    ("T_AREA", "out"): "所属部位", ("T_AREA", "in"): "该部位的舌象",
    ("TA_LOC", "out"): "候脏腑", ("TA_LOC", "in"): "候此脏的舌部位",
    ("T_HAS", "out"): "构成要素", ("T_HAS", "in"): "组成的复合舌象",
    ("T_NAT", "out"): "舌主病性", ("T_NAT", "in"): "见此种舌的证",
    ("T_LOC", "out"): "舌候病位", ("T_LOC", "in"): "病位见此舌",
    ("PU_NAT", "out"): "脉主病性", ("PU_NAT", "in"): "见此种脉的证",
    ("PU_LOC", "out"): "脉候病位", ("PU_LOC", "in"): "病位见此脉",
    ("PART_LOC", "out"): "分部所候", ("PART_LOC", "in"): "候此脏的脉位",
}


def label_of(uid):
    for p, lb in PREFIXES:
        if uid.startswith(p):
            return lb
    return "Unknown"


def short(text, n=28):
    if text is None:
        return ""
    t = str(text).replace("\n", " ")
    return t if len(t) <= n else t[:n] + "…"


def _node(uid, label, name, text=None):
    if label == "Decoction" and name:
        name = str(name).replace("DEC:", "")            # DEC:桂枝汤 → 桂枝汤·煎服法
        name = name + "·煎服法"
    if label == "Pathogenesis" and name:
        name = str(name).replace("+·", "·")  # 兼容旧库里 "肺+·热" 这种历史命名
    return {"id": uid, "type": label, "cn": TYPE_CN.get(label, label),
            "name": short(name, 22) or uid, "text": text}


# ---------------------------------------------------------------- 词典
def dict_data():
    c = conn()
    syms = [{"uid": u, "name": n, "loci": [], "aliases": [], "natures": []}
            for u, n in tcm.q(c, "MATCH (s:Symptom) RETURN s.uid, s.name ORDER BY s.name")]
    idx = {s["uid"]: s for s in syms}
    for su, lu, ln in tcm.q(c, "MATCH (s:Symptom)-[:S_LOC]->(l:Location) RETURN s.uid, l.uid, l.name"):
        if su in idx:
            idx[su]["loci"].append(ln)
    for su, al in tcm.q(c, "MATCH (s:Symptom) RETURN s.uid, s.aliases"):
        if su in idx:
            idx[su]["aliases"] += [x for x in (al or "").split("|") if x]
    for su, nn, w in tcm.q(c, "MATCH (s:Symptom)-[r:S_NAT]->(n:Nature) RETURN s.uid, n.name, r.weight"):
        if su in idx:
            idx[su]["natures"].append(nn)

    quals = [{"uid": u, "dimension": d, "value": v}
             for u, d, v in tcm.q(c, "MATCH (q:SymptomQualifier) RETURN q.uid, q.dimension, q.value ORDER BY q.dimension")]
    locs = [{"uid": u, "name": n, "category": cat}
            for u, n, cat in tcm.q(c, "MATCH (l:Location) RETURN l.uid, l.name, l.category ORDER BY l.category")]
    pulses = [{"uid": u, "name": n, "feature": ft}
              for u, n, ft in tcm.q(c, "MATCH (p:Pulse) RETURN p.uid, p.name, p.feature")]
    tongues = [{"uid": u, "name": n, "axis": ax}
               for u, n, ax in tcm.q(c, "MATCH (t:Tongue) RETURN t.uid, t.name, t.axis")]
    return {"symptoms": syms, "qualifiers": quals, "locations": locs,
            "pulses": pulses, "tongues": tongues, "stats": stats_data(c)}


def aliases_data():
    """别名总表：不再有 Alias 节点，直接从各节点的 aliases 属性汇总出来。"""
    c = conn()
    out = []
    for label, cn in (("Symptom", "症状"), ("Herb", "药"), ("Formula", "方"), ("Syndrome", "证候")):
        try:
            rows = tcm.q(c, f"MATCH (x:{label}) WHERE x.aliases <> '' RETURN x.uid, x.name, x.aliases")
        except Exception:
            rows = []
        for uid, name, al in rows:
            for t in (al or "").split("|"):
                if t.strip():
                    out.append({"uid": uid, "text": t.strip(), "note": f"{cn}·{name} 的别名"})
    return out


# ---------------------------------------------------------------- 展开
def _hop(c, uid, label, limit=60):
    nodes, edges, seen = [], [], set()
    spec = SPEC.get(label)
    if not spec:
        return nodes, edges
    for direction in ("out", "in"):
        for rel, tgt in spec.get(direction, []):
            nsel = NAME_EXPR.get(tgt, "b.name")
            props = PROPS.get(rel, [])
            # 一律加别名，避免 Decoction 这类"名字就是 uid"的目标与 b.uid 撞列名
            psel = "".join(f", r.{p} AS {p}" for p in props)
            if direction == "out":
                cy = (f"MATCH (a:{label} {{uid:$u}})-[r:{rel}]->(b:{tgt}) "
                      f"RETURN b.uid AS nid, {nsel} AS nname{psel} LIMIT $lim")
            else:
                cy = (f"MATCH (a:{label} {{uid:$u}})<-[r:{rel}]-(b:{tgt}) "
                      f"RETURN b.uid AS nid, {nsel} AS nname{psel} LIMIT $lim")
            try:
                rows = tcm.q(c, cy, {"u": uid, "lim": limit})
            except Exception:
                rows = []  # 某条关系表缺失/改名时跳过，不拖垮整个展开
            for row in rows:
                bid, bname = row[0], row[1]
                if bid not in seen:
                    seen.add(bid)
                    nodes.append(_node(bid, tgt, bname))
                e = {"source": uid if direction == "out" else bid,
                     "target": bid if direction == "out" else uid,
                     "rel": rel}
                for i, p in enumerate(props):
                    # source/target/rel 是边的固定字段，关系上同名属性加前缀，别把边指回去
                    e[("r_" + p) if p in ("source", "target", "rel") else p] = row[2 + i]
                edges.append(e)
    return nodes, edges



def find(q, limit=6):
    """按名字直查：方名 / 药名 / 条文关键字。用户输入「桂枝汤」这类词时用它兜底。"""
    q = (q or "").strip()
    if not q:
        return {"q": q, "formulas": [], "herbs": [], "clauses": []}
    c = conn()
    out = {"q": q, "formulas": [], "herbs": [], "clauses": [], "syndromes": [], "diseases": []}
    with LOCK:
        try:
            rows = tcm.q(c, "MATCH (f:Formula) WHERE f.name CONTAINS $q OR f.aliases CONTAINS $p "
                            "RETURN f.uid, f.name, f.category LIMIT $l",
                         {"q": q, "p": "|" + q + "|", "l": limit})
            out["formulas"] = [{"id": r[0], "name": r[1], "sub": r[2] or ""} for r in rows]
        except Exception:
            pass
        try:
            rows = tcm.q(c, "MATCH (h:Herb) WHERE h.name CONTAINS $q OR h.aliases CONTAINS $p "
                            "RETURN h.uid, h.name, h.nature LIMIT $l",
                         {"q": q, "p": "|" + q + "|", "l": limit})
            out["herbs"] = [{"id": r[0], "name": r[1], "sub": r[2] or ""} for r in rows]
        except Exception:
            pass
        try:
            rows = tcm.q(c, "MATCH (s:Syndrome) WHERE s.name CONTAINS $q OR s.aliases CONTAINS $p "
                            "RETURN s.uid, s.name, s.system LIMIT $l",
                         {"q": q, "p": "|" + q + "|", "l": limit})
            out["syndromes"] = [{"id": r[0], "name": r[1], "sub": (r[2] or "") + "轨"} for r in rows]
        except Exception:
            pass
        try:
            rows = tcm.q(c, "MATCH (d:Disease) WHERE d.name CONTAINS $q OR d.aliases CONTAINS $p "
                            "RETURN d.uid, d.name, d.category LIMIT $l",
                         {"q": q, "p": "|" + q + "|", "l": limit})
            out["diseases"] = [{"id": r[0], "name": r[1], "sub": r[2] or ""} for r in rows]
        except Exception:
            pass
        try:
            rows = tcm.q(c, "MATCH (x:Clause) WHERE x.text CONTAINS $q RETURN x.uid, x.text LIMIT $l",
                         {"q": q, "l": limit})
            out["clauses"] = [{"id": r[0], "name": (r[1] or "")[:40], "sub": "条文"} for r in rows]
        except Exception:
            pass
    return out

def neighbors(uid):
    label = label_of(uid)
    c = conn()
    with LOCK:
        nodes, edges = _hop(c, uid, label)
        # 展开方剂时，把"炙甘草"这类饮片再连回基原药，让炮制关系在图上看得见
        if label == "Formula":
            prep_ids = [e["target"] for e in edges if e.get("rel") == "F_PREP"]
            if prep_ids:
                have = {n["id"] for n in nodes}
                for pid in prep_ids:
                    sub_nodes, sub_edges = _hop(c, pid, "Herb")
                    keep = [e for e in sub_edges if e.get("rel") == "PAOZHI"]
                    want = {x for e in keep for x in (e["source"], e["target"])}
                    for n in sub_nodes:
                        if n["id"] in want and n["id"] not in have:
                            have.add(n["id"]); nodes.append(n)
                    edges.extend(keep)
            # 组成里写了炮制名（生甘草/炙甘草/炮附子）时，DB 里有两条线：方→甘草(CONTAINS) 和 方→生甘草(F_PREP)。
            # 图上只留一条「组成」线，直接连到饮片节点；基原药由 生甘草→甘草(炮制) 那条边带出来。
            pair = {e["prep_id"] for e in edges
                    if e.get("rel") == "CONTAINS" and e.get("prep_id")}
            fprep = {e["target"]: e for e in edges if e.get("rel") == "F_PREP"}
            common = pair & set(fprep)
            bases = {e["target"] for e in edges
                     if e.get("rel") == "CONTAINS" and e.get("prep_id") in common}
            if common:
                out = []
                for e in edges:
                    if e.get("rel") == "CONTAINS" and e.get("prep_id") in common:
                        out.append({**fprep[e["prep_id"]], "rel": "CONTAINS",
                                    "seq": e.get("seq"),
                                    "dosage_raw": e.get("dosage_raw"),
                                    "dosage_g": e.get("dosage_g")})
                    elif e.get("rel") == "F_PREP" and e["target"] in common:
                        continue
                    else:
                        out.append(e)
                # 教材组成（TB_HERB）指向的是基原药，已经由 方→饮片→基原 覆盖，去掉免得又画一条线
                edges = [e for e in out
                         if not (e.get("rel") == "TB_HERB" and e["target"] in bases)]
        nodes, edges = _dedupe_tb(nodes, edges)
        # 双轨：同一首方连到「六经证」和「教材证名」两个节点时，把两者之间的 SYN_IS_A(异名) 也画出来，
        # 否则图上两个证并列，看不出它们其实是同一个证
        if label == "Formula":
            sids = [n["id"] for n in nodes if n.get("type") == "Syndrome"]
            if len(sids) > 1:
                have = {(e["source"], e["target"], e["rel"]) for e in edges}
                for a, b, lv, bs in tcm.q(c, """MATCH (a:Syndrome)-[r:SYN_IS_A]->(b:Syndrome)
                                                WHERE a.uid IN $x AND b.uid IN $x
                                                RETURN a.uid, b.uid, r.level, r.basis""", {"x": sids}):
                    if (a, b, "SYN_IS_A") not in have:
                        have.add((a, b, "SYN_IS_A"))
                        edges.append({"source": a, "target": b, "rel": "SYN_IS_A",
                                      "level": lv, "basis": bs})
    return {"uid": uid, "label": label, "nodes": nodes, "edges": edges}


# 各类型没有 name 字段时的取名规则（Clause/Alias 只有 text，Contraindication 只有 text…）
NAME_FALLBACK = {
    "Clause": ("text",), "Alias": ("text",), "Contraindication": ("text",),
    "Aftercare": ("action",), "Reaction": ("manifest", "kind"),
    "Decoction": ("uid",), "SymptomQualifier": ("value", "dimension"),
    "Pulse": ("name",), "Tongue": ("name",), "TongueArea": ("name",),
}


def _display_name(c, label, uid, props=None):
    """按类型挑一个能当标题的字段，绝不因为缺 name 列报错。"""
    props = props or {}
    cands = ["name"] + list(NAME_FALLBACK.get(label, ())) + ["text"]
    for k in cands:
        if k == "uid":
            return uid
        v = props.get(k)
        if v not in (None, ""):
            return short(str(v), 40)
    for k in cands:
        if k == "uid":
            continue
        try:
            row = tcm.q(c, f"MATCH (a:{label} {{uid:$u}}) RETURN a.{k}", {"u": uid})
        except Exception:
            continue          # 该类型没有这个字段，换下一个
        if row and row[0][0] not in (None, ""):
            return short(str(row[0][0]), 40)
    return uid


def detail(uid):
    label = label_of(uid)
    c = conn()
    with LOCK:
        props = {}
        cols = [x for x in COLS.get(label, ["name"]) if x != "name"]
        if cols:
            try:
                row = tcm.q(c, f"MATCH (a:{label} {{uid:$u}}) RETURN " +
                            ", ".join(f"a.{x}" for x in cols), {"u": uid})
                if row:
                    props = dict(zip(cols, row[0]))
            except Exception:
                # 库没迁移（旧库缺新列）：逐列取，能取到几列算几列
                for x in cols:
                    try:
                        r = tcm.q(c, f"MATCH (a:{label} {{uid:$u}}) RETURN a.{x}", {"u": uid})
                        if r:
                            props[x] = r[0][0]
                    except Exception:
                        pass
        if props.get("aliases"):
            props["aliases"] = "、".join(x for x in str(props["aliases"]).split("|") if x)
        name = _display_name(c, label, uid, props)
        nodes, edges = _hop(c, uid, label, limit=80)

    groups = {}
    for e in edges:
        rel = e["rel"]
        outgoing = (e["source"] == uid)
        other = e["target"] if outgoing else e["source"]
        item = next((n for n in nodes if n["id"] == other), None)
        if not item:
            continue
        extra = []
        if rel == "CONTAINS":
            # 原文写了炮制的（炮附子/炙甘草），组成里就直接显示饮片名，基原挂在后面
            if e.get("prep_id"):
                pn = tcm.q(c, "MATCH (x:Herb {uid:$u}) RETURN x.name", {"u": e["prep_id"]})
                if pn and pn[0][0]:
                    item = {**item, "_base": item["name"], "name": pn[0][0]}
            if e.get("as_name") and not e.get("prep_id"):
                item = {**item, "name": e["as_name"]}      # 组成里显示方中习用名（菊花，不是鞠华）
            item = {**item, "_seq": e.get("seq") or 0}
            if e.get("prep") and not e.get("prep_id"):
                item = {**item, "prep": e["prep"]}
            if e.get("dosage_raw"):
                dg = e.get("dosage_g")
                try:
                    dg = float(dg)
                except Exception:
                    dg = 0
                dr = str(e["dosage_raw"])
                if e.get("prep") and dr.endswith("，" + e["prep"]):
                    dr = dr[:-(len(e["prep"]) + 1)]      # 剂量与炮制分开展示，别重复
                extra.append(dr + (f" ≈{dg:g}g" if dg else ""))
            if item.get("_base"):
                extra.insert(0, "基原 " + item["_base"])
            if e.get("modern_prep_id"):
                mn = tcm.q(c, "MATCH (x:Herb {uid:$u}) RETURN x.name", {"u": e["modern_prep_id"]})
                if mn and mn[0][0]:
                    item = {**item, "modern": mn[0][0], "modern_note": e.get("modern_note") or ""}
        if rel == "TB_HERB":
            if e.get("name_raw") and e["name_raw"] != item["name"]:
                item = {**item, "name": e["name_raw"]}
            if e.get("prep"):
                item = {**item, "prep": e["prep"]}
            if e.get("dose_raw"):
                extra.append(str(e["dose_raw"]) + (f" ≈{e['dose_g']}" if e.get("dose_g") else ""))
            item = {**item, "_seq": e.get("seq") or 0}
        if rel == "F_PREP":
            dr = str(e.get("dosage_raw") or "")
            if dr:
                try:
                    dg = float(e.get("dosage_g") or 0)
                except Exception:
                    dg = 0
                extra.append(dr + (f" ≈{dg:g}g" if dg else ""))
        if rel == "PAOZHI":
            if e.get("method"):
                extra.append("炮制 " + str(e["method"]))
            if e.get("purpose"):
                extra.append(str(e["purpose"]))
        if rel == "HAS_DECOCTION":
            bits = [e.get("water") and f"水{e['water']}", e.get("yield") and f"取{e['yield']}",
                    e.get("dose_each")]
            extra.append("·".join(x for x in bits if x))
        if rel == "F_AFTERCARE":
            bits = [e.get("action"), e.get("detail"), e.get("standard")]
            extra.append("｜".join(x for x in bits if x))
            if e.get("caution"):
                extra.append("注意：" + str(e["caution"]))
        if rel == "F_REACTION":
            try:
                r2 = tcm.q(c, "MATCH (x:Reaction {uid:$u}) RETURN x.manifest, x.handling", {"u": other})
                if r2:
                    mf, hd = r2[0]
                    extra.append("｜".join(str(x) for x in (mf, hd) if x))
            except Exception:
                pass
        if rel in ("HAS_PULSE", "HAS_TONGUE"):
            if e.get("weight") not in (None, ""):
                extra.append(f"权重 {e['weight']}")
            if e.get("r_source"):
                extra.append(f"依据 {e['r_source']}")
        if rel in ("MENTIONS_PULSE", "MENTIONS_TONGUE") and e.get("quote"):
            extra.append("原文：" + str(e["quote"]))
        if rel == "TA_LOC" and e.get("kind"):
            extra.append(str(e["kind"]))
        if rel == "SUBSTITUTE":
            if e.get("kind"):
                extra.append(str(e["kind"]))
            if e.get("limit_text"):
                extra.append("注意：" + str(e["limit_text"]))
        if e.get("source_type"):
            extra.append(str(e["source_type"]))
        if e.get("weight") not in (None, "") and rel not in ("HAS_PULSE", "HAS_TONGUE"):
            extra.append(f"权重 {e['weight']}")
        cap = CAPTION.get((rel, "out" if outgoing else "in")) or REL_CN.get(rel, rel)
        if rel == "SYN_IS_A" and (e.get("level") or "") == "异名":
            cap = "教材异名（同一证）"
        g = groups.setdefault(cap, [])
        if not any(x["id"] == other for x in g):
            g.append({**item, "extra": " ".join(extra)})
    for k in list(groups):
        if groups[k] and all("_seq" in x for x in groups[k]):
            groups[k].sort(key=lambda x: x["_seq"])
        groups[k] = [{kk: vv for kk, vv in x.items() if kk != "_seq"} for x in groups[k]]
    # 方的"原方条文"把正条排第一，别让早期挂错/收尾条冒头
    if label == "Formula":
        pc = props.get("primary_clause_uid")
        for k, items in groups.items():
            if items and items[0].get("type") == "Clause" and pc:
                items.sort(key=lambda it: 0 if it.get("id") == pc else 1)
    # 方里的药若存在"今用代用"（人参→党参 之类），在方详情顶部点一句，原文不动
    subst = []
    if label == "Formula":
        with LOCK:
            try:
                for hn, an, kind, lim in tcm.q(c, """MATCH (f:Formula {uid:$f})-[:CONTAINS]->(h:Herb)-[s:SUBSTITUTE]->(a:Herb)
                                                     RETURN h.name, a.name, s.kind, s.limit_text""", {"f": uid}):
                    subst.append({"from": hn, "to": an, "kind": kind, "limit": lim})
                for hn, an, kind, lim in tcm.q(c, """MATCH (f:Formula {uid:$f})-[:TB_HERB]->(h:Herb)-[s:SUBSTITUTE]->(a:Herb)
                                                     RETURN h.name, a.name, s.kind, s.limit_text""", {"f": uid}):
                    subst.append({"from": hn, "to": an, "kind": kind, "limit": lim})
            except Exception:
                subst = []
        seen = set(); uniq = []
        for x in subst:
            k = (x["from"], x["to"], x["kind"])
            if k in seen:
                continue
            seen.add(k); uniq.append(x)
        subst = uniq
    return {"uid": uid, "label": label, "cn": TYPE_CN.get(label, label), "name": name, "subst": subst,
            "props": {k: v for k, v in props.items()},
            "groups": [{"rel": k, "items": v} for k, v in groups.items()]}


# ---------------------------------------------------------------- 首屏子图
def seed_graph(ask):
    """把一次查询的结果直接铺成首屏图：症状/修饰 → 病位/病性 → 证候 → 病机原子 → 方 → 条文。"""
    nodes, edges, seen = [], [], set()

    def add(uid, label, name):
        if uid not in seen:
            seen.add(uid)
            nodes.append(_node(uid, label, name))

    SYM_NAME = {s["uid"]: s["name"] for s in ask["symptoms"]}

    for s in ask["symptoms"]:
        add(s["uid"], "Symptom", s["name"])
    for qq in ask["qualifiers"]:
        add(qq["uid"], "SymptomQualifier", qq["value"])
    for l in ask["loci"]:
        add(l["uid"], "Location", l["name"])
    for n in ask["natures"]:
        add(n["uid"], "Nature", n["name"])

    # 症状→病位/病性/修饰（只连已经存在的节点，避免前端建出悬空边）
    c = conn()
    with LOCK:
        syms = [s["uid"] for s in ask["symptoms"]]
        if syms:
            for su, lu in tcm.q(c, "MATCH (s:Symptom)-[:S_LOC]->(l:Location) WHERE s.uid IN $x RETURN s.uid, l.uid", {"x": syms}):
                if lu in seen:
                    edges.append({"source": su, "target": lu, "rel": "S_LOC"})
            for su, nu, w in tcm.q(c, "MATCH (s:Symptom)-[r:S_NAT]->(n:Nature) WHERE s.uid IN $x RETURN s.uid, n.uid, r.weight", {"x": syms}):
                if nu in seen:
                    edges.append({"source": su, "target": nu, "rel": "S_NAT", "weight": w})
            for su, qu in tcm.q(c, "MATCH (s:Symptom)-[:HAS_Q]->(q:SymptomQualifier) WHERE s.uid IN $x RETURN s.uid, q.uid", {"x": syms}):
                if qu in seen:
                    edges.append({"source": su, "target": qu, "rel": "HAS_Q"})
        quals = [x["uid"] for x in ask["qualifiers"]]
        if quals:
            for qu, nu, w in tcm.q(c, "MATCH (q:SymptomQualifier)-[r:Q_NAT]->(n:Nature) WHERE q.uid IN $x RETURN q.uid, n.uid, r.weight", {"x": quals}):
                if nu in seen:
                    edges.append({"source": qu, "target": nu, "rel": "Q_NAT", "weight": w})

    # 查出来几个证就画几个：证候及其直接关联（病机、方、舌脉、证据）全画；
    # 间接层（方→药、方→条文）由前端按 20 个节点预算自动展开，其余靠点击
    for sy in ask["syndromes"]:
        add(sy["uid"], "Syndrome", sy["name"])
        for a in sy["atoms"]:
            add(a["uid"], "Pathogenesis", f"{a['loc_name']}·{a['nat_name']}")
            # 证候的病位/病性可能不在本次查询命中的集合里（如肝火犯肺带"肝"），补上节点
            add(a["loc"], "Location", a["loc_name"])
            add(a["nat"], "Nature", a["nat_name"])
            edges.append({"source": sy["uid"], "target": a["uid"], "rel": "MANIFESTS",
                          "hit": a["hit"]})
            edges.append({"source": a["uid"], "target": a["loc"], "rel": "P_LOC"})
            edges.append({"source": a["uid"], "target": a["nat"], "rel": "P_NAT"})
        for f in sy["formulas"]:
            add(f["uid"], "Formula", f["name"])
            edges.append({"source": f["uid"], "target": sy["uid"], "rel": "TREATS",
                          "source_type": f["source"]})

    # 用户给的舌脉 + 命中证候的典型舌脉
    c = conn()
    with LOCK:
        for p in ask.get("pulses") or []:
            add(p["uid"], "Pulse", p["name"])
        for t in ask.get("tongues") or []:
            add(t["uid"], "Tongue", t["name"])
        # 舌脉 → 病性/病位（"没有证候挂靠"的舌脉靠这条链连上辨证）
        for uid in [x["uid"] for x in (ask.get("pulses") or [])]:
            for nu, w in tcm.q(c, "MATCH (p:Pulse {uid:$u})-[r:PU_NAT]->(n:Nature) RETURN n.uid, r.weight",
                               {"u": uid}):
                if nu in seen:
                    edges.append({"source": uid, "target": nu, "rel": "PU_NAT", "weight": w})
            for lu in tcm.q(c, "MATCH (p:Pulse {uid:$u})-[:PU_LOC]->(l:Location) RETURN l.uid", {"u": uid}):
                if lu[0] in seen:
                    edges.append({"source": uid, "target": lu[0], "rel": "PU_LOC"})
        for uid in [x["uid"] for x in (ask.get("tongues") or [])]:
            for nu, w in tcm.q(c, "MATCH (t:Tongue {uid:$u})-[r:T_NAT]->(n:Nature) RETURN n.uid, r.weight",
                               {"u": uid}):
                if nu in seen:
                    edges.append({"source": uid, "target": nu, "rel": "T_NAT", "weight": w})
            for lu in tcm.q(c, "MATCH (t:Tongue {uid:$u})-[:T_LOC]->(l:Location) RETURN l.uid", {"u": uid}):
                if lu[0] in seen:
                    edges.append({"source": uid, "target": lu[0], "rel": "T_LOC"})
        if ask.get("syndromes"):
            sus = [sy["uid"] for sy in ask["syndromes"]]   # 所有命中证候都铺舌脉
            # 症状→证候的直连证据（标准定义里点名的症状），只画"这次输入命中的"，避免把定义里十几个症状全铺出来
            for su, syu, sn in tcm.q(c, """MATCH (sy:Syndrome)<-[e:EVIDENCE]-(x:Symptom)
                                          WHERE sy.uid IN $ids AND x.uid IN $syms
                                          RETURN x.uid, sy.uid, e.source_type""",
                                     {"ids": [sy["uid"] for sy in ask["syndromes"]], "syms": syms}):
                add(su, "Symptom", SYM_NAME.get(su, ""))
                edges.append({"source": su, "target": syu, "rel": "EVIDENCE", "source_type": sn})
            for su, pu, pn, w in tcm.q(c, """MATCH (s:Syndrome)-[r:HAS_PULSE]->(p:Pulse) WHERE s.uid IN $x
                                             RETURN s.uid, p.uid, p.name, r.weight""", {"x": sus}):
                add(pu, "Pulse", pn)
                edges.append({"source": su, "target": pu, "rel": "HAS_PULSE", "weight": w})
            for su, tu, tn, w in tcm.q(c, """MATCH (s:Syndrome)-[r:HAS_TONGUE]->(t:Tongue) WHERE s.uid IN $x
                                             RETURN s.uid, t.uid, t.name, r.weight""", {"x": sus}):
                add(tu, "Tongue", tn)
                edges.append({"source": su, "target": tu, "rel": "HAS_TONGUE", "weight": w})

    for di in (ask.get("diseases") or []):
        add(di["uid"], "Disease", di["name"])
        for a in di["atoms"]:
            add(a["uid"], "Pathogenesis", f"{a['loc_name']}·{a['nat_name']}")
            add(a["loc"], "Location", a["loc_name"])
            add(a["nat"], "Nature", a["nat_name"])
            edges.append({"source": di["uid"], "target": a["uid"], "rel": "D_MANIFESTS", "hit": a["hit"]})
            edges.append({"source": a["uid"], "target": a["loc"], "rel": "P_LOC"})
            edges.append({"source": a["uid"], "target": a["nat"], "rel": "P_NAT"})
        for f in di["formulas"]:
            add(f["uid"], "Formula", f["name"])
            edges.append({"source": f["uid"], "target": di["uid"], "rel": "IND_D",
                          "source_type": f["source"]})
        # 病 → 常见证型（数据方向是 证→病，前端按语义翻箭头）：教材 53 病的证型都挂在这里
        for su, sname, st in tcm.q(c, """MATCH (sy:Syndrome)-[:IN_DISEASE]->(d:Disease {uid:$d})
                                         RETURN sy.uid, sy.name, sy.source LIMIT 40""", {"d": di["uid"]}):
            add(su, "Syndrome", sname)
            edges.append({"source": su, "target": di["uid"], "rel": "IN_DISEASE", "source_type": st})

    # 内科病证层（《中医内科学》53 病）：证型 → 所治方、证型 → 所属病，让"病"占住自己那一列
    for sy in (ask.get("syndromes_nk") or []):
        add(sy["uid"], "Syndrome", sy["name"])
        for d in sy.get("diseases") or []:
            add(d["uid"], "Disease", d["name"])
            edges.append({"source": sy["uid"], "target": d["uid"], "rel": "IN_DISEASE"})
        for f in sy["formulas"]:
            add(f["uid"], "Formula", f["name"])
            edges.append({"source": f["uid"], "target": sy["uid"], "rel": "TREATS",
                          "source_type": f["source"]})

    for cl in ask["clauses"][:20]:
        add(cl["formula_uid"], "Formula", cl["formula"])
        add(cl["clause_uid"], "Clause", cl["text"])
        edges.append({"source": cl["clause_uid"], "target": cl["formula_uid"], "rel": "PRESCRIBES"})

    return {"nodes": nodes, "edges": edges}


def tb_hits(c, terms, limit=10):
    """教材层：按主治/功用/方解原文做关键词命中，弥补教材证名与国标证候不同名的缺口。"""
    out = {}
    cy = ("MATCH (f:Formula) WHERE f.indication CONTAINS $t OR f.efficacy CONTAINS $t "
          "OR f.analysis CONTAINS $t RETURN f.uid, f.name, f.efficacy, f.indication, f.analysis, "
          "f.tkind, f.tbook, f.tsec LIMIT 40")
    for t in terms:
        t = (t or "").strip()
        if len(t) < 2:
            continue
        try:
            rows = tcm.q(c, cy, {"t": t})
        except Exception:
            rows = []
        for uid, name, eff, ind, ana, kind, book, sec in rows:
            it = out.setdefault(uid, {"uid": uid, "name": name, "efficacy": eff or "",
                                      "indication": ind or "", "kind": kind or "",
                                      "book": book or "", "sec": sec or "",
                                      "terms": [], "strong": 0})
            if t not in it["terms"]:
                it["terms"].append(t)
            if t in (eff or "") or t in (ind or ""):
                it["strong"] += 1
            else:
                it["_ana"] = (it.get("_ana") or "") or (ana or "")
    hits = sorted(out.values(), key=lambda x: (-x["strong"], -len(x["terms"]), len(x["indication"])))
    for h in hits:
        h.pop("_ana", None)
    return hits[:limit]


def formula_by_name(c, terms, limit=6):
    """输入里带了方名（精确或包含）时，直接把这首方摆出来，别只当症状词去匹配。"""
    out, seen = [], set()
    for t in terms:
        t = (t or "").strip()
        if len(t) < 2:
            continue
        try:
            rows = tcm.q(c, "MATCH (f:Formula) WHERE f.name = $t OR f.name CONTAINS $t "
                            "RETURN f.uid, f.name, f.tkind, f.efficacy, f.tsec ORDER BY size(f.name) LIMIT 20",
                         {"t": t})
        except Exception:
            rows = []
        for uid, name, kind, eff, sec in rows:
            if uid in seen:
                continue
            seen.add(uid)
            out.append({"uid": uid, "name": name, "kind": kind or "", "efficacy": eff or "",
                        "sec": sec or "", "exact": name == t})
    out.sort(key=lambda x: (not x["exact"], len(x["name"])))
    return out[:limit]


def _dedupe_tb(nodes, edges):
    """同一方与同一药既有原文组成又有教材组成时，只保留原文那条边，避免重复连线。"""
    have = {(e["source"], e["target"]) for e in edges if e.get("rel") == "CONTAINS"}
    drop = {(e["source"], e["target"]) for e in edges if e.get("rel") == "TB_HERB"}
    keep, dropped = [], set()
    for e in edges:
        if e.get("rel") == "TB_HERB" and (e["source"], e["target"]) in have:
            dropped.add((e["source"], e["target"])); continue
        keep.append(e)
    used = {e["target"] for e in keep} | {e["source"] for e in keep}
    nodes = [n for n in nodes if n["id"] in used]
    return nodes, keep


def stats_data(c=None):
    c = c or conn()
    labels = ["Book", "Chapter", "Clause", "Formula", "Herb", "Symptom", "Alias", "Location",
              "Nature", "SymptomQualifier", "Syndrome", "Pathogenesis", "Disease",
              "Pulse", "Tongue", "TongueArea"]
    with LOCK:
        out = {lb: tcm.q(c, f"MATCH (x:{lb}) WHERE x.uid <> 'META' RETURN count(x)")[0][0]
               for lb in labels}
        rels = {}
        for rel in ["CONTAINS", "PRESCRIBES", "IND_S", "TREATS", "APPEARS_IN", "S_LOC", "S_NAT",
                    "MANIFESTS", "P_LOC", "P_NAT", "Q_NAT", "S_ALIAS",
                    "HAS_PULSE", "HAS_TONGUE", "MENTIONS_PULSE"]:
            try:
                rels[rel] = tcm.q(c, f"MATCH ()-[r:{rel}]->() RETURN count(r)")[0][0]
            except Exception:
                rels[rel] = 0
    return {"labels": out, "rels": rels}
