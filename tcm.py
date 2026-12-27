#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中医智能查询系统 · P0（Kuzu 版）
=====================================================================
零服务、零 JDK、零端口。pip install kuzu 之后直接跑。

用法：
    python tcm.py init                  建表 + 装入本体层（病位/病性/证候）
    python tcm.py import --dir data     导入 CSV（条文/方/药/症状/别名）
    python tcm.py ask 咳嗽 黄痰 发热      以症测方
    python tcm.py graph 咳嗽            导出子图 JSON（给右侧图面板用）
    python tcm.py stats                 库内统计

数据库就是一个文件：tcm.kuzu，备份=复制这个文件。
=====================================================================
"""

import argparse
import csv
import os
import json
import re
import sys
from pathlib import Path

try:
    import kuzu
except ImportError:
    sys.exit("缺依赖：pip install kuzu   （国内：加 -i https://mirrors.aliyun.com/pypi/simple/）")

ROOT = Path(__file__).resolve().parent
BUILD = "P13.4"   # 版本戳：前后端一致性靠它
DEFAULT_DB = ROOT / "tcm.kuzu"


# ----------------------------------------------------------------- 基础
def connect(db_path=DEFAULT_DB):
    """低内存机器友好：默认 512MB 缓冲池、2 线程，可用环境变量 TCM_BUFFER / TCM_THREADS 调。"""
    buf = int(os.environ.get("TCM_BUFFER", "536870912"))
    thr = int(os.environ.get("TCM_THREADS", "2"))
    return kuzu.Connection(kuzu.Database(str(db_path), buffer_pool_size=buf, max_num_threads=thr))


def q(conn, cy, params=None):
    """返回 list[list]"""
    res = conn.execute(cy, params or {})
    rows = []
    while res.has_next():
        rows.append(res.get_next())
    return rows


def ex(conn, cy, params=None):
    return conn.execute(cy, params or {})


def ensure(conn, cy):
    try:
        conn.execute(cy)
    except RuntimeError as e:
        if "already exists" not in str(e).lower():
            raise


def upsert_node(conn, label, props):
    """Kuzu 没有 MERGE，用「查-改 / 查-建」两步代替，保证导入可重复跑。"""
    key = props["uid"]
    if q(conn, f"MATCH (x:{label} {{uid:$uid}}) RETURN x.uid", {"uid": key}):
        sets = ", ".join(f"x.{k} = ${k}" for k in props if k != "uid")
        if sets:
            ex(conn, f"MATCH (x:{label} {{uid:$uid}}) SET {sets}", props)
    else:
        ex(conn, f"CREATE (x:{label} {{{', '.join(k + ':$' + k for k in props)}}})", props)


def link_props(conn, a_label, a_uid, rtype, b_label, b_uid, props):
    """已存在则更新边属性，不存在则新建（导入可重复跑并修正旧数据）。"""
    if q(conn, f"MATCH (a:{a_label} {{uid:$a}})-[e:{rtype}]->(b:{b_label} {{uid:$b}}) RETURN 1",
         {"a": a_uid, "b": b_uid}):
        sets = ", ".join(f"e.{k} = ${k}" for k in props)
        if sets:
            ex(conn, f"MATCH (a:{a_label} {{uid:$a}})-[e:{rtype}]->(b:{b_label} {{uid:$b}}) SET {sets}",
               {**props, "a": a_uid, "b": b_uid})
    else:
        link(conn, a_label, a_uid, rtype, b_label, b_uid, props)


def link(conn, a_label, a_uid, rtype, b_label, b_uid, props=None):
    """幂等建边：已存在就不重复建（Kuzu 不保证关系唯一）。"""
    props = props or {}
    if q(conn, f"MATCH (a:{a_label} {{uid:$a}})-[e:{rtype}]->(b:{b_label} {{uid:$b}}) RETURN 1",
         {"a": a_uid, "b": b_uid}):
        return
    extra = ""
    if props:
        extra = " {" + ", ".join(f"{k}:${k}" for k in props) + "}"
    ex(conn, f"MATCH (a:{a_label} {{uid:$a}}),(b:{b_label} {{uid:$b}}) CREATE (a)-[:{rtype}{extra}]->(b)",
       {"a": a_uid, "b": b_uid, **props})


def set_props(conn, label, uid, props):
    """给已存在的节点补属性（别名等后到的信息用这个）。"""
    if not props:
        return
    sets = ", ".join(f"x.{k}=${k}" for k in props)
    ex(conn, f"MATCH (x:{label} {{uid:$u}}) SET {sets}", {"u": uid, **props})


# ----------------------------------------------------------------- DDL
DDL = """
CREATE NODE TABLE IF NOT EXISTS Book(uid STRING, name STRING, edition STRING, provider STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Chapter(uid STRING, book_id STRING, no STRING, name STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Clause(uid STRING, book STRING, chapter_no STRING, no INT64, text STRING, text_plain STRING, text_len INT64, note STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Formula(uid STRING, name STRING, primary_clause_uid STRING, primary_text STRING, herb_count INT64, category STRING, source_text STRING, source_type STRING,
  efficacy STRING, indication STRING, tbook STRING, tsec STRING, tkind STRING, tparent STRING,
  usage STRING, mechanism STRING, analysis STRING, features STRING, application STRING,
  differentiation STRING, song STRING, cases STRING, quotes STRING, comp_raw STRING, syndrome_text STRING,
  aliases STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Herb(uid STRING, name STRING, latin STRING, bcao_grade STRING, toxicity STRING,
  flavor STRING, nature STRING, meridian STRING, efficacy STRING,
  bc_part STRING, bc_seq INT64, indication STRING, bc_text STRING, bc_source STRING, source STRING,
  aliases STRING, note STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Symptom(uid STRING, name STRING, body_part STRING, aliases STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Alias(uid STRING, text STRING, note STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Location(uid STRING, name STRING, category STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Nature(uid STRING, name STRING, grp STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS SymptomQualifier(uid STRING, dimension STRING, value STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Syndrome(uid STRING, name STRING, system STRING, source STRING, std_code STRING, note STRING, def STRING, aliases STRING,
  grp STRING, manifestations STRING, mechanism_text STRING, treatment STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Pathogenesis(uid STRING, name STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Disease(uid STRING, name STRING, category STRING, std_code STRING,
  overview STRING, cause STRING, pathogenesis STRING, location_text STRING, path_factor STRING, principle STRING, source STRING,
  aliases STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS TreatmentMethod(uid STRING, name STRING, level STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Decoction(uid STRING, water STRING, fire STRING, duration STRING, yield STRING, strain BOOL, dose_each STRING, temp STRING, raw STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS DecoctionStep(uid STRING, seq INT64, action STRING, target STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Aftercare(uid STRING, seq INT64, action STRING, detail STRING, standard STRING, caution STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Reaction(uid STRING, kind STRING, manifest STRING, mechanism STRING, handling STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Contraindication(uid STRING, category STRING, text STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Pulse(uid STRING, name STRING, keys STRING, alias STRING, position STRING, rate STRING,
  force STRING, body STRING, tension STRING, fluency STRING, rhythm STRING, feature STRING, indication STRING, source STRING,
  PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS Tongue(uid STRING, name STRING, axis STRING, value STRING, area STRING, keys STRING, note STRING, source STRING,
  PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS PulsePart(uid STRING, name STRING, side STRING, pos STRING, zang STRING, note STRING, PRIMARY KEY(uid));
CREATE NODE TABLE IF NOT EXISTS TongueArea(uid STRING, name STRING, zang STRING, jiao STRING, note STRING, PRIMARY KEY(uid));

CREATE REL TABLE IF NOT EXISTS IN_BOOK(FROM Chapter TO Book);
CREATE REL TABLE IF NOT EXISTS IN_CHAPTER(FROM Clause TO Chapter);
CREATE REL TABLE IF NOT EXISTS CROSS_REF(FROM Clause TO Clause, reason STRING);
CREATE REL TABLE IF NOT EXISTS PRESCRIBES(FROM Clause TO Formula);
CREATE REL TABLE IF NOT EXISTS CONTAINS(FROM Formula TO Herb, seq INT64, dosage_raw STRING, dosage_g DOUBLE, dosage_note STRING, prep STRING, special STRING, as_name STRING, prep_id STRING, modern_prep_id STRING, modern_note STRING);
CREATE REL TABLE IF NOT EXISTS DERIVED_FROM(FROM Formula TO Formula);
CREATE REL TABLE IF NOT EXISTS MODIFIED_TO(FROM Formula TO Formula, change STRING);
CREATE REL TABLE IF NOT EXISTS IND_S(FROM Formula TO Symptom, source_type STRING);
CREATE REL TABLE IF NOT EXISTS TREATS(FROM Formula TO Syndrome, source_type STRING);
CREATE REL TABLE IF NOT EXISTS IND_D(FROM Formula TO Disease, source_type STRING);
CREATE REL TABLE IF NOT EXISTS S_ALIAS(FROM Symptom TO Alias);
CREATE REL TABLE IF NOT EXISTS H_ALIAS(FROM Herb TO Alias);
CREATE REL TABLE IF NOT EXISTS F_ALIAS(FROM Formula TO Alias);
CREATE REL TABLE IF NOT EXISTS ATTESTED_IN(FROM Alias TO Clause);
CREATE REL TABLE IF NOT EXISTS APPEARS_IN(FROM Symptom TO Clause);
CREATE REL TABLE IF NOT EXISTS S_LOC(FROM Symptom TO Location);
CREATE REL TABLE IF NOT EXISTS S_NAT(FROM Symptom TO Nature, weight DOUBLE);
CREATE REL TABLE IF NOT EXISTS HAS_Q(FROM Symptom TO SymptomQualifier);
CREATE REL TABLE IF NOT EXISTS Q_NAT(FROM SymptomQualifier TO Nature, weight DOUBLE);
CREATE REL TABLE IF NOT EXISTS PART_OF(FROM Location TO Location);
CREATE REL TABLE IF NOT EXISTS RELATES_TO(FROM Location TO Location, type STRING);
CREATE REL TABLE IF NOT EXISTS MANIFESTS(FROM Syndrome TO Pathogenesis, weight DOUBLE);
CREATE REL TABLE IF NOT EXISTS D_MANIFESTS(FROM Disease TO Pathogenesis, weight DOUBLE);
CREATE REL TABLE IF NOT EXISTS P_LOC(FROM Pathogenesis TO Location);
CREATE REL TABLE IF NOT EXISTS P_NAT(FROM Pathogenesis TO Nature);
CREATE REL TABLE IF NOT EXISTS IN_DISEASE(FROM Syndrome TO Disease);
CREATE REL TABLE IF NOT EXISTS EVIDENCE(FROM Symptom TO Syndrome, weight DOUBLE, source_type STRING);
CREATE REL TABLE IF NOT EXISTS T_TREATS(FROM TreatmentMethod TO Syndrome);
CREATE REL TABLE IF NOT EXISTS REALIZES(FROM Formula TO TreatmentMethod);
CREATE REL TABLE IF NOT EXISTS HAS_DECOCTION(FROM Formula TO Decoction);
CREATE REL TABLE IF NOT EXISTS HAS_STEP(FROM Decoction TO DecoctionStep);
CREATE REL TABLE IF NOT EXISTS F_AFTERCARE(FROM Formula TO Aftercare);
CREATE REL TABLE IF NOT EXISTS F_REACTION(FROM Formula TO Reaction, kind STRING);
CREATE REL TABLE IF NOT EXISTS CONTRA(FROM Formula TO Contraindication);
CREATE REL TABLE IF NOT EXISTS F_PREP(FROM Formula TO Herb, prep STRING, dosage_raw STRING, dosage_g DOUBLE, seq INT64);
CREATE REL TABLE IF NOT EXISTS TB_HERB(FROM Formula TO Herb, seq INT64, name_raw STRING, prep STRING, dose_raw STRING, dose_g STRING);
CREATE REL TABLE IF NOT EXISTS PAOZHI(FROM Herb TO Herb, method STRING, purpose STRING, source STRING);
CREATE REL TABLE IF NOT EXISTS H_MERIDIAN(FROM Herb TO Location, source STRING, note STRING);
CREATE REL TABLE IF NOT EXISTS HAS_PULSE(FROM Syndrome TO Pulse, weight DOUBLE, source STRING);
CREATE REL TABLE IF NOT EXISTS HAS_TONGUE(FROM Syndrome TO Tongue, weight DOUBLE, source STRING);
CREATE REL TABLE IF NOT EXISTS SYN_IS_A(FROM Syndrome TO Syndrome, level STRING, basis STRING);
CREATE REL TABLE IF NOT EXISTS HERB_SAME_AS(FROM Herb TO Herb, level STRING, basis STRING);
CREATE REL TABLE IF NOT EXISTS SUBSTITUTE(FROM Herb TO Herb, kind STRING, scope STRING, limit_text STRING, basis STRING);
CREATE REL TABLE IF NOT EXISTS SYN_ALIAS(FROM Syndrome TO Alias);
CREATE REL TABLE IF NOT EXISTS MENTIONS_PULSE(FROM Clause TO Pulse, quote STRING, note STRING);
CREATE REL TABLE IF NOT EXISTS MENTIONS_TONGUE(FROM Clause TO Tongue, quote STRING, note STRING);
CREATE REL TABLE IF NOT EXISTS T_AREA(FROM Tongue TO TongueArea);
CREATE REL TABLE IF NOT EXISTS TA_LOC(FROM TongueArea TO Location, kind STRING);
CREATE REL TABLE IF NOT EXISTS T_HAS(FROM Tongue TO Tongue, seq INT64);
CREATE REL TABLE IF NOT EXISTS T_NAT(FROM Tongue TO Nature, weight DOUBLE);
CREATE REL TABLE IF NOT EXISTS T_LOC(FROM Tongue TO Location, weight DOUBLE);
CREATE REL TABLE IF NOT EXISTS PART_LOC(FROM PulsePart TO Location, weight DOUBLE, kind STRING);
CREATE REL TABLE IF NOT EXISTS PU_NAT(FROM Pulse TO Nature, weight DOUBLE);
CREATE REL TABLE IF NOT EXISTS PU_LOC(FROM Pulse TO Location, weight DOUBLE);
"""


# ----------------------------------------------------------------- 本体种子
LOCATIONS = [
    ("LOC:心","心","五脏","LOC:上焦"),("LOC:肝","肝","五脏","LOC:下焦"),
    ("LOC:脾","脾","五脏","LOC:中焦"),("LOC:肺","肺","五脏","LOC:上焦"),
    ("LOC:肾","肾","五脏","LOC:下焦"),("LOC:心包","心包","五脏","LOC:上焦"),
    ("LOC:胆","胆","六腑",None),("LOC:胃","胃","六腑","LOC:中焦"),
    ("LOC:小肠","小肠","六腑","LOC:下焦"),("LOC:大肠","大肠","六腑","LOC:下焦"),
    ("LOC:膀胱","膀胱","六腑","LOC:下焦"),("LOC:三焦","三焦","六腑",None),
    ("LOC:脑","脑","奇恒之腑","LOC:肾"),("LOC:髓","髓","奇恒之腑","LOC:肾"),
    ("LOC:骨","骨","奇恒之腑","LOC:肾"),("LOC:脉","脉","奇恒之腑","LOC:心"),
    ("LOC:女子胞","女子胞","奇恒之腑","LOC:肾"),
    ("LOC:目","目","官窍","LOC:肝"),("LOC:耳","耳","官窍","LOC:肾"),
    ("LOC:鼻","鼻","官窍","LOC:肺"),("LOC:口","口","官窍","LOC:脾"),
    ("LOC:舌","舌","官窍","LOC:心"),("LOC:咽喉","咽喉","官窍","LOC:肺"),
    ("LOC:前阴","前阴","官窍","LOC:肾"),("LOC:肛门","肛门","官窍","LOC:大肠"),
    ("LOC:皮","皮","形体","LOC:肺"),("LOC:肉","肉","形体","LOC:脾"),
    ("LOC:筋","筋","形体","LOC:肝"),("LOC:关节","关节","形体",None),
    ("LOC:表","表","部位",None),("LOC:里","里","部位",None),
    ("LOC:半表半里","半表半里","部位",None),
    ("LOC:上焦","上焦","部位",None),("LOC:中焦","中焦","部位",None),
    ("LOC:下焦","下焦","部位",None),("LOC:胸","胸","部位","LOC:上焦"),
    ("LOC:胁","胁","部位",None),("LOC:脘","脘","部位","LOC:中焦"),
    ("LOC:腹","腹","部位","LOC:中焦"),("LOC:少腹","少腹","部位","LOC:下焦"),
    ("LOC:腰","腰","部位","LOC:下焦"),("LOC:背","背","部位",None),
    ("LOC:头面","头面","部位",None),("LOC:四肢","四肢","部位",None),
    ("LOC:太阳","太阳","六经","LOC:表"),("LOC:阳明","阳明","六经","LOC:里"),
    ("LOC:少阳","少阳","六经","LOC:半表半里"),("LOC:太阴","太阴","六经","LOC:里"),
    ("LOC:少阴","少阴","六经","LOC:里"),("LOC:厥阴","厥阴","六经","LOC:里"),
]

NATURES = [
    ("NAT:寒","寒","八纲"),("NAT:热","热","八纲"),("NAT:虚实","虚实","八纲"),
    ("NAT:阴虚","阴虚","八纲"),("NAT:阳虚","阳虚","八纲"),
    ("NAT:气虚","气虚","气"),("NAT:气滞","气滞","气"),("NAT:气逆","气逆","气"),
    ("NAT:气陷","气陷","气"),("NAT:气闭","气闭","气"),("NAT:气脱","气脱","气"),
    ("NAT:血虚","血虚","血"),("NAT:血瘀","血瘀","血"),("NAT:血热","血热","血"),
    ("NAT:出血","出血","血"),
    ("NAT:津亏","津亏","津液"),("NAT:燥","燥","津液"),
    ("NAT:痰","痰","病理产物"),("NAT:湿","湿","病理产物"),("NAT:水","水","病理产物"),
    ("NAT:饮","饮","病理产物"),
    ("NAT:风","风","六淫"),("NAT:内风","内风","六淫"),("NAT:暑","暑","六淫"),
    ("NAT:火","火","六淫"),("NAT:热毒","热毒","六淫"),("NAT:湿毒","湿毒","六淫"),
    ("NAT:食积","食积","其他"),("NAT:虫积","虫积","其他"),("NAT:气郁","气郁","其他"),
]

QUALIFIERS = [
    ("Q:色-黄","色","黄"),("Q:色-白","色","白"),("Q:色-红","色","红"),
    ("Q:色-青紫","色","青紫"),("Q:色-黑","色","黑"),("Q:色-淡白","色","淡白"),
    ("Q:质-稠","质","稠"),("Q:质-稀","质","稀"),("Q:质-黏","质","黏"),
    ("Q:质-泡沫","质","泡沫"),("Q:质-脓","质","脓"),("Q:质-血丝","质","血丝"),
    ("Q:质-干","质","干"),
    ("Q:量-多","量","多"),("Q:量-少","量","少"),("Q:量-无","量","无"),
    ("Q:程度-轻","程度","轻"),("Q:程度-重","程度","重"),("Q:程度-剧","程度","剧"),
    ("Q:时间-夜间","时间","夜间"),("Q:时间-晨起","时间","晨起"),
    ("Q:时间-午后","时间","午后"),("Q:时间-持续","时间","持续"),
    ("Q:时间-阵发","时间","阵发"),
    ("Q:气味-腥臭","气味","腥臭"),("Q:气味-酸腐","气味","酸腐"),
]

Q2N = [
    ("Q:色-黄","NAT:热",0.85),("Q:色-黄","NAT:热毒",0.35),("Q:色-白","NAT:寒",0.60),
    ("Q:色-红","NAT:热",0.70),("Q:色-青紫","NAT:血瘀",0.80),("Q:色-青紫","NAT:寒",0.40),
    ("Q:色-黑","NAT:寒",0.50),("Q:色-淡白","NAT:血虚",0.70),("Q:色-淡白","NAT:气虚",0.50),
    ("Q:质-稠","NAT:热",0.70),("Q:质-稀","NAT:寒",0.50),("Q:质-稀","NAT:饮",0.50),
    ("Q:质-黏","NAT:湿",0.60),("Q:质-黏","NAT:热",0.45),("Q:质-泡沫","NAT:饮",0.80),
    ("Q:质-脓","NAT:热毒",0.80),("Q:质-血丝","NAT:血热",0.60),("Q:质-血丝","NAT:热",0.50),
    ("Q:质-干","NAT:燥",0.80),("Q:质-干","NAT:津亏",0.60),
    ("Q:量-多","NAT:湿",0.60),("Q:量-少","NAT:燥",0.50),("Q:量-少","NAT:阴虚",0.40),
    ("Q:量-无","NAT:燥",0.70),("Q:量-无","NAT:阴虚",0.50),
    ("Q:程度-剧","NAT:气逆",0.40),("Q:时间-夜间","NAT:阴虚",0.50),
    ("Q:时间-夜间","NAT:血瘀",0.35),("Q:时间-晨起","NAT:湿",0.40),
    ("Q:气味-腥臭","NAT:热毒",0.70),("Q:气味-酸腐","NAT:食积",0.70),
]

ZANGXIANG = [
    ("LOC:鼻","LOC:肺","开窍"),("LOC:目","LOC:肝","开窍"),("LOC:口","LOC:脾","开窍"),
    ("LOC:舌","LOC:心","开窍"),("LOC:耳","LOC:肾","开窍"),("LOC:咽喉","LOC:肺","开窍"),
    ("LOC:前阴","LOC:肾","开窍"),("LOC:肛门","LOC:大肠","开窍"),
    ("LOC:皮","LOC:肺","在体"),("LOC:肉","LOC:脾","在体"),("LOC:筋","LOC:肝","在体"),
    ("LOC:脉","LOC:心","在体"),("LOC:骨","LOC:肾","在体"),
    ("LOC:心","LOC:小肠","相表里"),("LOC:肺","LOC:大肠","相表里"),
    ("LOC:脾","LOC:胃","相表里"),("LOC:肝","LOC:胆","相表里"),
    ("LOC:肾","LOC:膀胱","相表里"),("LOC:心包","LOC:三焦","相表里"),
]

DISEASES = [
    ("DIS:咳嗽","咳嗽","肺系病证"),("DIS:喘证","喘证","肺系病证"),
    ("DIS:痰饮","痰饮","肺系病证"),("DIS:肺痿","肺痿","肺系病证"),
    ("DIS:肺痈","肺痈","肺系病证"),("DIS:胃痛","胃痛","脾胃病证"),
    ("DIS:泄泻","泄泻","脾胃病证"),
]

SYNDROMES = [
    ("SYN:风寒束肺","风寒束肺证","脏腑","教材","DIS:咳嗽"),
    ("SYN:风热犯肺","风热犯肺证","脏腑","教材","DIS:咳嗽"),
    ("SYN:燥邪伤肺","燥邪伤肺证","脏腑","教材","DIS:咳嗽"),
    ("SYN:痰湿蕴肺","痰湿蕴肺证","脏腑","教材","DIS:咳嗽"),
    ("SYN:痰热壅肺","痰热壅肺证","脏腑","教材","DIS:咳嗽"),
    ("SYN:寒饮停肺","寒饮停肺证","脏腑","教材","DIS:痰饮"),
    ("SYN:肺气虚","肺气虚证","脏腑","教材","DIS:咳嗽"),
    ("SYN:肺阴虚","肺阴虚证","脏腑","教材","DIS:咳嗽"),
    ("SYN:肝火犯肺","肝火犯肺证","脏腑","教材","DIS:咳嗽"),
    ("SYN:脾胃湿热","脾胃湿热证","脏腑","教材","DIS:胃痛"),
    ("SYN:肝郁脾虚","肝郁脾虚证","脏腑","教材","DIS:泄泻"),
    ("SYN:肝气郁结","肝气郁结证","脏腑","教材",None),
    ("SYN:心脾两虚","心脾两虚证","脏腑","教材",None),
    ("SYN:肾阳虚","肾阳虚证","脏腑","教材",None),
    ("SYN:肾阴虚","肾阴虚证","脏腑","教材",None),
    ("SYN:太阳中风","太阳中风证","六经","伤寒论",None),
    ("SYN:太阳伤寒","太阳伤寒证","六经","伤寒论",None),
    ("SYN:少阳证","少阳证","六经","伤寒论",None),
    ("SYN:阳明腑实","阳明腑实证","六经","伤寒论",None),
    ("SYN:太阴虚寒","太阴虚寒证","六经","伤寒论",None),
    ("SYN:少阴寒化","少阴寒化证","六经","伤寒论",None),
]

PATHO = [
    ("SYN:风寒束肺","LOC:肺","NAT:风",1.0),("SYN:风寒束肺","LOC:肺","NAT:寒",1.0),
    ("SYN:风热犯肺","LOC:肺","NAT:风",1.0),("SYN:风热犯肺","LOC:肺","NAT:热",1.0),
    ("SYN:燥邪伤肺","LOC:肺","NAT:燥",1.0),
    ("SYN:痰湿蕴肺","LOC:肺","NAT:痰",1.0),("SYN:痰湿蕴肺","LOC:肺","NAT:湿",0.8),
    ("SYN:痰热壅肺","LOC:肺","NAT:痰",1.0),("SYN:痰热壅肺","LOC:肺","NAT:热",1.0),
    ("SYN:寒饮停肺","LOC:肺","NAT:寒",0.9),("SYN:寒饮停肺","LOC:肺","NAT:饮",1.0),
    ("SYN:肺气虚","LOC:肺","NAT:气虚",1.0),
    ("SYN:肺阴虚","LOC:肺","NAT:阴虚",1.0),
    ("SYN:肝火犯肺","LOC:肝","NAT:火",1.0),("SYN:肝火犯肺","LOC:肺","NAT:热",0.8),
    ("SYN:脾胃湿热","LOC:脾","NAT:湿",1.0),("SYN:脾胃湿热","LOC:胃","NAT:热",1.0),
    ("SYN:肝郁脾虚","LOC:肝","NAT:气郁",1.0),("SYN:肝郁脾虚","LOC:脾","NAT:气虚",1.0),
    ("SYN:肝气郁结","LOC:肝","NAT:气滞",1.0),
    ("SYN:心脾两虚","LOC:心","NAT:血虚",1.0),("SYN:心脾两虚","LOC:脾","NAT:气虚",1.0),
    ("SYN:肾阳虚","LOC:肾","NAT:阳虚",1.0),("SYN:肾阴虚","LOC:肾","NAT:阴虚",1.0),
    ("SYN:太阳中风","LOC:太阳","NAT:风",1.0),("SYN:太阳伤寒","LOC:太阳","NAT:寒",1.0),
    ("SYN:少阳证","LOC:少阳","NAT:热",0.8),("SYN:阳明腑实","LOC:阳明","NAT:热",1.0),
    ("SYN:太阴虚寒","LOC:太阴","NAT:寒",1.0),("SYN:少阴寒化","LOC:少阴","NAT:阳虚",1.0),
]

BASE_SYMPTOMS = [
    ("S:咳嗽","咳嗽","LOC:肺",[("NAT:气逆",0.6)]),
    ("S:痰","痰","LOC:肺",[("NAT:痰",1.0)]),
    ("S:喘","喘","LOC:肺",[("NAT:气逆",0.9)]),
    ("S:发热","发热",None,[("NAT:热",0.9)]),
    ("S:恶寒","恶寒","LOC:表",[("NAT:寒",0.9)]),
    ("S:口渴","口渴",None,[("NAT:热",0.5),("NAT:津亏",0.5)]),
    ("S:咽痛","咽痛","LOC:咽喉",[("NAT:热",0.8)]),
    ("S:鼻塞","鼻塞","LOC:鼻",[("NAT:风",0.6)]),
    ("S:胸痛","胸痛","LOC:胸",[("NAT:气滞",0.5)]),
    ("S:便溏","便溏","LOC:脾",[("NAT:气虚",0.6),("NAT:湿",0.6)]),
    ("S:便秘","便秘","LOC:大肠",[("NAT:热",0.5),("NAT:津亏",0.6)]),
    ("S:尿黄","尿黄","LOC:膀胱",[("NAT:热",0.8)]),
    ("S:纳差","纳差","LOC:脾",[("NAT:气虚",0.5)]),
    ("S:乏力","乏力",None,[("NAT:气虚",0.8)]),
]


def seed_ontology(conn):
    if (ROOT / "data" / "location.csv").exists():
        if not q(conn, "MATCH (b:Book {uid:'META'}) RETURN b.uid"):
            ex(conn, "CREATE (:Book {uid:'META', name:'本体层已装载', edition:'', provider:''})")
        print("  本体层改由 data/*.csv 提供（可增改），此处只建 META 占位")
        return
    for uid, name, cat, parent in LOCATIONS:
        ex(conn, "CREATE (:Location {uid:$u, name:$n, category:$c})", {"u": uid, "n": name, "c": cat})
    for uid, name, cat, parent in LOCATIONS:
        if parent:
            ex(conn, "MATCH (a:Location {uid:$a}),(b:Location {uid:$b}) CREATE (a)-[:PART_OF]->(b)",
               {"a": uid, "b": parent})
    for a, b, t in ZANGXIANG:
        ex(conn, "MATCH (x:Location {uid:$a}),(y:Location {uid:$b}) CREATE (x)-[:RELATES_TO {type:$t}]->(y)",
           {"a": a, "b": b, "t": t})

    for uid, name, grp in NATURES:
        ex(conn, "CREATE (:Nature {uid:$u, name:$n, grp:$g})", {"u": uid, "n": name, "g": grp})

    for uid, dim, val in QUALIFIERS:
        ex(conn, "CREATE (:SymptomQualifier {uid:$u, dimension:$d, value:$v})",
           {"u": uid, "d": dim, "v": val})
    for qid, nid, w in Q2N:
        ex(conn, "MATCH (q:SymptomQualifier {uid:$q}),(n:Nature {uid:$n}) CREATE (q)-[:Q_NAT {weight:$w}]->(n)",
           {"q": qid, "n": nid, "w": w})

    for uid, name, cat in DISEASES:
        ex(conn, "CREATE (:Disease {uid:$u, name:$n, category:$c})", {"u": uid, "n": name, "c": cat})

    for uid, name, sysname, src, dis in SYNDROMES:
        ex(conn, "CREATE (:Syndrome {uid:$u, name:$n, system:$s, source:$r})",
           {"u": uid, "n": name, "s": sysname, "r": src})
        if dis:
            ex(conn, "MATCH (s:Syndrome {uid:$s}),(d:Disease {uid:$d}) CREATE (s)-[:IN_DISEASE]->(d)",
               {"s": uid, "d": dis})

    made = set()
    for syn_uid, lu, nu, w in PATHO:
        pu = f"P:{lu}+{nu}"
        if pu not in made:
            ex(conn, "CREATE (:Pathogenesis {uid:$u, name:$n})",
               {"u": pu, "n": f"{lu.split(':')[1]}·{nu.split(':')[1]}"})
            ex(conn, "MATCH (p:Pathogenesis {uid:$p}),(l:Location {uid:$l}) CREATE (p)-[:P_LOC]->(l)", {"p": pu, "l": lu})
            ex(conn, "MATCH (p:Pathogenesis {uid:$p}),(n:Nature {uid:$n}) CREATE (p)-[:P_NAT]->(n)", {"p": pu, "n": nu})
            made.add(pu)
        ex(conn, "MATCH (s:Syndrome {uid:$s}),(p:Pathogenesis {uid:$p}) CREATE (s)-[:MANIFESTS {weight:$w}]->(p)",
           {"s": syn_uid, "p": pu, "w": w})

    for uid, name, loc, nats in BASE_SYMPTOMS:
        ex(conn, "CREATE (:Symptom {uid:$u, name:$n, body_part:''})", {"u": uid, "n": name})
        if loc:
            ex(conn, "MATCH (s:Symptom {uid:$s}),(l:Location {uid:$l}) CREATE (s)-[:S_LOC]->(l)", {"s": uid, "l": loc})
        for nid, w in nats:
            ex(conn, "MATCH (s:Symptom {uid:$s}),(n:Nature {uid:$n}) CREATE (s)-[:S_NAT {weight:$w}]->(n)",
               {"s": uid, "n": nid, "w": w})

    ex(conn, "CREATE (:Book {uid:'META', name:'meta', edition:'', provider:''})")
    ex(conn, "MATCH (b:Book {uid:'META'}) SET b.name = '本体层已装载' ")


# ----------------------------------------------------------------- 导入
def read_csv(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def v(row, key, default=""):
    x = row.get(key, default)
    return (x or "").strip()


def migrate(conn):
    """老库补表补列：只加不改，幂等。这样升级只需重跑 import，不用重建库。"""
    # 新版本可能加了节点表/关系表，DDL 全是 IF NOT EXISTS，直接补执行一遍最省事
    for stmt in [x.strip() for x in DDL.strip().split(";") if x.strip()]:
        try:
            conn.execute(stmt)
        except Exception:
            pass
    for col, typ in [("flavor","STRING"),("nature","STRING"),("meridian","STRING"),("efficacy","STRING"),
                     ("bc_part","STRING"),("bc_seq","INT64"),("indication","STRING"),
                     ("bc_text","STRING"),("bc_source","STRING"),("toxicity","STRING")]:
        try:
            conn.execute(f"ALTER TABLE Herb ADD IF NOT EXISTS {col} {typ}")
        except Exception:
            pass
    for col, typ in [("def","STRING")]:
        try:
            conn.execute(f"ALTER TABLE Syndrome ADD IF NOT EXISTS {col} {typ}")
        except Exception:
            pass
    for col, typ in [("as_name","STRING"), ("prep_id","STRING"), ("modern_prep_id","STRING"), ("modern_note","STRING")]:
        try:
            conn.execute(f"ALTER TABLE CONTAINS ADD {col} {typ}")
        except Exception:
            pass
    # 老库没有这两张关系表（与节点表同名，早期建表会失败），这里补建
    for ddl in ["CREATE REL TABLE IF NOT EXISTS F_AFTERCARE(FROM Formula TO Aftercare)",
                "CREATE REL TABLE IF NOT EXISTS F_REACTION(FROM Formula TO Reaction, kind STRING)"]:
        try:
            conn.execute(ddl)
        except Exception:
            pass
    for tab, col, typ in [("HAS_DECOCTION","water","STRING"), ("HAS_DECOCTION","fire","STRING"),
                          ("HAS_DECOCTION","yield","STRING"), ("HAS_DECOCTION","dose_each","STRING"),
                          ("HAS_DECOCTION","temp","STRING"), ("HAS_DECOCTION","raw","STRING"),
                          ("CONTRA","category","STRING"), ("CONTRA","text","STRING"),
                          ("F_AFTERCARE","seq","INT64"), ("F_AFTERCARE","action","STRING"),
                          ("F_AFTERCARE","detail","STRING"), ("F_AFTERCARE","standard","STRING"),
                          ("F_AFTERCARE","caution","STRING"),
                          ("Decoction","raw","STRING"), ("Formula","source_text","STRING"),
                          ("Formula","source_type","STRING")]:
        try:
            conn.execute(f"ALTER TABLE {tab} ADD {col} {typ}")
        except Exception:
            pass
    for tab, col, typ in [("Pulse","position","STRING"), ("Pulse","rate","STRING"), ("Pulse","force","STRING"),
                          ("Pulse","body","STRING"), ("Pulse","tension","STRING"), ("Pulse","fluency","STRING"),
                          ("Pulse","rhythm","STRING"), ("Pulse","feature","STRING"), ("Pulse","indication","STRING"),
                          ("Pulse","keys","STRING"), ("Pulse","alias","STRING"), ("Pulse","source","STRING"),
                          ("Tongue","axis","STRING"), ("Tongue","value","STRING"), ("Tongue","area","STRING"),
                          ("Tongue","keys","STRING"), ("Tongue","note","STRING"), ("Tongue","source","STRING")]:
        try:
            conn.execute(f"ALTER TABLE {tab} ADD IF NOT EXISTS {col} {typ}")
        except Exception:
            pass
    # 旧库里 H_MERIDIAN 只是占位表（无属性），补上
    for col, typ in [("source","STRING"),("note","STRING")]:
        try:
            conn.execute(f"ALTER TABLE H_MERIDIAN ADD {col} {typ}")
        except Exception:
            pass


def import_data(conn, d, verbose=True, only=None):
    """把 data/ 下全部 CSV 灌进已有连接。幂等（upsert / 存在即跳过），可反复跑。"""
    d = Path(d)
    cnt = {}
    # 别名不再建 Alias 节点，统一累计到目标节点的 aliases 属性（"|甲|乙|" 形式，便于精确匹配）
    alias_acc = {}

    def add_alias(label, uid, text):
        text = (text or "").strip()
        if not text:
            return
        bucket = alias_acc.setdefault((label, uid), [])
        if text not in bucket:
            bucket.append(text)

    def flush_alias():
        for (label, uid), texts in alias_acc.items():
            set_props(conn, label, uid, {"aliases": "|" + "|".join(texts) + "|"})

    def need(name):
        if only is not None and name not in only:
            return None
        p = d / name
        if not p.exists():
            if verbose:
                print(f"  跳过（不存在）：{name}")
            return None
        return read_csv(p)

    # ---- 本体层·节点（P5：改由 CSV 提供，可增改；早先写死在 seed_ontology）
    # 必须先于其他表建好：药归经要落 Location，方主治/舌脉主病要挂 Syndrome/Nature
    rows = need("location.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Location", {"uid": v(r,"location_id"), "name": v(r,"name"),
                                           "category": v(r,"category")})
        cnt["Location"] = len(rows)
    rows = need("nature.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Nature", {"uid": v(r,"nature_id"), "name": v(r,"name"), "grp": v(r,"grp")})
        cnt["Nature"] = len(rows)
    rows = need("disease.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Disease", {"uid": v(r,"disease_id"), "name": v(r,"name"),
                                          "category": v(r,"category"), "std_code": v(r,"std_code")})
        cnt["Disease"] = len(rows)
    rows = need("syndrome.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Syndrome", {"uid": v(r,"syndrome_id"), "name": v(r,"name"),
                                           "system": v(r,"system"), "source": v(r,"source"),
                                           "std_code": v(r,"std_code"), "note": v(r,"note")})
            if v(r, "disease_id"):
                link(conn, "Syndrome", v(r,"syndrome_id"), "IN_DISEASE", "Disease", v(r,"disease_id"))
        cnt["Syndrome"] = len(rows)
    rows = need("qualifier.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "SymptomQualifier", {"uid": v(r,"qualifier_id"), "dimension": v(r,"dimension"),
                                                   "value": v(r,"value")})
        cnt["SymptomQualifier"] = len(rows)
    rows = need("pathogenesis.csv")
    if rows:
        for r in rows:
            lu, nu, pid = v(r,"location"), v(r,"nature"), v(r,"pathogenesis_id")
            upsert_node(conn, "Pathogenesis", {"uid": pid,
                                               "name": f"{lu.split(':')[-1]}·{nu.split(':')[-1]}"})
            link(conn, "Pathogenesis", pid, "P_LOC", "Location", lu)
            link(conn, "Pathogenesis", pid, "P_NAT", "Nature", nu)
        cnt["Pathogenesis"] = len(rows)


    rows = need("pathogenesis_tb.csv")
    if rows:
        for r in rows:
            lu, nu, pid = v(r,"location"), v(r,"nature"), v(r,"pathogenesis_id")
            upsert_node(conn, "Pathogenesis", {"uid": pid,
                                               "name": f"{lu.split(':')[-1]}·{nu.split(':')[-1]}"})
            link(conn, "Pathogenesis", pid, "P_LOC", "Location", lu)
            link(conn, "Pathogenesis", pid, "P_NAT", "Nature", nu)
        cnt["Pathogenesis(教材)"] = len(rows)

    rows = need("books.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Book", {"uid": v(r,"book_id"), "name": v(r,"name"),
                                       "edition": v(r,"edition"), "provider": v(r,"provider")})
        cnt["Book"] = len(rows)

    rows = need("chapters.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Chapter", {"uid": v(r,"chapter_id"), "book_id": v(r,"book_id"),
                                          "no": v(r,"chapter_no"), "name": v(r,"name")})
            link(conn, "Chapter", v(r,"chapter_id"), "IN_BOOK", "Book", v(r,"book_id"))
        cnt["Chapter"] = len(rows)

    rows = need("clauses.csv")
    if rows:
        for r in rows:
            txt = v(r, "text")
            upsert_node(conn, "Clause", {
                "uid": v(r,"clause_id"), "book": v(r,"book_id"), "chapter_no": v(r,"chapter_no"),
                "no": int(v(r,"no") or 0), "text": txt,
                "text_plain": v(r,"text_plain") or txt, "text_len": len(txt), "note": v(r,"note")})
            if v(r, "chapter_id_fk"):
                link(conn, "Clause", v(r,"clause_id"), "IN_CHAPTER", "Chapter", v(r,"chapter_id_fk"))
        cnt["Clause"] = len(rows)

    rows = need("formulas.csv")
    if rows:
        for r in rows:
            cids = [x.strip() for x in v(r, "clause_ids").split(";") if x.strip()]
            upsert_node(conn, "Formula", {
                "uid": v(r,"formula_id"), "name": v(r,"name"),
                "primary_clause_uid": cids[0] if cids else "",
                "primary_text": v(r,"primary_text"),
                "herb_count": int(v(r,"herb_count") or 0), "category": v(r,"category"),
                "source_text": v(r,"source_text"), "source_type": v(r,"source_type")})
            for cid in cids:
                link(conn, "Clause", cid, "PRESCRIBES", "Formula", v(r,"formula_id"))
        cnt["Formula"] = len(rows)

    rows = need("herbs.csv")
    if rows:
        for r in rows:
            props = {"uid": v(r,"herb_id"), "name": v(r,"name"), "latin": v(r,"latin"),
                     "bcao_grade": v(r,"bcao_grade"),
                     "toxicity": v(r,"toxicity")}
            if v(r, "source"):
                props["bc_source"] = v(r, "source")
            upsert_node(conn, "Herb", props)
        cnt["Herb"] = len(rows)

    # ---- 本草层：神农本草经 358 条（原文、品级、部、性味、主治）
    # 古名对照：伏苓→茯苓、卮子→栀子、署豫→薯蓣…（数据在 herb_bencao_link.csv）
    # 有对照的：本经条目挂到今名药上，古名落成别名，不另建"伏苓"这种孤立药节点
    links = {}
    for r in (need("herb_bencao_link.csv") or []):
        links[v(r,"bencao_id")] = (v(r,"herb_id"), v(r,"note"))
    rows = need("herbs_bencao.csv")
    if rows:
        n_new = n_link = 0
        for r in rows:
            uid = v(r, "herb_id")
            tgt, lnote = links.get(uid, ("", ""))
            props = {"bcao_grade": v(r,"grade"), "bc_part": v(r,"part"),
                     "bc_seq": int(v(r,"seq") or 0), "flavor": v(r,"flavor"),
                     "nature": v(r,"nature"), "indication": v(r,"indication"),
                     "bc_text": v(r,"bc_text"), "bc_source": v(r,"source")}
            if tgt:
                props["uid"] = tgt
                upsert_node(conn, "Herb", props)
                add_alias("Herb", tgt, v(r, "name"))
                n_link += 1
                continue
            exists = q(conn, "MATCH (x:Herb {uid:$u}) RETURN x.uid", {"u": uid})
            props["uid"] = uid
            if not exists:
                props["name"] = v(r, "name")
                n_new += 1
            upsert_node(conn, "Herb", props)
        cnt["Herb(本经)"] = len(rows)
        print(f"  本草经条目 {len(rows)}（并入今名药 {n_link}，新建药 {n_new}）")

    rows = need("herb_alias.csv")
    if rows:
        for r in rows:
            tid = v(r,"target_id")
            if q(conn, "MATCH (x:Herb {uid:$u}) RETURN x.uid", {"u": tid}):
                add_alias("Herb", tid, v(r,"text"))
        cnt["Herb别名"] = len(rows)

    # ---- 归经：药 → 病位（十二经脏腑复用 Location 节点）
    # ---- 饮片层（P6）：炮制规格作为独立 Herb 节点，用 PAOZHI 指回基原药
    rows = need("herb_prep.csv")
    if rows:
        for r in rows:
            pid, bid = v(r,"prep_id"), v(r,"base_id")
            # 饮片也带毒性：生/炮附子、法/姜/清半夏 均为有毒，炙甘草等无毒
            _prep_tox = "有毒" if any(k in v(r,"name") for k in ("附","半夏","乌头","天南星")) else "无毒"
            upsert_node(conn, "Herb", {"uid": pid, "name": v(r,"name"),
                                       "bc_source": "饮片（炮制规格）",
                                       "toxicity": _prep_tox})
            link_props(conn, "Herb", pid, "PAOZHI", "Herb", bid,
                       {"method": v(r,"method"), "purpose": v(r,"purpose"),
                        "source": v(r,"source")})
        cnt["饮片"] = len(rows)

    # 教材/药典补录的药（党参、水牛角、川木通、关木通）：带性味、毒性、功效
    rows = need("herb_extra.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Herb", {"uid": v(r,"herb_id"), "name": v(r,"name"),
                "flavor": v(r,"flavor"), "nature": v(r,"nature"), "toxicity": v(r,"toxicity"),
                "efficacy": v(r,"efficacy"), "source": v(r,"source"), "note": v(r,"note")})
        cnt["Herb(补录)"] = len(rows)

    # 今用代用 / 法定替换：古方写什么仍连什么，这里只额外挂一条"今天用什么"的边
    rows = need("herb_substitute.csv")
    if rows:
        n = 0
        for r in rows:
            a, b = v(r,"from_herb"), v(r,"to_herb")
            miss = [u for u in (a, b)
                    if not q(conn, "MATCH (x:Herb {uid:$u}) RETURN x.uid", {"u": u})]
            if miss:
                print(f"  跳过代用边 {a} → {b}：库中无 {', '.join(miss)}")
                continue
            link_props(conn, "Herb", a, "SUBSTITUTE", "Herb", b,
                       {"kind": v(r,"kind"), "scope": v(r,"scope"),
                        "limit_text": v(r,"limit_text"), "basis": v(r,"basis")})
            n += 1
        cnt["SUBSTITUTE"] = n

    rows = need("herb_meridian.csv")
    if rows:
        n = 0
        for r in rows:
            h, m = v(r,"herb_id"), v(r,"meridian")
            if not q(conn, "MATCH (x:Herb {uid:$u}) RETURN x.uid", {"u": h}):
                continue
            if not q(conn, "MATCH (x:Location {uid:$u}) RETURN x.uid", {"u": "LOC:"+m}):
                print(f"  跳过归经：库中无 LOC:{m}")
                continue
            link(conn, "Herb", h, "H_MERIDIAN", "Location", "LOC:"+m,
                 {"source": v(r,"source"), "note": v(r,"note")})
            n += 1
        cnt["归经"] = n

    # ---- 教材层（P10）：方剂学教材 405 方（233 正方 + 172 附方）
    rows = need("herbs_tb.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Herb", {"uid": v(r,"herb_id"), "name": v(r,"name")})
            # 已有性味/毒性的药（本经、药典补录）不覆盖，只给缺的填"待校"
            ex(conn, "MATCH (h:Herb {uid:$u}) "
                     "SET h.source = CASE WHEN h.source IS NULL OR h.source = '' THEN $s ELSE h.source END, "
                     "    h.toxicity = CASE WHEN h.toxicity IS NULL OR h.toxicity = '' THEN $t ELSE h.toxicity END",
               {"u": v(r,"herb_id"), "s": v(r,"source"), "t": "待校"})
        cnt["Herb(教材)"] = len(rows)

    rows = need("syndrome_tb.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Syndrome", {"uid": v(r,"syndrome_id"), "name": v(r,"name")})
            ex(conn, "MATCH (s:Syndrome {uid:$u}) SET s.system=$sy, s.source=$so, s.note=$no",
               {"u": v(r,"syndrome_id"), "sy": v(r,"system"), "so": v(r,"source"), "no": v(r,"note")})
        cnt["Syndrome(教材)"] = len(rows)

    rows = need("syndrome_pathogenesis_tb.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "MANIFESTS", "Pathogenesis",
                       v(r,"pathogenesis_id"), {"weight": float(v(r,"weight") or 1.0)})
        cnt["MANIFESTS(教材)"] = len(rows)

    # ---- P11：教材证名对齐 GB/T 16751.2-2021，标准证正式入国标层
    rows = need("syndrome_std.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Syndrome", {"uid": v(r,"syndrome_id"), "name": v(r,"name")})
            ex(conn, """MATCH (s:Syndrome {uid:$u}) SET s.system=$sy, s.source=$so,
                          s.std_code=$sc, s.def=$df, s.note=$no""",
               {"u": v(r,"syndrome_id"), "sy": v(r,"system"), "so": v(r,"source"),
                "sc": v(r,"std_code"), "df": v(r,"def"), "no": v(r,"note")})
        cnt["Syndrome(标准)"] = len(rows)

    rows = need("syndrome_alias.csv")
    if rows:
        # 教材证名并入标准证后，原证名成为标准证的别名。
        # alias_id 形如 AL:SYN:<教材证名>，用 syndrome_std_map 的 tb_id→std_id 找到落点
        m = {}     # 教材证名 → 标准证 uid（syndrome_alias 里记的是教材证名）
        for mr in (need("syndrome_std_map.csv") or []):
            if v(mr, "tb_name") and v(mr, "std_id"):
                m[v(mr, "tb_name")] = v(mr, "std_id")
        n_al = 0
        for r in rows:
            name = v(r, "text")
            tgt = m.get(name)
            if tgt and q(conn, "MATCH (s:Syndrome) WHERE s.uid = $u RETURN s.uid", {"u": tgt}):
                pass
            else:
                src = v(r, "alias_id").split("AL:", 1)[-1] if v(r, "alias_id").startswith("AL:") else ""
                hit = q(conn, "MATCH (s:Syndrome) WHERE s.uid = $u RETURN s.uid", {"u": src}) if src else []
                tgt = hit[0][0] if hit else None
            if tgt:
                add_alias("Syndrome", tgt, v(r, "text"))
                n_al += 1
        cnt["别名(证名)"] = n_al

    rows = need("syndrome_isa.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"child_id"), "SYN_IS_A", "Syndrome", v(r,"parent_id"),
                       {"level": v(r,"level"), "basis": v(r,"basis")})
        cnt["SYN_IS_A"] = len(rows)

    rows = need("syndrome_pathogenesis_std.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "MANIFESTS", "Pathogenesis",
                       v(r,"pathogenesis_id"), {"weight": float(v(r,"weight") or 1.0)})
        cnt["MANIFESTS(标准)"] = len(rows)

    rows = need("syndrome_pulse_std.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "HAS_PULSE", "Pulse", v(r,"pulse_id"),
                       {"weight": float(v(r,"weight") or 1.0), "source": v(r,"source")})
        cnt["HAS_PULSE(标准)"] = len(rows)

    rows = need("syndrome_tongue_std.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "HAS_TONGUE", "Tongue", v(r,"tongue_id"),
                       {"weight": float(v(r,"weight") or 1.0), "source": v(r,"source")})
        cnt["HAS_TONGUE(标准)"] = len(rows)

    rows = need("formula_tb.csv")
    if rows:
        for r in rows:
            uid = v(r,"formula_id")
            if not q(conn, "MATCH (f:Formula {uid:$u}) RETURN f.uid", {"u": uid}):
                ex(conn, "CREATE (:Formula {uid:$u, name:$n})", {"u": uid, "n": v(r,"name")})
            ex(conn, """MATCH (f:Formula {uid:$u}) SET f.efficacy=$eff, f.indication=$ind,
                          f.tbook=$bk, f.tsec=$sec, f.tkind=$kind, f.tparent=$par,
                          f.usage=$us, f.mechanism=$me, f.analysis=$an, f.features=$fe,
                          f.application=$ap, f.differentiation=$df, f.song=$so, f.cases=$ca,
                          f.quotes=$qu, f.comp_raw=$cr, f.syndrome_text=$st,
                          f.source_type=CASE WHEN f.source_type IS NULL OR f.source_type='' THEN '方剂学教材（待校）'
                                             WHEN f.source_type CONTAINS '教材' THEN f.source_type
                                             ELSE f.source_type + '+教材（待校）' END""",
               {"u": uid, "eff": v(r,"efficacy"), "ind": v(r,"indication"), "bk": v(r,"book"),
                "sec": (v(r,"chapter") + "·" + v(r,"section")) if v(r,"section") else v(r,"chapter"),
                "kind": v(r,"kind"), "par": v(r,"parent"), "us": v(r,"usage"), "me": v(r,"mechanism"),
                "an": v(r,"analysis"), "fe": v(r,"features"), "ap": v(r,"application"),
                "df": v(r,"differentiation"), "so": v(r,"song"), "ca": v(r,"cases"),
                "qu": v(r,"quotes"), "cr": v(r,"comp_raw"), "st": v(r,"syndrome_name")})
        cnt["Formula(教材)"] = len(rows)

    rows = need("formula_tb_herb.csv")
    if rows:
        for r in rows:
            link_props(conn, "Formula", v(r,"formula_id"), "TB_HERB", "Herb", v(r,"herb_id"),
                       {"seq": int(float(v(r,"seq") or 0)), "name_raw": v(r,"name_raw"),
                        "prep": v(r,"prep"), "dose_raw": v(r,"dose_raw"), "dose_g": v(r,"dose_g")})
        cnt["TB_HERB"] = len(rows)

    rows = need("formula_tb_syndrome_tb.csv")
    if rows:
        n = 0
        for r in rows:
            hit = q(conn, "MATCH (f:Formula {name:$n}) RETURN f.uid LIMIT 1", {"n": v(r,"formula_name")})
            if not hit:
                continue
            link(conn, "Formula", hit[0][0], "TREATS", "Syndrome", v(r,"syndrome_id"),
                 {"source_type": v(r,"source_type")})
            n += 1
        cnt["TREATS(教材证)"] = n

    rows = need("formula_std_syndrome.csv")
    if rows:
        n = 0
        for r in rows:
            hit = q(conn, "MATCH (f:Formula {name:$n}) RETURN f.uid LIMIT 1", {"n": v(r,"formula_name")})
            if not hit:
                continue
            link_props(conn, "Formula", hit[0][0], "TREATS", "Syndrome", v(r,"syndrome_id"),
                       {"source_type": v(r,"source_type")})
            n += 1
        cnt["TREATS(标准证)"] = n

    # ------------------------------------------------- 病层：《中医内科学》53 病（与金匮病两套并存）
    # 病、证型、代表方全部独立建节点：内科病 DIS:NK:xxx，证型 SYN:NK:xxx，只有方名的方 F:NK:xxx（组成待补）
    # 证型与原库证候同名概率为 0，因此不复用，避免把六经/脏腑证与教材病证混成一锅。
    rows = need("disease_nk.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Disease", {"uid": v(r,"disease_id"), "name": v(r,"name"),
                "category": v(r,"category"), "std_code": v(r,"std_code"),
                "overview": v(r,"overview"), "cause": v(r,"cause"),
                "pathogenesis": v(r,"pathogenesis"), "location_text": v(r,"location_text"),
                "path_factor": v(r,"path_factor"), "principle": v(r,"principle"),
                "source": v(r,"source"), "aliases": v(r,"aliases")})
        cnt["Disease(内科)"] = len(rows)

    rows = need("syndrome_nk.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Syndrome", {"uid": v(r,"syndrome_id"), "name": v(r,"name"),
                "system": v(r,"system"), "source": v(r,"source"),
                "grp": v(r,"group"), "manifestations": v(r,"manifestations"),
                "mechanism_text": v(r,"mechanism"), "treatment": v(r,"treatment")})
        cnt["Syndrome(内科)"] = len(rows)

    rows = need("disease_nk_syndrome.csv")
    if rows:
        for r in rows:
            link(conn, "Syndrome", v(r,"syndrome_id"), "IN_DISEASE", "Disease", v(r,"disease_id"))
        cnt["IN_DISEASE(内科)"] = len(rows)

    rows = need("formula_nk.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Formula", {"uid": v(r,"formula_id"), "name": v(r,"name"),
                "source_type": v(r,"source_type"), "comp_raw": "（组成待补）", "herb_count": 0})
        cnt["Formula(内科)"] = len(rows)

    # 教材方名与库内同方异写（千金苇茎汤＝苇茎汤 之类）：不另建节点，落成别名，保证能查到
    rows = need("formula_nk_alias_apply.csv")
    if rows:
        n = 0
        for r in rows:
            fuid = v(r,"formula_id"); al = v(r,"alias")
            cur = q(conn, "MATCH (f:Formula {uid:$u}) RETURN f.aliases", {"u": fuid})
            if not cur or not al:
                continue
            parts = [x for x in (cur[0][0] or "").split("|") if x]
            if al not in parts:
                parts.append(al)
                ex(conn, "MATCH (f:Formula {uid:$u}) SET f.aliases=$a", {"u": fuid, "a": "|".join(parts)})
                n += 1
        cnt["同方异名(内科)"] = n

    rows = need("formula_nk_syndrome.csv")
    if rows:
        for r in rows:
            link_props(conn, "Formula", v(r,"formula_id"), "TREATS", "Syndrome", v(r,"syndrome_id"),
                       {"source_type": "中医内科学（待校）"})
        cnt["TREATS(内科)"] = len(rows)

    # 教材"临床表现"原文里机械抽出的症状/舌/脉：权重折半（0.6/0.5），标"待校"，
    # 让内科证型能被症状查得到，但不要盖过有条文依据的经方证。
    rows = need("syndrome_nk_evidence.csv")
    if rows:
        # 症状节点在本段之后才由 symptoms.csv 建（曾因此静默丢掉 1003 条边、日志照样打 0），先兜底 upsert
        for r in rows:
            uid_s = v(r,"symptom_id")
            if not q(conn, "MATCH (s:Symptom {uid:$u}) RETURN 1", {"u": uid_s}):
                upsert_node(conn, "Symptom", {"uid": uid_s, "name": v(r,"hit") or uid_s[2:]})
        for r in rows:
            link_props(conn, "Symptom", v(r,"symptom_id"), "EVIDENCE", "Syndrome", v(r,"syndrome_id"),
                       {"weight": 0.6, "source_type": v(r,"source_type")})
        cnt["EVIDENCE(内科)"] = q(conn, "MATCH (:Symptom)-[r:EVIDENCE]->(:Syndrome) RETURN count(r)")[0][0]

    rows = need("syndrome_nk_tongue.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "HAS_TONGUE", "Tongue", v(r,"tongue_id"),
                       {"weight": 0.5, "source": v(r,"source")})
        cnt["HAS_TONGUE(内科)"] = len(rows)

    rows = need("syndrome_nk_pulse.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "HAS_PULSE", "Pulse", v(r,"pulse_id"),
                       {"weight": 0.5, "source": v(r,"source")})
        cnt["HAS_PULSE(内科)"] = len(rows)

    # 症状→证候直连证据（标准定义原文自动抽取，全部待校）
    rows = need("syndrome_evidence.csv")
    if rows:
        # 注意：症状节点清单在后面才导入，这里先兜底 upsert，否则边的端点在库里不存在，
        # Kuzu 的 MATCH 建边会静默失败——曾因此丢掉全部 391 条证据边，而日志照样打印行数。
        for r in rows:
            upsert_node(conn, "Symptom", {"uid": v(r,"symptom_id"), "name": v(r,"symptom_id")[2:]})
        for r in rows:
            link_props(conn, "Symptom", v(r,"symptom_id"), "EVIDENCE", "Syndrome", v(r,"syndrome_id"),
                       {"weight": float(v(r,"weight") or 1.0), "source_type": v(r,"source_type")})
        cnt["EVIDENCE"] = q(conn, "MATCH (:Symptom)-[r:EVIDENCE]->(:Syndrome) RETURN count(r)")[0][0]

    rows = need("tb_syndrome_map.csv")
    if rows:
        # 双轨：教材主治证名不吞掉，另建教材证节点（SYN:TB:xxx），与归一的六经/脏腑证用 SYN_IS_A(异名) 相连；
        # 方同时连两边：一条到六经证（人工确认映射），一条到教材证名（原名）。
        n = n_tb = 0
        for r in rows:
            if (r.get("decision") or "").strip().lower() not in ("confirm", "yes", "1", "是"):
                continue
            sid = (r.get("syndrome_id") or "").strip()
            if not sid:
                continue
            hit_sy = q(conn, "MATCH (s:Syndrome {uid:$s}) RETURN s.name", {"s": sid})
            if not hit_sy:
                continue
            sn = hit_sy[0][0] or sid
            tb_name = (r.get("textbook_name") or "").strip()
            basis = (r.get("basis") or "").strip()
            tbu = None
            if tb_name and tb_name != sn:
                tbu = "SYN:TB:" + tb_name
                upsert_node(conn, "Syndrome", {"uid": tbu, "name": tb_name})
                ex(conn, "MATCH (s:Syndrome {uid:$u}) SET s.system=$sy, s.source=$so, s.note=$no",
                   {"u": tbu, "sy": "教材", "so": "方剂学教材（证名）",
                    "no": f"教材主治证名；与「{sn}」同一证。{basis}".strip()})
                link_props(conn, "Syndrome", tbu, "SYN_IS_A", "Syndrome", sid,
                           {"level": "异名", "basis": basis or "教材主治证名"})
                n_tb += 1
            for fname in (x.strip() for x in (r.get("formulas") or "").split("/")):
                if not fname:
                    continue
                hit = q(conn, "MATCH (f:Formula {name:$n}) RETURN f.uid LIMIT 1", {"n": fname})
                if not hit:
                    continue
                link(conn, "Formula", hit[0][0], "TREATS", "Syndrome", sid,
                     {"source_type": "教材证名映射（人工确认）"})
                if tbu:
                    link(conn, "Formula", hit[0][0], "TREATS", "Syndrome", tbu,
                         {"source_type": "教材证名（原名）"})
                n += 1
        cnt["TREATS(教材证名)"] = n
        cnt["教材证名节点"] = n_tb

    rows = need("formula_tb_syndrome.csv")
    if rows:
        for r in rows:
            link(conn, "Formula", v(r,"formula_id"), "TREATS", "Syndrome", v(r,"syndrome_id"),
                 {"source_type": v(r,"source_type")})
        cnt["TREATS(教材)"] = len(rows)

    rows = need("formula_herb.csv")
    if rows:
        for r in rows:
            dg = v(r, "dosage_g")
            link_props(conn, "Formula", v(r,"formula_id"), "CONTAINS", "Herb", v(r,"herb_id"), {
                "seq": int(v(r,"seq") or 0), "dosage_raw": v(r,"dosage_raw"),
                "dosage_g": float(dg) if dg else 0.0, "dosage_note": v(r,"dosage_note"), "as_name": v(r,"as_name"),
                "prep": v(r,"prep"), "special": v(r,"special"), "prep_id": v(r,"prep_id"), "modern_prep_id": v(r,"modern_prep_id"), "modern_note": v(r,"modern_note")})
        cnt["CONTAINS"] = len(rows)
        # 方 → 饮片（炙甘草/炮附子…）：组成里写了"炙""炮"的，额外连到具体饮片节点
        rows = need("formula_herb.csv")
        for r in rows:
            if not v(r, "prep_id"):
                continue
            dg = v(r, "dosage_g")
            link_props(conn, "Formula", v(r,"formula_id"), "F_PREP", "Herb", v(r,"prep_id"), {
                "prep": v(r,"prep"), "dosage_raw": v(r,"dosage_raw"),
                "dosage_g": float(dg) if dg else 0.0, "seq": int(v(r,"seq") or 0)})
            cnt["F_PREP"] = cnt.get("F_PREP", 0) + 1

    rows = need("herb_same_as.csv")
    if rows:
        for r in rows:
            link_props(conn, "Herb", v(r,"herb_id"), "HERB_SAME_AS", "Herb", v(r,"same_as_id"),
                       {"level": v(r,"level"), "basis": v(r,"basis")})
        cnt["HERB_SAME_AS"] = q(conn, "MATCH (:Herb)-[r:HERB_SAME_AS]->(:Herb) RETURN count(r)")[0][0]

    rows = need("symptoms.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Symptom", {"uid": v(r,"symptom_id"), "name": v(r,"name"),
                                          "body_part": v(r,"body_part")})
        cnt["Symptom"] = len(rows)

    rows = need("symptom_clause.csv")
    if rows:
        for r in rows:
            link(conn, "Symptom", v(r,"symptom_id"), "APPEARS_IN", "Clause", v(r,"clause_id"))
        cnt["APPEARS_IN"] = len(rows)

    rows = need("formula_symptom.csv")
    if rows:
        for r in rows:
            link(conn, "Formula", v(r,"formula_id"), "IND_S", "Symptom", v(r,"symptom_id"),
                 {"source_type": v(r,"source_type")})
        cnt["IND_S"] = len(rows)

    rows = need("formula_syndrome.csv")
    if rows:
        for r in rows:
            link(conn, "Formula", v(r,"formula_id"), "TREATS", "Syndrome", v(r,"syndrome_id"),
                 {"source_type": v(r,"source_type")})
        cnt["TREATS"] = len(rows)

    rows = need("formula_disease.csv")
    if rows:
        for r in rows:
            link(conn, "Formula", v(r,"formula_id"), "IND_D", "Disease", v(r,"disease_id"),
                 {"source_type": v(r,"source_type")})
        cnt["IND_D"] = len(rows)

    # ---- 煎服法（Decoction）+ 服后调护 + 药后反应 + 禁忌（P3 条文与方后注层）
    rows = need("decoction.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Decoction", {
                "uid": v(r,"decoction_id"), "water": v(r,"water"), "fire": v(r,"fire"),
                "duration": v(r,"duration"), "yield": v(r,"yield"),
                "strain": v(r,"strain").lower() == "true", "dose_each": v(r,"dose_each"),
                "temp": v(r,"temp"), "raw": v(r,"raw")})
            link_props(conn, "Formula", v(r,"formula_id"), "HAS_DECOCTION", "Decoction", v(r,"decoction_id"),
                       {"water": v(r,"water"), "fire": v(r,"fire"), "yield": v(r,"yield"),
                        "dose_each": v(r,"dose_each"), "temp": v(r,"temp"), "raw": v(r,"raw")})
        cnt["Decoction"] = len(rows)

    rows = need("aftercare.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Aftercare", {
                "uid": v(r,"aftercare_id"), "seq": int(v(r,"seq") or 0), "action": v(r,"action"),
                "detail": v(r,"detail"), "standard": v(r,"standard"), "caution": v(r,"caution")})
            link_props(conn, "Formula", v(r,"formula_id"), "F_AFTERCARE", "Aftercare", v(r,"aftercare_id"),
                       {"seq": int(v(r,"seq") or 0), "action": v(r,"action"), "detail": v(r,"detail"),
                        "standard": v(r,"standard"), "caution": v(r,"caution")})
        cnt["Aftercare"] = len(rows)

    rows = need("reaction.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Reaction", {
                "uid": v(r,"reaction_id"), "kind": v(r,"kind"), "manifest": v(r,"manifest"),
                "mechanism": v(r,"mechanism"), "handling": v(r,"handling")})
            link_props(conn, "Formula", v(r,"formula_id"), "F_REACTION", "Reaction", v(r,"reaction_id"),
                       {"kind": v(r,"kind")})
        cnt["Reaction"] = len(rows)

    rows = need("contra.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Contraindication", {
                "uid": v(r,"contra_id"), "category": v(r,"category"), "text": v(r,"text")})
            link_props(conn, "Formula", v(r,"formula_id"), "CONTRA", "Contraindication", v(r,"contra_id"),
                       {"category": v(r,"category"), "text": v(r,"text")})
        cnt["Contraindication"] = len(rows)

    # ---- 舌脉层：脉象 28 / 舌象 / 舌部位 / 证候舌脉 / 条文舌脉
    rows = need("pulse.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Pulse", {
                "uid": v(r,"pulse_id"), "name": v(r,"name"), "keys": v(r,"keys"), "alias": v(r,"alias"),
                "position": v(r,"position"), "rate": v(r,"rate"), "force": v(r,"force"),
                "body": v(r,"body"), "tension": v(r,"tension"), "fluency": v(r,"fluency"),
                "rhythm": v(r,"rhythm"), "feature": v(r,"feature"), "indication": v(r,"indication"),
                "source": v(r,"source")})
        cnt["Pulse"] = len(rows)

    rows = need("pulse_part.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "PulsePart", {"uid": v(r,"part_id"), "name": v(r,"name"),
                                            "side": v(r,"side"), "pos": v(r,"pos"),
                                            "zang": v(r,"zang"), "note": v(r,"note")})
        cnt["PulsePart"] = len(rows)

    rows = need("part_loc.csv")
    if rows:
        n = 0
        for r in rows:
            if not q(conn, "MATCH (x:PulsePart {uid:$u}) RETURN x.uid", {"u": v(r,"part_id")}):
                continue
            if not q(conn, "MATCH (x:Location {uid:$u}) RETURN x.uid", {"u": v(r,"location")}):
                continue
            link_props(conn, "PulsePart", v(r,"part_id"), "PART_LOC", "Location", v(r,"location"),
                       {"weight": float(v(r,"weight") or 0), "kind": v(r,"kind")})
            n += 1
        cnt["PART_LOC"] = n

    rows = need("tongue_area.csv")
    if rows:
        part_of = {"心肺": ["心", "肺"], "脾胃": ["脾", "胃"], "肾": ["肾"], "肝": ["肝"]}
        for r in rows:
            aid, zang = v(r,"area_id"), v(r,"zang")
            upsert_node(conn, "TongueArea", {"uid": aid, "name": v(r,"name"),
                                             "zang": zang, "jiao": v(r,"jiao"), "note": v(r,"note")})
            # 部位 → 脏腑（"心肺"拆成心、肺两条边）
            for z in part_of.get(zang, []):
                if q(conn, "MATCH (x:Location {uid:$u}) RETURN x.uid", {"u": "LOC:"+z}):
                    link(conn, "TongueArea", aid, "TA_LOC", "Location", "LOC:"+z, {"kind": "候"})
        cnt["TongueArea"] = len(rows)

    rows = need("tongue.csv")
    if rows:
        for r in rows:
            upsert_node(conn, "Tongue", {
                "uid": v(r,"tongue_id"), "name": v(r,"name"), "axis": v(r,"axis"),
                "value": v(r,"value"), "area": v(r,"area"), "keys": v(r,"keys"),
                "note": v(r,"note"), "source": v(r,"source")})
            areas = v(r, "area") or "全舌"
            if areas and areas != "全舌" and q(conn, "MATCH (x:TongueArea {uid:$u}) RETURN x.uid", {"u": "TA:"+areas}):
                link(conn, "Tongue", v(r,"tongue_id"), "T_AREA", "TongueArea", "TA:"+areas)
        cnt["Tongue"] = len(rows)

    # 舌脉主病：舌象/脉象 → 病性/病位（"没有证候挂靠"的舌脉也能参与辨证）
    for fn, a_label, a_pre, b_label, b_pre, col, rtype in [
        ("pulse_nature.csv", "Pulse", "PU:", "Nature", "NAT:", "nature", "PU_NAT"),
        ("pulse_loc.csv", "Pulse", "PU:", "Location", "LOC:", "location", "PU_LOC"),
        ("tongue_nature.csv", "Tongue", "T:", "Nature", "NAT:", "nature", "T_NAT"),
        ("tongue_loc.csv", "Tongue", "T:", "Location", "LOC:", "location", "T_LOC"),
    ]:
        rows = need(fn)
        if not rows:
            continue
        # 这批是"查表式"映射：先删掉这些舌脉的旧边，否则改口径后旧边会残留
        srcs = sorted({(v(r, "pulse_id") or v(r, "tongue_id")) for r in rows})
        for i in range(0, len(srcs), 200):
            chunk = srcs[i:i + 200]
            try:
                ex(conn, f"MATCH (a:{a_label})-[r:{rtype}]->() WHERE a.uid IN $x DELETE r", {"x": chunk})
            except Exception:
                pass
        n = 0
        for r in rows:
            aid = v(r, "pulse_id") or v(r, "tongue_id")
            bid = v(r, col)
            if not q(conn, f"MATCH (x:{b_label} {{uid:$u}}) RETURN x.uid", {"u": bid}):
                continue
            link_props(conn, a_label, aid, rtype, b_label, bid, {"weight": float(v(r,"weight") or 1)})
            n += 1
        cnt[rtype] = n

    rows = need("tongue_part.csv")
    if rows:
        for r in rows:
            link_props(conn, "Tongue", v(r,"tongue_id"), "T_HAS", "Tongue", v(r,"part_id"),
                       {"seq": int(v(r,"seq") or 0)})
        cnt["T_HAS"] = len(rows)

    rows = need("syndrome_pulse.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "HAS_PULSE", "Pulse", v(r,"pulse_id"),
                       {"weight": float(v(r,"weight") or 1), "source": v(r,"source")})
        cnt["HAS_PULSE"] = len(rows)

    rows = need("syndrome_tongue.csv")
    if rows:
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "HAS_TONGUE", "Tongue", v(r,"tongue_id"),
                       {"weight": float(v(r,"weight") or 1), "source": v(r,"source")})
        cnt["HAS_TONGUE"] = len(rows)

    rows = need("clause_pulse.csv")
    if rows:
        n = 0
        for r in rows:
            if not q(conn, "MATCH (x:Clause {uid:$u}) RETURN x.uid", {"u": v(r,"clause_id")}):
                continue
            if not q(conn, "MATCH (x:Pulse {uid:$u}) RETURN x.uid", {"u": v(r,"pulse_id")}):
                continue
            link_props(conn, "Clause", v(r,"clause_id"), "MENTIONS_PULSE", "Pulse", v(r,"pulse_id"),
                       {"quote": v(r,"quote"), "note": v(r,"note")})
            n += 1
        cnt["MENTIONS_PULSE"] = n

    rows = need("clause_tongue.csv")
    if rows:
        n = 0
        for r in rows:
            if not q(conn, "MATCH (x:Clause {uid:$u}) RETURN x.uid", {"u": v(r,"clause_id")}):
                continue
            link_props(conn, "Clause", v(r,"clause_id"), "MENTIONS_TONGUE", "Tongue", v(r,"tongue_id"),
                       {"quote": v(r,"quote"), "note": v(r,"note")})
            n += 1
        cnt["MENTIONS_TONGUE"] = n

    rows = need("aliases.csv")
    if rows:
        label_rel = {"S": "Symptom", "H": "Herb", "F": "Formula"}
        for r in rows:
            tid = v(r, "target_id")
            lb = label_rel.get(tid.split(":")[0])
            if lb:
                add_alias(lb, tid, v(r, "text"))
        cnt["Alias"] = len(rows)



    # ---- 本体层·关系（P5：CSV 驱动）
    rows = need("location_part_of.csv")
    if rows:
        for r in rows:
            link(conn, "Location", v(r,"location_id"), "PART_OF", "Location", v(r,"parent_id"))
    rows = need("zangxiang.csv")
    if rows:
        for r in rows:
            link_props(conn, "Location", v(r,"location_id"), "RELATES_TO", "Location", v(r,"target_id"),
                       {"type": v(r,"type")})
    rows = need("q_nature.csv")
    if rows:
        for r in rows:
            link_props(conn, "SymptomQualifier", v(r,"qualifier_id"), "Q_NAT", "Nature", v(r,"nature"),
                       {"weight": float(v(r,"weight") or 0.5)})
    rows = need("syndrome_pathogenesis.csv")
    if rows:
        n = 0
        for r in rows:
            link_props(conn, "Syndrome", v(r,"syndrome_id"), "MANIFESTS", "Pathogenesis",
                       v(r,"pathogenesis_id"), {"weight": float(v(r,"weight") or 0.5)})
            n += 1
        cnt["MANIFESTS"] = n
    rows = need("disease_pathogenesis.csv")
    if rows:
        n = 0
        for r in rows:
            link_props(conn, "Disease", v(r,"disease_id"), "D_MANIFESTS", "Pathogenesis",
                       v(r,"pathogenesis_id"), {"weight": float(v(r,"weight") or 0.5)})
            n += 1
        cnt["D_MANIFESTS"] = n
    rows = need("symptom_loc.csv")
    if rows:
        for r in rows:
            link(conn, "Symptom", v(r,"symptom_id"), "S_LOC", "Location", v(r,"location"))
        cnt["S_LOC"] = len(rows)
    rows = need("symptom_nature.csv")
    if rows:
        for r in rows:
            link_props(conn, "Symptom", v(r,"symptom_id"), "S_NAT", "Nature", v(r,"nature"),
                       {"weight": float(v(r,"weight") or 0.5)})
        cnt["S_NAT"] = len(rows)

    if q(conn, "MATCH (b:Book {uid:'META'}) RETURN b.uid"):
        ex(conn, "MATCH (b:Book {uid:'META'}) SET b.name = '本体层已装载'")
    else:
        ex(conn, "CREATE (:Book {uid:'META', name:'本体层已装载', edition:'', provider:''})")


    flush_alias()
    # 教材常用词并入症状别名：让「嗳气 / 不寐 / 腹泻」这类说法也能查（只作别名，不新建症状节点）
    rows = need("symptom_alias_nk.csv")
    if rows:
        n = 0
        for r in rows:
            su, al = v(r,"symptom_id"), v(r,"alias")
            cur = q(conn, "MATCH (s:Symptom {uid:$u}) RETURN s.aliases", {"u": su})
            if not cur or not al:
                continue
            parts = [x for x in (cur[0][0] or "").split("|") if x]
            if al not in parts:
                parts.append(al)
                ex(conn, "MATCH (s:Symptom {uid:$u}) SET s.aliases=$a", {"u": su, "a": "|" + "|".join(parts) + "|"})
                n += 1
        cnt["症状别名(教材词)"] = n

    if alias_acc:
        cnt["别名(写入节点属性)"] = sum(len(t) for t in alias_acc.values())

    if verbose:
        print("导入完成：" + "、".join(f"{k} {n}" for k, n in cnt.items()))
    return cnt


def cmd_import(args):
    conn = connect(args.db)
    migrate(conn)
    return import_data(conn, Path(args.dir))


def node_tables():
    return re.findall(r"CREATE NODE TABLE IF NOT EXISTS (\w+)\(", DDL)


def rel_tables():
    return re.findall(r"CREATE REL TABLE IF NOT EXISTS (\w+)\(", DDL)


def reset_graph(conn):
    """清空所有节点（关系跟着删），给"删行后重建"用。CSV 才是真源。"""
    n = 0
    for t in node_tables():
        try:
            ex(conn, f"MATCH (n:{t}) DETACH DELETE n")
            n += 1
        except RuntimeError:
            pass
    return n


# ----------------------------------------------------------------- 解析
def build_dict(conn):
    names = {r[0]: r[1] for r in q(conn, "MATCH (s:Symptom) RETURN s.uid, s.name")}
    alias = {}
    for u, al in q(conn, "MATCH (s:Symptom) RETURN s.uid, s.aliases"):
        for t in (al or "").split("|"):
            if t.strip():
                alias.setdefault(t.strip(), u)
    quals = {r[0]: r[1] for r in q(conn, "MATCH (q:SymptomQualifier) RETURN q.value, q.uid")}
    return names, alias, quals


def pulse_tongue_dict(conn):
    """舌脉词典：keys 里用 | 分隔多种叫法（浮脉|脉浮），命中全名或简称。"""
    out = {}
    for uid, name, keys in q(conn, "MATCH (p:Pulse) RETURN p.uid, p.name, p.keys"):
        out[uid] = [x for x in (keys or name or "").split("|") if x] or [name]
    for uid, name, keys in q(conn, "MATCH (t:Tongue) RETURN t.uid, t.name, t.keys"):
        out[uid] = [x for x in (keys or name or "").split("|") if x] or [name]
    return out


def resolve_evidence(conn, terms):
    """从输入里认出脉象/舌象。
       '脉滑数' → 滑、数（脉后逐字切）；'苔黄腻' → 黄、腻；'舌淡胖有齿痕' → 淡白/胖大/齿痕。
       keys 里的整体叫法（浮脉/脉浮/舌红苔黄腻）也照常命中。"""
    dic = pulse_tongue_dict(conn)
    hit = []

    def take(uid):
        if uid not in hit:
            hit.append(uid)

    # 值 → uid，按"最长优先"匹配，避免"淡"抢了"淡白"
    by_val = {}
    for only_whole in (True, False):
        for uid, ax, val, area in q(conn, "MATCH (t:Tongue) RETURN t.uid, t.axis, t.value, t.area"):
            if not val:
                continue
            if only_whole and area not in ("全舌", "", None):
                continue
            by_val.setdefault(ax, {}).setdefault(val, uid)
    PU1 = {n.replace("脉", ""): u for u, n in q(conn, "MATCH (p:Pulse) RETURN p.uid, p.name")}

    for t in terms:
        for uid, keys in dic.items():
            if any(k and k in t for k in keys if len(k) >= 2):
                take(uid)
        # 分部说法：'寸浮' '右关实' '尺中迟' → 部位略过，脉体照认
        if any(w in t for w in ("寸口", "寸", "关", "尺", "趺阳")):
            rest = t
            for w in ("寸口", "寸", "关", "尺", "趺阳"):
                rest = rest.replace(w, "")
            for ch in rest:
                if ch in PU1:
                    take(PU1[ch])
        # 脉：取最后一个"脉"之后的字，逐字认（滑数 → 滑、数）
        if "脉" in t:
            seg = t.rsplit("脉", 1)[1]
            for i, ch in enumerate(seg):
                if ch in PU1:
                    take(PU1[ch])
        # 苔：苔后是苔色/苔质/润燥（苔质可多个：厚腻 → 厚 + 腻）
        if "苔" in t:
            seg = t.rsplit("苔", 1)[1] or t
            for ax in ("苔色", "苔质", "润燥"):
                table = by_val.get(ax, {})
                for val in sorted(table, key=len, reverse=True):
                    if val and val in seg:
                        take(table[val])
                        if ax != "苔质":
                            break
        # 舌：舌色/舌形/舌态/部位（舌形可多个：淡胖有齿痕 → 胖大 + 齿痕）
        if "舌" in t:
            KEYS = {"舌色": {"淡": "T:淡白舌", "红": "T:红舌", "绛": "T:绛舌",
                             "紫": "T:紫舌", "青": "T:青舌", "暗": "T:暗舌"},
                    "舌形": {"胖": "T:胖大舌", "瘦": "T:瘦薄舌", "裂": "T:裂纹舌",
                             "齿": "T:齿痕舌", "刺": "T:芒刺舌", "镜": "T:光滑舌"}}
            for ax in ("舌色", "舌形", "舌态"):
                table = by_val.get(ax, {})
                done = False
                for val in sorted(table, key=len, reverse=True):
                    if val and val in t:
                        take(table[val])
                        done = True
                        if ax != "舌形":
                            break
                if not done or ax == "舌形":
                    for ch, uid in KEYS.get(ax, {}).items():
                        if ch in t:
                            take(uid)
    return hit


def resolve(conn, terms):
    names, alias, quals = build_dict(conn)
    name2uid = {n: u for u, n in names.items()}
    syms, qual = [], []
    missed = []
    for t in terms:
        if t in names:
            syms.append(t)
        elif t in name2uid:
            syms.append(name2uid[t])
        elif t in alias:
            syms.append(alias[t])
        else:
            hit = False
            for i in (1, 2):
                if len(t) > i and t[:i] in quals and t[i:] in name2uid:
                    qual.append(quals[t[:i]])
                    syms.append(name2uid[t[i:]])
                    hit = True
                    break
            if not hit:
                missed.append(t)
    return list(dict.fromkeys(syms)), list(dict.fromkeys(qual)), missed


# ----------------------------------------------------------------- 查询
def _sents(txt):
    """条文切句：保留标点归属，按句号/分号断，逗号不断（一句里常是"脉…，…主之"）。"""
    out, cur = [], ""
    for ch in txt or "":
        cur += ch
        if ch in "。；;":
            out.append(cur.strip())
            cur = ""
    if cur.strip():
        out.append(cur.strip())
    return out


def ask_data(conn, terms, min_weight=0.5, top=6):
    """以症测方的完整结果。CLI 与前端共用这一份算法，改评分只改这里。"""
    CONFLICT = [("NAT:寒", "NAT:热"), ("NAT:燥", "NAT:湿"), ("NAT:热毒", "NAT:寒"), ("NAT:寒", "NAT:热毒")]
    conflicts = {frozenset(p) for p in CONFLICT}

    syms, qual, missed = resolve(conn, terms)
    ev = resolve_evidence(conn, terms)          # 脉象 / 舌象
    pulses = [u for u in ev if u.startswith("PU:")]
    tongues = [u for u in ev if u.startswith("T:")]
    if ev:                                      # 认出来的舌脉词，不再算"未识别"
        missed = [m for m in missed if not resolve_evidence(conn, [m])]
    out = {"terms": list(terms), "min_weight": min_weight, "missed": missed,
           "symptoms": [], "qualifiers": [], "loci": [], "natures": [],
           "syndromes": [], "diseases": [], "clauses": [], "pulses": [], "tongues": []}
    for uid, name, feature in q(conn, "MATCH (p:Pulse) WHERE p.uid IN $x RETURN p.uid, p.name, p.feature", {"x": pulses}):
        out["pulses"].append({"uid": uid, "name": name, "feature": feature})
    for uid, name, axis in q(conn, "MATCH (t:Tongue) WHERE t.uid IN $x RETURN t.uid, t.name, t.axis", {"x": tongues}):
        out["tongues"].append({"uid": uid, "name": name, "axis": axis})

    # 分部（寸关尺）：'右关实' → 右关，'寸浮' → 左右寸都算
    want = []
    for t in terms:
        for side in ("左", "右"):
            for pos in ("寸", "关", "尺"):
                if side + pos in t:
                    want.append(f"PP:{side}{pos}")
        if not any(("左" + p) in t or ("右" + p) in t for p in ("寸", "关", "尺")):
            for pos in ("寸", "关", "尺"):
                if pos in t:
                    want += [f"PP:左{pos}", f"PP:右{pos}"]
    out["pulse_parts"] = []
    for uid, name, zang in q(conn, "MATCH (x:PulsePart) WHERE x.uid IN $x RETURN x.uid, x.name, x.zang", {"x": sorted(set(want))}):
        zs = [r[0] for r in q(conn, """MATCH (x:PulsePart {uid:$u})-[:PART_LOC]->(l:Location)
                                       RETURN l.name ORDER BY l.name""", {"u": uid})]
        out["pulse_parts"].append({"uid": uid, "name": name, "zang": zang, "loci": zs})

    if not syms and not qual and not ev:
        return out

    out["symptoms"] = [{"uid": u, "name": n} for u, n in
                       q(conn, "MATCH (s:Symptom) WHERE s.uid IN $x RETURN s.uid, s.name", {"x": syms})]
    out["qualifiers"] = [{"uid": u, "dimension": d, "value": v} for u, d, v in
                         q(conn, "MATCH (q:SymptomQualifier) WHERE q.uid IN $x RETURN q.uid, q.dimension, q.value", {"x": qual})]

    locs = {r[0] for r in q(conn, "MATCH (s:Symptom)-[:S_LOC]->(l:Location) WHERE s.uid IN $x RETURN DISTINCT l.uid", {"x": syms})}
    nats_s = {r[0] for r in q(conn, "MATCH (s:Symptom)-[r:S_NAT]->(n:Nature) WHERE s.uid IN $x AND r.weight >= $w RETURN DISTINCT n.uid", {"x": syms, "w": min_weight})}
    nats_q = {r[0] for r in q(conn, "MATCH (q:SymptomQualifier)-[r:Q_NAT]->(n:Nature) WHERE q.uid IN $x AND r.weight >= $w RETURN DISTINCT n.uid", {"x": qual, "w": min_weight})}
    nats_e = {r[0] for r in q(conn, "MATCH (p:Pulse)-[r:PU_NAT]->(n:Nature) WHERE p.uid IN $x AND r.weight >= $w RETURN DISTINCT n.uid", {"x": pulses, "w": min_weight})}
    nats_e |= {r[0] for r in q(conn, "MATCH (t:Tongue)-[r:T_NAT]->(n:Nature) WHERE t.uid IN $x AND r.weight >= $w RETURN DISTINCT n.uid", {"x": tongues, "w": min_weight})}
    locs_e = {r[0] for r in q(conn, "MATCH (p:Pulse)-[:PU_LOC]->(l:Location) WHERE p.uid IN $x RETURN DISTINCT l.uid", {"x": pulses})}
    locs_e |= {r[0] for r in q(conn, "MATCH (t:Tongue)-[:T_LOC]->(l:Location) WHERE t.uid IN $x RETURN DISTINCT l.uid", {"x": tongues})}
    locs |= locs_e
    nats = nats_s | nats_q | nats_e
    out["loci"] = [{"uid": a, "name": b} for a, b in
                   q(conn, "MATCH (l:Location) WHERE l.uid IN $x RETURN l.uid, l.name", {"x": sorted(locs)})]
    out["natures"] = [{"uid": a, "name": b} for a, b in
                      q(conn, "MATCH (n:Nature) WHERE n.uid IN $x RETURN n.uid, n.name", {"x": sorted(nats)})]

    # 复合舌象：要素命中两个以上，就算这个复合舌象也命中（"舌淡胖有齿痕 苔白滑" → 舌淡胖苔白滑）
    comp = {}
    for cid, pid in q(conn, "MATCH (a:Tongue)-[:T_HAS]->(b:Tongue) RETURN a.uid, b.uid"):
        comp.setdefault(cid, []).append(pid)
    # 覆盖率要到 75%（三条里对两条不够），且最多补两个，免得一说"淡胖齿痕"就冒出一堆复合舌
    cand = []
    for cid, parts in comp.items():
        if cid in tongues or not parts:
            continue
        hit = len(set(parts) & set(tongues))
        if hit >= 2 and hit / len(parts) >= 0.75:
            cand.append((hit / len(parts), cid))
    cand.sort(reverse=True)
    for ratio, cid in cand[:2]:
        tongues.append(cid)
        nm = q(conn, "MATCH (t:Tongue {uid:$u}) RETURN t.name", {"u": cid})
        if nm:
            out["tongues"].append({"uid": cid, "name": nm[0][0], "axis": "复合"})
    # 证候 → 舌脉：用户给了"脉滑数 苔黄腻"，对得上的证候直接抬分（症状少也能进门）
    ev_map, ev_tot = {}, {}
    for su, pu, wt in q(conn, "MATCH (s:Syndrome)-[r:HAS_PULSE]->(p:Pulse) RETURN s.uid, p.uid, r.weight"):
        w = float(wt or 1.0)
        ev_map.setdefault(su, [0.0, 0])[0] += w if pu in pulses else 0
        ev_tot[su] = ev_tot.get(su, 0.0) + w          # 该证声明的脉（权重合计）
    for su, tu in q(conn, "MATCH (s:Syndrome)-[:HAS_TONGUE]->(t:Tongue) RETURN s.uid, t.uid"):
        ev_map.setdefault(su, [0.0, 0])[1] += 1 if tu in tongues else 0
    n_ev = len(pulses) + len(tongues)

    # 方证相符：某证下的方本身治的就是输入的症状（方 IND_S 症状），给这个证加一点分。
    # 这解决"证候原子命中率低、但它的方正是对症方"的排位问题（如 噫气 → 旋复代赭石汤）
    ev_n = {}
    for su_, cnt_ in q(conn, """MATCH (sy:Syndrome)<-[e:EVIDENCE]-(s:Symptom)
                                  WHERE s.uid IN $x RETURN sy.uid, count(s)""", {"x": syms}):
        ev_n[su_] = cnt_

    fhit = {}
    for su_, fu_ in q(conn, """MATCH (sy:Syndrome)<-[:TREATS]-(f:Formula)-[:IND_S]->(s:Symptom)
                               WHERE s.uid IN $x RETURN sy.uid, f.uid""", {"x": syms}):
        fhit.setdefault(su_, set()).add(fu_)

    rows = []
    if nats or n_ev:
        if syms and nats and locs:
            raw = q(conn, """MATCH (sy:Syndrome)-[:MANIFESTS]->(p:Pathogenesis)
                             MATCH (p)-[:P_LOC]->(l:Location)
                             MATCH (p)-[:P_NAT]->(n:Nature)
                             WHERE l.uid IN $locs AND n.uid IN $nats AND sy.system <> '教材' 
                             RETURN sy.uid, sy.name, sy.system, count(DISTINCT p.uid)""",
                    {"locs": sorted(locs), "nats": sorted(nats)})
        elif syms and nats:
            # 病位未定时退化为纯病性匹配，阈值抬高以免噪声
            raw = q(conn, """MATCH (sy:Syndrome)-[:MANIFESTS]->(p:Pathogenesis)
                             MATCH (p)-[:P_NAT]->(n:Nature)
                             WHERE n.uid IN $nats AND sy.system <> '教材'
                             RETURN sy.uid, sy.name, sy.system, count(DISTINCT p.uid)""",
                    {"nats": sorted(nats)})
        else:
            # 没有可用症状（或病位/病性只来自脉象）：不拿舌脉推出来的病位病性去硬筛，全证候按舌脉分排
            # 只给了舌脉、没有可用症状：从舌脉反推证候（hits 记 0，全靠舌脉分）
            raw = q(conn, "MATCH (sy:Syndrome) WHERE sy.system <> '教材' RETURN sy.uid, sy.name, sy.system, 0")
        tot = {r[0]: r[1] for r in q(conn, """MATCH (sy:Syndrome)-[:MANIFESTS]->(p:Pathogenesis)
                                              WHERE sy.system <> '教材'
                                              RETURN sy.uid, count(DISTINCT p.uid)""")}
        snat = {}
        for su, nuid in q(conn, """MATCH (sy:Syndrome)-[:MANIFESTS]->(p:Pathogenesis)-[:P_NAT]->(n:Nature)
                                   RETURN sy.uid, n.uid"""):
            snat.setdefault(su, set()).add(nuid)
        thr = 0.3 if locs else 0.5
        if n_ev:
            thr = 0.15
        for su, name, sysname, hits in raw:
            # 对立病性只在"该证的这个病性本身没被认出来"时才算冲突：
            # 表现为"恶寒 + 发热"时，太阳伤寒的"寒"已被认到，不能因为出现"热"就判它对立
            bad = sum(1 for x in snat.get(su, ())
                      if x not in nats and any(frozenset((x, y)) in conflicts for y in nats))
            score = (hits - 0.9 * bad) / max(tot.get(su, hits), 1)
            np_, nt_ = ev_map.get(su, [0.0, 0])
            if n_ev:
                n_hit = np_ + nt_
                score = score + 0.24 * n_hit
                if np_ and ev_tot.get(su):
                    # 输入覆盖了该证声明的几分之几：同样对上一条脉，"主脉独显"的证要排在"兼脉沾边"的证之前
                    score = score + 0.10 * min(np_ / ev_tot[su], 1.0)
                if n_hit:
                    score = max(score, 0.45 + 0.08 * n_hit)   # 舌脉对上了，症状少也要让它进门
                elif pulses:
                    # 脉是决定性的（浮 vs 滑数能定表里），给了脉却一条都对不上才明显压
                    score = score * 0.60
                else:
                    score = score * 0.92                      # 只给舌：舌的病性已并入，轻微折一下即可
            if fhit.get(su):
                score = score + 0.15 * min(len(fhit[su]), 2)
            # 症状→证候的直连证据（标准定义里点名的症状）：命中的越多，这个证越该靠前
            if ev_n.get(su):
                score = score + 0.12 * min(ev_n[su], 3)
            if score < thr:
                continue
            atoms = [{"uid": pu, "loc": lu, "loc_name": ln, "nat": nu, "nat_name": nn,
                      "hit": (lu in locs and nu in nats)}
                     for pu, lu, ln, nu, nn in q(conn, """MATCH (sy:Syndrome {uid:$s})-[:MANIFESTS]->(p:Pathogenesis)
                                                         MATCH (p)-[:P_LOC]->(l:Location)
                                                         MATCH (p)-[:P_NAT]->(n:Nature)
                                                         RETURN p.uid, l.uid, l.name, n.uid, n.name""", {"s": su})]
            forms = [{"uid": fu, "name": fn, "source": st} for fu, fn, st in
                     q(conn, "MATCH (f:Formula)-[e:TREATS]->(sy:Syndrome {uid:$s}) RETURN f.uid, f.name, e.source_type", {"s": su})]
            rows.append({"uid": su, "name": name, "system": sysname, "hits": hits,
                         "total": tot.get(su, hits), "bad": bad, "score": round(min(score, 1.0), 4),
                         "atoms": atoms, "formulas": forms,
                         "pulse_hits": round(np_, 1), "tongue_hits": nt_})
        rows.sort(key=lambda r: -r["score"])
        # 有强命中（≥0.5）时，把明显够不着的低分证刷掉，免得噪声证把图撑满
        if rows and rows[0]["score"] >= 0.5:
            rows = [r for r in rows if r["score"] >= 0.45]
        out["syndromes"] = rows[:top]

    # ---- 病层（P9）：证候标准只管证，病名按《病证分类与代码》单列。
    # 病不带舌脉权重，只用"病位+病性"命中率排序，阈值 0.5，最多 4 条，避免和证候抢位。
    if syms and locs and nats:
        tot_d = {r[0]: r[1] for r in q(conn, "MATCH (d:Disease)-[:D_MANIFESTS]->(p:Pathogenesis) RETURN d.uid, count(DISTINCT p.uid)")}
        raw_d = q(conn, """MATCH (d:Disease)-[:D_MANIFESTS]->(p:Pathogenesis)
                           MATCH (p)-[:P_LOC]->(l:Location)
                           MATCH (p)-[:P_NAT]->(n:Nature)
                           WHERE l.uid IN $locs AND n.uid IN $nats
                           RETURN d.uid, d.name, d.category, d.std_code, count(DISTINCT p.uid)""",
                  {"locs": sorted(locs), "nats": sorted(nats)})
        drows = []
        for du, dn, dc, dcode, hits in raw_d:
            sc = hits / max(tot_d.get(du, hits), 1)
            if sc < 0.5:
                continue
            atoms = [{"uid": pu, "loc": lu, "loc_name": ln, "nat": nu, "nat_name": nn,
                      "hit": (lu in locs and nu in nats)}
                     for pu, lu, ln, nu, nn in q(conn, """MATCH (d:Disease {uid:$s})-[:D_MANIFESTS]->(p:Pathogenesis)
                                                         MATCH (p)-[:P_LOC]->(l:Location)
                                                         MATCH (p)-[:P_NAT]->(n:Nature)
                                                         RETURN p.uid, l.uid, l.name, n.uid, n.name""", {"s": du})]
            forms = [{"uid": fu, "name": fn, "source": st} for fu, fn, st in
                     q(conn, "MATCH (f:Formula)-[e:IND_D]->(d:Disease {uid:$s}) RETURN f.uid, f.name, e.source_type", {"s": du})]
            drows.append({"uid": du, "name": dn, "category": dc, "std_code": dcode,
                          "hits": hits, "total": tot_d.get(du, hits), "score": round(min(sc, 1.0), 4),
                          "atoms": atoms, "formulas": forms})
        drows.sort(key=lambda r: (-r["score"], -r["hits"]))
        out["diseases"] = drows[:4]

    # ---- 内科病证层（《中医内科学》53 病）：教材归纳的证型没有病机原子，不放进上面那套打分，
    # 单列一段，按"临床表现里点名的症状/舌脉"命中数排序，最多 4 条，不抢经方证的位置。
    if syms or n_ev:
        nk = {}
        if syms:
            for su, cnt_ in q(conn, """MATCH (sy:Syndrome)<-[:EVIDENCE]-(s:Symptom)
                                       WHERE s.uid IN $x AND sy.system = '内科病证'
                                       RETURN sy.uid, count(s)""", {"x": syms}):
                nk.setdefault(su, [0, 0.0, 0])[0] = cnt_
        if pulses:
            for su, w_ in q(conn, """MATCH (sy:Syndrome)-[r:HAS_PULSE]->(p:Pulse)
                                     WHERE p.uid IN $x AND sy.system = '内科病证'
                                     RETURN sy.uid, sum(r.weight)""", {"x": pulses}):
                nk.setdefault(su, [0, 0.0, 0])[1] = float(w_ or 0)
        if tongues:
            for (su,) in q(conn, """MATCH (sy:Syndrome)-[:HAS_TONGUE]->(t:Tongue)
                                    WHERE t.uid IN $x AND sy.system = '内科病证' RETURN DISTINCT sy.uid""", {"x": tongues}):
                nk.setdefault(su, [0, 0.0, 0])[2] = 1
        # 命中率而不是命中数：教材临床表现动辄列十几个症状，光看"命中几个"会让
        # 症状清单最长的证（癌病·热毒炽盛这类）永远排第一。
        n_all = {r[0]: r[1] for r in q(conn, """MATCH (sy:Syndrome)<-[:EVIDENCE]-(:Symptom)
                                            WHERE sy.system = '内科病证'
                                            RETURN sy.uid, count(*) """)}
        shown_names = {x["name"] for x in out["syndromes"]}
        rows_nk = []
        for su, (c_, pw_, tw_) in nk.items():
            if c_ < 2 and not (pw_ or tw_) and c_ < 1:
                continue
            if c_ == 1 and not (pw_ or tw_):
                continue
            base = q(conn, "MATCH (sy:Syndrome {uid:$s}) RETURN sy.name, sy.grp, sy.manifestations, sy.treatment", {"s": su})
            if not base:
                continue
            nm, grp, mani, tre = base[0]
            dys = [{"uid": d[0], "name": d[1]} for d in q(conn, """MATCH (sy:Syndrome {uid:$s})-[:IN_DISEASE]->(d:Disease)
                                            RETURN d.uid, d.name""", {"s": su})]
            forms = [{"uid": fu, "name": fn, "source": st} for fu, fn, st in
                     q(conn, """MATCH (f:Formula)-[e:TREATS]->(sy:Syndrome {uid:$s})
                                RETURN f.uid, f.name, e.source_type LIMIT 4""", {"s": su})]
            if nm in shown_names:      # 经方证里已经报过同名的，不再重复报
                continue
            cov = c_ / max(n_all.get(su, c_), 1)
            if cov < 0.5 and not (pw_ or tw_):     # 教材临床表现动辄十几条，命中率不到一半的多半是噪声
                continue
            sc = 0.55 * cov + 0.25 * min(c_ / 3.0, 1.0) + 0.12 * min(pw_, 1.0) + 0.08 * min(tw_, 1.0)
            rows_nk.append({"uid": su, "name": nm, "group": grp or "", "diseases": dys,
                            "manifestations": mani or "", "treatment": tre or "",
                            "formulas": forms, "hits": c_, "total": n_all.get(su, c_),
                            "pulse_hits": round(pw_, 2),
                            "tongue_hits": tw_, "score": round(min(1.0, sc), 3)})
        rows_nk.sort(key=lambda r: (-r["score"], -r["hits"]))
        out["syndromes_nk"] = rows_nk[:3]

    # 按原文症状命中：一首方命中的症状越多越靠前，最多 12 首，证候里已出过的不重复
    shown = {f["uid"] for r in out["syndromes"] for f in r["formulas"]}
    hit_cnt = {fu: n for fu, n in q(conn, """MATCH (f:Formula)-[:IND_S]->(s:Symptom)
                                              WHERE s.uid IN $x
                                              RETURN f.uid, count(DISTINCT s.uid)""", {"x": syms})}
    # 一首方可能命中多条条文（切句后常见"××汤主之。"这种裸句），取信息量最大的那条：
    # 排除只有方名的裸句，剩下的按正文长度挑最长的（≤300 字，超长的整篇合并条另算）
    def _info(txt, fname):
        t = (txt or "").replace(fname, "")
        for w in ("主之", "主之。", "宜", "与", "可与", "右", "。"):
            t = t.replace(w, "")
        return len(t.strip())
    best = {}
    for fu, fn, cid, bk, txt in q(conn, """MATCH (f:Formula)-[:IND_S]->(s:Symptom)
                                           WHERE s.uid IN $x
                                           MATCH (c:Clause)-[:PRESCRIBES]->(f)
                                           RETURN DISTINCT f.uid, f.name, c.uid, c.book, c.text""", {"x": syms}):
        if fu in shown:
            continue
        info = _info(txt, fn)
        if info < 6:
            continue
        L = len(txt or "")
        cur = best.get(fu)
        score = (1 if L <= 300 else 0, info)
        if cur is None or score > cur["_s"]:
            best[fu] = {"formula_uid": fu, "formula": fn, "clause_uid": cid, "book": bk,
                        "text": txt, "hits": hit_cnt.get(fu, 0), "_s": score}
    # 凭脉：条文里"脉"与"方名"写在同一句 → 也算命中（脉 → 条文 → 方）
    # ① 不依赖 PRESCRIBES 边（切句后的子条常没挂方）；② 必须同句，防"误治 + 若干方"那种长条乱挂。
    if pulses:
        pn = [(pu, (nm or "").replace("脉", "")) for pu, nm in
              q(conn, "MATCH (p:Pulse) WHERE p.uid IN $x RETURN p.uid, p.name", {"x": pulses})]
        fmap = sorted([(fn or "", fu) for fu, fn in q(conn, "MATCH (f:Formula) RETURN f.uid, f.name")],
                      key=lambda x: -len(x[0]))
        prim = dict(q(conn, "MATCH (f:Formula) RETURN f.uid, f.primary_clause_uid"))
        tmp = {}
        for cid, bk, txt in q(conn, """MATCH (c:Clause)-[:MENTIONS_PULSE]->(p:Pulse)
                                       WHERE p.uid IN $x RETURN DISTINCT c.uid, c.book, c.text""",
                              {"x": pulses}):
            txt = txt or ""
            for sent in _sents(txt):
                ip = [i for i, ch in enumerate(sent) if ch == "脉"]
                if not ip:
                    continue
                got = {pu for pu, ch in pn if ch and any(ch[0] in sent[i:i + 6] for i in ip)}
                if not got:
                    continue
                for fn, fu in fmap:
                    if fu in shown or not fn or fn not in sent:
                        continue
                    d = tmp.setdefault((fu, cid), {"fn": fn, "bk": bk, "txt": txt, "L": len(txt),
                                                   "info": _info(txt, fn), "ps": set(), "sent": sent})
                    d["ps"] |= got
                    if len(sent) < len(d["sent"]):
                        d["sent"] = sent
        agg = {}
        for (fu, cid), d in tmp.items():
            # 命中的脉最全 → 这条正是该方的正条 → 信息量大（"脉结代"该出炙甘草汤，而不是同篇别方）
            sco = (len(d["ps"]), 1 if prim.get(fu) == cid else 0, d["info"])
            if fu not in agg or sco > agg[fu][0]:
                agg[fu] = (sco, cid, d)
        # 凭脉只是线索，最多补 6 首，免得把症状命中的方挤下去
        for fu, (sco, cid, d) in sorted(agg.items(), key=lambda kv: kv[1][0], reverse=True)[:6]:
            best[fu] = {"formula_uid": fu, "formula": d["fn"], "clause_uid": cid, "book": d["bk"],
                        "text": d["sent"], "hits": hit_cnt.get(fu, 0), "_s": sco, "via": "脉"}

    # 整篇合并型长条文（P7 解析未逐句切分者）按命中密度算，且要求至少命中 3 个症状，
    # 否则一首方会因为"整篇里什么都提过"排到最前
    def _k(r):
        n = r["hits"]; L = len(r["text"] or "")
        return n * 100.0 / max(L, 30)
    cand = []
    for r in best.values():
        L = len(r["text"] or "")
        if L > 300 and r["hits"] < 3:
            continue
        r["density"] = round(_k(r), 3)
        cand.append(r)
    ranked = sorted(cand, key=lambda r: (-r["density"], -r["hits"]))
    out["clauses"] = [{k: v for k, v in r.items() if k != "_s"} for r in ranked[:12]]
    out["symptom_formulas"] = [{"uid": r["formula_uid"], "name": r["formula"], "hits": r["hits"],
                               "via": r.get("via", "症状")}
                               for r in ranked[:40]]
    if not out["clauses"]:
        for fu, fn, cid, txt, bk in q(conn, """MATCH (f:Formula)-[:IND_S]->(s:Symptom)
                                               WHERE s.uid IN $x
                                               RETURN DISTINCT f.uid, f.name, f.primary_clause_uid,
                                                      f.primary_text, f.category""", {"x": syms}):
            out["clauses"].append({"formula_uid": fu, "formula": fn, "clause_uid": cid,
                                   "book": bk, "text": txt})
    return out


def cmd_ask(args):
    conn = connect(args.db)
    d = ask_data(conn, args.terms, args.min_weight)
    if d["missed"]:
        print(f"  ⚠ 未识别：{'、'.join(d['missed'])}（词典里没有，查不到属正常）")
    if not d["symptoms"] and not d["qualifiers"]:
        print("  没有可用症状，无法查询。")
        return

    print("=" * 66)
    print("症状：" + "、".join(s["name"] for s in d["symptoms"])
          + ("  修饰：" + "、".join(f"{x['dimension']}-{x['value']}" for x in d["qualifiers"])
             if d["qualifiers"] else ""))
    print("病位：" + ("、".join(x["name"] for x in d["loci"]) or "—"))
    print("病性：" + ("、".join(x["name"] for x in d["natures"]) or "—（无可推断病性，改用原文检索）"))
    print("=" * 66)

    if d["syndromes"]:
        print("\n【一】按证候推断（以症测方）")
        for s in d["syndromes"]:
            flag = f"，对立病性 {s['bad']}" if s["bad"] else ""
            print(f"\n  {s['name']}（{s['system']}轨，病机 {s['hits']}/{s['total']}{flag}，契合度 {s['score']:.0%}）")
            if s["formulas"]:
                for f in s["formulas"]:
                    print(f"     · {f['name']}  [{f['source'] or '未标来源'}]")
            else:
                print("     · （该证尚未挂方）")
    else:
        print("\n【一】按证候推断：无可匹配证候（症状/修饰不足以定出病性，下面直接走原文）")

    if d.get("diseases"):
        print("\n【一·B】按病名推断（《病证分类与代码》GB/T 15657）")
        for x in d["diseases"]:
            print(f"\n  {x['name']}（{x['category'] or '—'}，代码 {x['std_code'] or '—'}，病机 {x['hits']}/{x['total']}，契合度 {x['score']:.0%}）")
            if x["formulas"]:
                for f in x["formulas"]:
                    print(f"     · {f['name']}  [{f['source'] or '未标来源'}]")
            else:
                print("     · （该病尚未挂方）")

    print("\n【二】按原文症状命中")
    if not d["clauses"]:
        print("  （无）")
    for c in d["clauses"]:
        print(f"  · {c['formula']}　{c['clause_uid']}")
        if c["text"]:
            print(f"      原文：{c['text']}")


def cmd_graph(args):
    conn = connect(args.db)
    syms, qual, _ = resolve(conn, [args.term])
    locs = {r[0] for r in q(conn, "MATCH (s:Symptom)-[:S_LOC]->(l:Location) WHERE s.uid IN $x RETURN DISTINCT l.uid", {"x": syms})}
    nats = {r[0] for r in q(conn, "MATCH (s:Symptom)-[:S_NAT]->(n:Nature) WHERE s.uid IN $x RETURN DISTINCT n.uid", {"x": syms})}
    nats |= {r[0] for r in q(conn, "MATCH (q:SymptomQualifier)-[:Q_NAT]->(n:Nature) WHERE q.uid IN $x RETURN DISTINCT n.uid", {"x": qual})}

    fids = [r[0] for r in q(conn, "MATCH (f:Formula)-[:IND_S]->(s:Symptom) WHERE s.uid IN $x RETURN DISTINCT f.uid", {"x": syms})]
    if not fids:
        print("该症状下没有方，无法出图。")
        return

    nodes, edges = [], []
    for u, n in q(conn, "MATCH (f:Formula) WHERE f.uid IN $x RETURN f.uid, f.name", {"x": fids}):
        nodes.append({"id": u, "type": "Formula", "name": n})
    for fu, hu, hn, dr in q(conn, """MATCH (f:Formula)-[r:CONTAINS]->(h:Herb)
                                     WHERE f.uid IN $x
                                     RETURN f.uid, h.uid, h.name, r.dosage_raw""", {"x": fids}):
        if not any(n["id"] == hu for n in nodes):
            nodes.append({"id": hu, "type": "Herb", "name": hn})
        edges.append({"source": fu, "target": hu, "type": "CONTAINS", "dosage": dr})

    # 只保留被 >= min_shared 个方共用的药（降噪）
    deg = {}
    for e in edges:
        deg[e["target"]] = deg.get(e["target"], 0) + 1
    keep = {k for k, d in deg.items() if d >= args.min_shared}
    edges = [e for e in edges if e["target"] in keep]
    used = {e["source"] for e in edges} | {e["target"] for e in edges}
    nodes = [n for n in nodes if n["id"] in used]

    out = {"query": args.term, "symptoms": syms, "loci": sorted(locs),
           "natures": sorted(nats), "nodes": nodes, "edges": edges}
    if args.out:
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写出 {args.out}：{len(nodes)} 节点 / {len(edges)} 边")
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_stats(args):
    conn = connect(args.db)
    for label in ["Book","Chapter","Clause","Formula","Herb","Symptom","Alias","Location",
                  "Nature","SymptomQualifier","Syndrome","Pathogenesis","Disease"]:
        n = q(conn, f"MATCH (x:{label}) WHERE x.uid <> 'META' RETURN count(*)")[0][0]
        print(f"  {label:<18}{n}")
    print("\n  关系：")
    for rel in ["CONTAINS","PRESCRIBES","IND_S","TREATS","APPEARS_IN","S_LOC","S_NAT","S_ALIAS","H_ALIAS","F_ALIAS"]:
        n = q(conn, f"MATCH ()-[r:{rel}]->() RETURN count(r)")[0][0]
        print(f"  {rel:<18}{n}")


def cmd_init(args):
    db = Path(args.db)
    if db.exists() and not args.force:
        print(f"数据库已存在：{db}\n如需重建，加 --force（会删除全部数据）")
        return
    if db.exists():
        db.unlink()
    conn = connect(db)
    for stmt in [s.strip() for s in DDL.strip().split(";") if s.strip()]:
        ensure(conn, stmt)
    # 老库补列（Kuzu 支持 ALTER TABLE ... ADD IF NOT EXISTS，幂等）
    for col, typ in [("flavor","STRING"),("nature","STRING"),("meridian","STRING"),("efficacy","STRING"),
                     ("bc_part","STRING"),("bc_seq","INT64"),("indication","STRING"),
                     ("bc_text","STRING"),("bc_source","STRING")]:
        try:
            conn.execute(f"ALTER TABLE Herb ADD IF NOT EXISTS {col} {typ}")
        except Exception as e:
            print(f"  跳过迁移 {col}: {e}")
    print("建表完成")
    seed_ontology(conn)
    cnt = {lb: q(conn, f"MATCH (x:{lb}) WHERE x.uid <> 'META' RETURN count(x)")[0][0]
           for lb in ["Location","Nature","SymptomQualifier","Syndrome","Pathogenesis","Symptom"]}
    qn = q(conn, "MATCH ()-[r:Q_NAT]->() RETURN count(r)")[0][0]
    print("本体层已装入：" + " / ".join(f"{k} {v}" for k, v in cnt.items()) + f" / 修饰→病性映射 {qn}")
    print("\n下一步：python tcm.py import --dir data")


def main():
    ap = argparse.ArgumentParser(description="中医智能查询系统 P0（Kuzu）")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="建表 + 本体种子")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("import", help="从 CSV 导入")
    p.add_argument("--dir", default=str(ROOT / "data"))
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("ask", help="以症测方")
    p.add_argument("terms", nargs="+")
    p.add_argument("--min-weight", type=float, default=0.5, help="病性权重阈值，低于此值不作为辨证依据")
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("graph", help="导出子图 JSON")
    p.add_argument("term")
    p.add_argument("--min-shared", type=int, default=2)
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_graph)

    p = sub.add_parser("stats", help="统计")
    p.set_defaults(func=cmd_stats)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
