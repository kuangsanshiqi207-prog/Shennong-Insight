"""知识图谱三元库（SQLite）的接入与结构约定。

连接参数（路径 / 超时 / PRAGMA）与结构约定（谓词、节点类型、可编辑字段）集中在这里；
数据访问层在 app/repositories/triple.py，业务编排在 app/services/kg。
"""
from __future__ import annotations

from .paths import KG_DB_PATH

# ---- 连接参数 ----

#: 默认库路径：app/services/kg/data/kg.db（可用 SN_KG_DB 覆盖）
DEFAULT_DB_PATH = str(KG_DB_PATH)

#: 忙等待超时（秒）：写锁竞争时最多等这么久（可用 SN_KG_TIMEOUT 覆盖）
DEFAULT_TIMEOUT = 15.0

#: 连接建立后立即执行的 PRAGMA
#: - journal_mode=WAL：读写并发，写不阻塞读
#: - foreign_keys=ON：为将来的外键约束预留
#: - synchronous=NORMAL：WAL 下的推荐值，兼顾安全与速度
PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA synchronous=NORMAL",
)

# ---- 结构约定 ----

#: 允许的谓词（三元组的 predicate 取值域）
PREDICATES = (
    "TREATS",              # 药材/方剂 -> 症状
    "HAS_EFFICACY",        # 药材/方剂 -> 功效
    "CONTAINS",            # 方剂 -> 药材
    "FROM_PLANT",          # 药材 -> 植物
    "HAS_PART",            # 药材 -> 部位
    "HARVEST_SEASON",      # 药材 -> 产季
    "INCOMPATIBLE_WITH",   # 药材 -> 药材（十八反/十九畏）
    "SAME_ORIGIN",         # 药材 -> 药材（同源）
    "CONFUSABLE_WITH",     # 药材 -> 药材（易混）
)

#: 谓词 -> 中文关系名（图谱管理 / 图谱可视化展示用，统一措辞）
PREDICATE_LABELS = {
    "TREATS": "治疗",
    "HAS_EFFICACY": "功效",
    "CONTAINS": "含有",
    "FROM_PLANT": "基原",
    "HAS_PART": "部位",
    "HARVEST_SEASON": "采收季",
    "INCOMPATIBLE_WITH": "配伍禁忌",
    "SAME_ORIGIN": "同源",
    "CONFUSABLE_WITH": "易混",
}

#: 实体类型（节点的 type 取值域）
NODE_TYPES = ("herb", "formula", "symptom", "efficacy", "plant", "part", "season")

#: 节点属性里允许被编辑的字段（防止误改 id / type）
EDITABLE_ATTRS = (
    "name", "latin", "aliases", "part", "plant_latin", "toxic", "toxicity",
    "origin_plant", "nature", "meridians", "efficacy", "indications",
    "dosage", "processing", "storage", "identification", "contraindications",
    "usage", "harvest", "source", "no", "name_zh", "name_latin", "tier",
)

# ---- 图谱查询阈值 / 词表 ----

#: 药典原文里表示"配伍禁忌"的措辞，用于从禁忌字段中定位条文
TABOO_MARKERS = ("不宜与", "忌与", "反", "畏")

#: 全句查询的 bigram 相似度弱匹配阈值
WEAK_MATCH_THRESHOLD = 0.12

#: 列表接口（药材库 / 方剂页）默认每页条数
LIST_PAGE_SIZE = 24

#: 孕妇禁忌关键词（用于安全校验）
PREGNANCY_KEYS = ["孕妇禁用", "孕妇忌服", "孕妇忌用", "孕妇慎用", "妊娠", "孕妇"]
