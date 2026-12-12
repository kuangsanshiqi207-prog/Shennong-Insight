"""图谱服务接口。

实现类在 service.py；Neo4j 客户端在 integration/neo4j.py。
禁忌条文只从 graph_edge 的 props.rule_text 取，不得用 formula.caution_note 顶替。
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class KGService(ABC):
    """药材知识查询、方剂推荐、配伍禁忌校验。"""

    @abstractmethod
    async def get_card(self, herb_id: str) -> dict | None:
        """herb_id → 知识卡片；无记录返回 None（不编造内容）。

        缺失字段用 null 表达，并归入 missing_fields，不得跨药材借用。
        """

    @abstractmethod
    async def get_formulas(self, herb_id: str, top_k: int = 5) -> list[dict]:
        """含该药材的经典方剂 Top-K，按关联规则排序，不按热度。"""

    @abstractmethod
    async def check_taboo(self, herb_ids: list[str]) -> list[dict]:
        """组合禁忌校验；命中返回 [{level, rule_text, source}]，未命中返回 []。"""
