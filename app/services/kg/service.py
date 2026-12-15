"""图谱服务实现：三元库（SQLite）为权威存储，JSON 仅作播种与回退。

存储分工：
    app/repositories/triple.py  三元组与实体的读写（建表 / CRUD / 审计）
    app/repositories/kg.py      图谱查询引擎（读库 + 回退 JSON + 语义匹配）
    app/integration/triplestore.py 连接参数（路径 / PRAGMA / 结构约定）
    data/kg.db                  运行时库（权威）
    data/knowledge_graph.json   首次播种源 + 初始化失败时的回退快照
    data/vector_corpus_clean.jsonl  节点语料（全句查询的语义匹配）
    data/plant_part_index.json  植物 → 候选药材

实现 KGService 的三个方法：
    get_card      herb_id → 知识卡片（缺失字段置 null 并归入 missing_fields）
    get_formulas  含该药材的经典方剂 Top-K（按 CONTAINS 边，不按热度）
    check_taboo   组合配伍禁忌（只用 INCOMPATIBLE_WITH 边，不拿方剂注意顶替）

另提供三元库的增删改查（委托 repositories/triple.py）。
"""
from __future__ import annotations

from app.core.config.kg import LIST_PAGE_SIZE, TABOO_MARKERS
from app.core.config.paths import KG_DATA_DIR
from app.integration.triplestore import KGStoreError
from app.repositories.kg import KnowledgeGraphRepository
from .protocol import KGService

_DATA_DIR = str(KG_DATA_DIR)
_TABOO_MARKERS = TABOO_MARKERS


class SnapshotKGService(KGService):
    """本地快照实现。进程内只加载一次，之后只读。"""

    def __init__(self, data_dir: str | None = None) -> None:
        self._repo = KnowledgeGraphRepository(data_dir or _DATA_DIR)

        # 关系边索引（只读）
        self._incompatible: dict[str, set[str]] = {}
        self._incompat_source: dict[tuple[str, str], str] = {}
        self._contains: dict[str, list[str]] = {}
        self._formula_herbs: dict[str, list[str]] = {}
        for edge in self._repo.kg["edges"]:
            rel = edge["relation"]
            if rel == "INCOMPATIBLE_WITH":
                a, b = edge["from"], edge["to"]
                self._incompatible.setdefault(a, set()).add(b)
                self._incompatible.setdefault(b, set()).add(a)
                self._incompat_source[(a, b)] = edge.get("source", "")
                self._incompat_source[(b, a)] = edge.get("source", "")
            elif rel == "CONTAINS":
                self._contains.setdefault(edge["to"], []).append(edge["from"])
                self._formula_herbs.setdefault(edge["from"], []).append(edge["to"])

    # ---------------- 读接口 ----------------
    def resolve_herb(self, name: str, part: str | None = None) -> dict | None:
        """植物名/药材名（或 plant_id）→ ``{"herb_id", "herb", "part"}``；未命中返回 None。

        供识别模块把模型输出的植物名解析成可查卡的 herb_id。
        """
        node, info = self._repo._resolve_herb(name, part)
        if not node:
            return None
        return {"herb_id": node["id"], "herb": node["name"],
                "part": (info or {}).get("part")}

    def list_candidates(self, name: str) -> list[dict]:
        """植物名 / plant_id / 药材名 → 该植物全部入药部位。

        与 :meth:`resolve_herb` 的区别：不猜、不折叠成单个，返回全部候选。
        ``resolve_herb`` 的行为保持不变，识别与 RAG 的既有调用不受影响。
        """
        return self._repo.herbs_of_plant(name)

    async def get_card(self, herb_id: str) -> dict | None:
        herb = self._repo.herb_by_id.get(herb_id)
        if herb is None:
            return None
        return self._repo._herb_card(herb)

    async def get_formulas(self, herb_id: str, top_k: int = 5) -> list[dict]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        if herb_id not in self._repo.herb_by_id:
            return []

        out: list[dict] = []
        seen: set[str] = set()
        for formula_id in self._contains.get(herb_id, []):
            if formula_id in seen:
                continue
            formula = self._repo.formula_by_id.get(formula_id)
            if not formula:
                continue
            seen.add(formula_id)
            out.append({
                "formula_id": formula["id"],
                "name": formula["name"],
                "source": formula.get("source"),
                "indications": formula.get("indications"),
                # 注意：这是"注意"字段，不是禁忌条文；对外展示需区分
                "caution_note": formula.get("contraindications"),
            })
            if len(out) >= top_k:
                break
        return out

    async def check_taboo(self, herb_ids: list[str]) -> list[dict]:
        ids = [x for x in (herb_ids or []) if x]
        if len(ids) < 2:
            return []

        present = set(ids)
        hits: list[dict] = []
        seen: set[tuple[str, str]] = set()

        for a in ids:
            for b in self._incompatible.get(a, ()):
                if b not in present:
                    continue
                key = tuple(sorted((a, b)))
                if key in seen:
                    continue
                seen.add(key)

                herb = self._repo.herb_by_id.get(a) or {}
                rule_text = self._taboo_text(herb)
                if not rule_text:
                    continue
                hits.append({
                    "level": "禁用",
                    "rule_text": rule_text,
                    "source": self._incompat_source.get((a, b), ""),
                })
        return hits

    # ---------------- 内部 ----------------
    @staticmethod
    def _taboo_text(herb: dict) -> str:
        """从禁忌字段里取出"不宜与…同用"这类条文原文。"""
        for line in herb.get("contraindications") or []:
            if any(marker in line for marker in _TABOO_MARKERS):
                return line
        return ""

    # ---------------- 列表（前端药材库 / 方剂页） ----------------
    def list_herbs(self, query: str = "", page: int = 0, size: int = LIST_PAGE_SIZE, tox: str = "") -> dict:
        items = self._repo.kg["nodes"]["herb"]
        if query:
            items = [h for h in items if query in h["name"] or query in (h.get("latin") or "")]
        if tox == "toxic":
            items = [h for h in items if h.get("toxic")]
        elif tox == "safe":
            items = [h for h in items if not h.get("toxic")]
        total = len(items)
        start = max(0, page) * max(1, size)
        return {"total": total, "page": page, "size": size,
                "items": [self._slim_herb(h) for h in items[start:start + size]]}

    def list_formulas(self, query: str = "", page: int = 0, size: int = LIST_PAGE_SIZE) -> dict:
        items = self._repo.kg["nodes"]["formula"]
        if query:
            items = [f for f in items if query in f["name"]]
        total = len(items)
        start = max(0, page) * max(1, size)
        return {"total": total, "page": page, "size": size,
                "items": [self._slim_formula(f) for f in items[start:start + size]]}

    def get_formula(self, formula_id: str) -> dict | None:
        formula = self._repo.formula_by_id.get(formula_id)
        if formula is None:
            return None
        herb_ids = self._formula_herbs.get(formula_id, [])
        return {
            "formula_id": formula["id"],
            "name": formula["name"],
            "source": formula.get("source"),
            "indications": formula.get("indications"),
            "contraindications": formula.get("contraindications"),
            "has_taboo": bool(formula.get("contraindications")),
            "herb_count": len(herb_ids),
            "herb_list": [
                {"herb_id": hid,
                 "name": self._repo.herb_by_id[hid]["name"],
                 "part": self._repo.herb_by_id[hid].get("part")}
                for hid in herb_ids if hid in self._repo.herb_by_id
            ],
        }

    def _slim_herb(self, herb: dict) -> dict:
        return {
            "herb_id": herb["id"],
            "name": herb["name"],
            "latin_name": herb.get("latin"),
            "part": herb.get("part"),
            "toxic": bool(herb.get("toxic")),
            "toxicity": herb.get("toxicity"),
            "effects": herb.get("efficacy") or [],
            "image": self._repo._image_url(herb),
        }

    def _slim_formula(self, formula: dict) -> dict:
        herbs = [self._repo.herb_by_id[x]["name"]
                 for x in self._formula_herbs.get(formula["id"], [])
                 if x in self._repo.herb_by_id]
        return {
            "formula_id": formula["id"],
            "name": formula["name"],
            "composition": herbs,
            "has_taboo": bool(formula.get("contraindications")),
            "contraindications": formula.get("contraindications"),
        }

    # ---------------- 三元库读写 ----------------
    @property
    def store(self):
        """三元库仓储（app/repositories/triple.py）；初始化失败时为 None。"""
        return self._repo.store

    def _require_store(self):
        if self._repo.store is None:
            raise KGStoreError("三元库不可用（kg.db 初始化失败，已回退 JSON）")
        return self._repo.store

    def reload(self) -> None:
        """写操作后刷新内存索引。"""
        self._repo.reload()

    def stats(self) -> dict:
        st = self._require_store()
        data = st.stats()
        data["backend"] = "sqlite" if self._repo.store is not None else "json"
        return data

    def list_triples(self, **kw) -> dict:
        return self._require_store().list_triples(**kw)

    def list_nodes(self, **kw) -> dict:
        return self._require_store().list_nodes(**kw)

    def get_node(self, node_id: str) -> dict | None:
        return self._require_store().get_node(node_id)

    def neighbors(self, node_id: str) -> dict:
        return self._require_store().neighbors(node_id)

    def changelog(self, **kw) -> dict:
        return self._require_store().changelog(**kw)

    def add_triple(self, subject: str, predicate: str, object_: str,
                   source: str = "", props: dict | None = None, actor: str = "") -> dict:
        st = self._require_store()
        row = st.add_triple(subject, predicate, object_, source, props, actor)
        self.reload()
        return row

    def update_triple(self, triple_id: int, **kw) -> dict:
        st = self._require_store()
        row = st.update_triple(triple_id, **kw)
        self.reload()
        return row

    def delete_triple(self, triple_id: int, actor: str = "") -> bool:
        st = self._require_store()
        ok = st.delete_triple(triple_id, actor)
        if ok:
            self.reload()
        return ok

    def update_node(self, node_id: str, **kw) -> dict:
        st = self._require_store()
        row = st.update_node(node_id, **kw)
        self.reload()
        return row

    def export_graph(self) -> dict:
        """导出成与原 JSON 同构的字典（用于备份/校验）。"""
        return self._repo.kg


_service: SnapshotKGService | None = None


def get_service() -> SnapshotKGService:
    """进程内单例（图谱只加载一次）。"""
    global _service
    if _service is None:
        _service = SnapshotKGService()
    return _service
