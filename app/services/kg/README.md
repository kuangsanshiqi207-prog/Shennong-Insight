# KG 模块（知识图谱）

本目录是知识图谱模块的实现：**三元库（SQLite）为权威存储**，JSON 仅作首次播种与回退。
不依赖 Neo4j，也不依赖 PostgreSQL。

## 文件

| 文件 | 说明 |
|---|---|
| `protocol.py` | 接口定义（原有，未改动） |
| `service.py` | **实现类 `SnapshotKGService`**（业务层，无 SQL） |
| `data/kg.db` | **三元库**（权威存储，已 gitignore） |
| `data/knowledge_graph.json` | 首次播种源 + 初始化失败时的回退快照 |
| `data/vector_corpus_clean.jsonl` | 节点语料 5808 条（语义检索） |
| `data/plant_part_index.json` | 植物 → 候选药材（212 个植物名） |

相关模块：

| 位置 | 角色 |
|---|---|
| `app/repositories/triple.py` | 三元库数据访问层（建表 / CRUD / 审计） |
| `app/repositories/kg.py` | 图谱查询引擎 `KnowledgeGraphRepository`（读库 + 回退 JSON） |
| `app/integration/triplestore.py` | 连接参数（路径 / PRAGMA / 谓词与实体类型） |

详细设计见同目录 [`三元库说明.md`](三元库说明.md)。

## 实现的方法

```python
from app.services.kg.service import get_service

svc = get_service()                      # 进程内单例，图谱只加载一次
card = await svc.get_card("mori-folium") # → dict | None
fs   = await svc.get_formulas("rehmanniae-radix", top_k=5)
hits = await svc.check_taboo(["caryophylliflos", "curcumae-radix"])
```

| 方法 | 行为 |
|---|---|
| `get_card(herb_id)` | 返回 21 字段知识卡；缺失字段置 `null` 并归入 `missing_fields`；无记录返回 `None` |
| `get_formulas(herb_id, top_k)` | 按 `CONTAINS` 边取含该药的方剂，**不按热度**；`top_k < 1` 抛 `ValueError` |
| `check_taboo(herb_ids)` | 只查 `INCOMPATIBLE_WITH` 边，返回 `[{level, rule_text, source}]`；未命中返回 `[]` |

## 实测结果

```
get_card("mori-folium")                 → 桑叶，21 字段，missing_fields=[]
get_card("not-a-herb")                  → None
get_formulas("rehmanniae-radix", 3)     → 3 个方剂
get_formulas(..., top_k=0)              → ValueError: top_k must be positive
check_taboo(["丁香", "郁金"])            → [{level:禁用, rule_text:"不宜与郁金同用", source:药典}]
check_taboo(["单味药"])                  → []
check_taboo(["桑叶", "人参"])            → []
```

## 数据规模

| 节点类型 | 数量 | 关系 | 数量 |
|---|---|---|---|
| herb 药材 | 614 | TREATS | 7008 |
| formula 方剂 | 802 | CONTAINS | 3063 |
| symptom 症状 | 2933 | HAS_EFFICACY | 3042 |
| efficacy 功效 | 1113 | HARVEST_SEASON | 746 |
| plant 植物 | 301 | FROM_PLANT / HAS_PART | 213 / 211 |
| part 部位 | 40 | INCOMPATIBLE_WITH | 127 |
| season 产季 | 5 | SAME_ORIGIN / CONFUSABLE_WITH | 27 / 5 |

数据来源：《中国药典》2020 年版·一部（OCR 提取 + 55 条纠错表）。

## 接入 FastAPI（需另改 main.py，本次未动）

```python
# app/main.py 的 lifespan 里
from app.services.kg.service import get_service
app.state.kg = get_service()

# 新增路由 app/api/routes/user/kg.py
@router.get("/herb/{herb_id}")
async def herb_card(herb_id: str, request: Request):
    card = await request.app.state.kg.get_card(herb_id)
    if card is None:
        raise AppError(...)      # 404
    return ok(data=card)
```

## 与 `app/schemas/herb.py` 的字段差异（需注意）

`HerbRead` 用的是 `latin` / `medicinal_part` / `plant_latin` / `field_sources`，
本模块的卡片用的是 `latin_name` / `part` / `plant` / `missing_fields`。

因为 `RecognizeData.card` 声明为 `dict[str, Any]`，不校验字段，**当前不会报错**。
若要改成严格校验，二选一：

1. 在 `service.py` 里加一个 `to_herb_read(card)` 做字段映射；
2. 修改 `HerbRead` 的字段名（属于其他文件，需协调）。

## 已知数据问题

| 问题 | 影响 |
|---|---|
| 22 个 `herb_id` 含中文（如 `herb-菝葜`） | 不影响功能 |
| 403 味药材无 `FROM_PLANT` 边 | 植物层只覆盖 300 种 |
| `aliases` 仅 7/614 有值 | 别名基本为空 |
| 方剂组成有残缺 | 如银翘散缺"金银花" |

## 运行环境

只依赖 Python 标准库（`json` / `os` / `re` / `sqlite3` / `abc`），
**无需 numpy、无需外部数据库服务、无需联网**。

三元库用的是内置 `sqlite3`，单文件 `data/kg.db`；删掉它即回退纯 JSON，
下次启动会自动从 `knowledge_graph.json` 重新播种。
