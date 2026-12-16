"""中医药知识图谱查询引擎
================================

存储（分层见 app/services/kg/三元库说明.md）：
  - kg.db                     三元库，权威存储（仓储实现于 app/repositories/triple.py）
  - knowledge_graph.json      首次播种源；三元库初始化失败时作为回退快照
  - vector_corpus_clean.jsonl 节点语料：5808 条（全句查询的语义匹配）
  - plant_part_index.json     植物 → 候选药材（含部位）

提供两个对外接口：
  1. query_by_sentence(text)           —— 全句输入，检索关联信息
  2. query_by_herb_part(name, part)    —— 药材/植物 + 部位，检索关联信息

设计原则：
  - 只返回图谱中确实存在的数据；缺失字段返回 None/空数组并写入 missing_fields
  - 禁忌由规则/字段判定，不由生成式模型补充
  - 语义匹配当前用「实体名直命中 + 字符 bigram 相似度」代理，可替换为真实向量检索
"""
import json
import os
import re

from app.core.config.kg import PREGNANCY_KEYS, WEAK_MATCH_THRESHOLD
from app.core.config.paths import HERB_IMAGE_PREFIX, KG_DATA_DIR
from app.integration.sqlite import Error


def _bigrams(s):
    s = re.sub(r"\s+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _jaccard(a, b):
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


def _latin_names(text):
    """Botanical Latin binomials from an origin sentence, without author tokens."""
    names = set()
    for match in re.finditer(r"(?<![A-Za-z])[A-Z][a-zA-Z]*(?:\s+[a-zA-Z]+){1,5}", text or ""):
        tokens = [t for t in match.group(0).split()
                  if t not in {"Mill", "L", "Thunb", "Nakai", "Fort", "Willd"}]
        if len(tokens) >= 2:
            names.add(" ".join(tokens).lower())
    return names


def _botanical_names(origin):
    """Chinese and Latin botanical names stated in a pharmacopoeia origin sentence."""
    text = origin or ""
    names = set()
    for match in re.finditer(r"植物([\u4e00-\u9fff]{2,12})", text):
        names.add(match.group(1))
    names.update(_latin_names(text))
    return names


class KnowledgeGraphRepository:
    """中医药知识图谱查询服务。"""

    def __init__(self, data_dir=None):
        if data_dir is None:
            data_dir = str(KG_DATA_DIR)
        self.data_dir = data_dir

        # 三元库优先；只在"库为空"或"库不可用"时才读 JSON 快照，
        # 正常启动不再重复加载 4.4 MB 的图谱文件。
        self.store = None
        self.kg = None
        try:
            from app.repositories.triple import TripleRepository

            repository = TripleRepository()
            if repository.is_empty():
                repository.import_graph(self._load_json(data_dir), replace=True)
            self.kg = repository.load_graph()
            self.store = repository
        except (OSError, ValueError, KeyError, ImportError, Error):
            self.store = None
            self.kg = self._load_json(data_dir)

        self.corpus = []
        corpus_path = os.path.join(data_dir, "vector_corpus_clean.jsonl")
        if os.path.exists(corpus_path):
            with open(corpus_path, encoding="utf-8") as f:
                self.corpus = [json.loads(l) for l in f if l.strip()]

        self.plant_index = {}
        pi_path = os.path.join(data_dir, "plant_part_index.json")
        if os.path.exists(pi_path):
            with open(pi_path, encoding="utf-8") as f:
                self.plant_index = json.load(f)

        # 植物 → 图片文件名（{plant_id: "001.jpg"}）
        # 只收录植物与图片对照表里确实存在的项，缺失的植物不在表内，卡片自然留空
        self.plant_image = {}
        image_path = os.path.join(data_dir, "herb_images.json")
        if os.path.exists(image_path):
            with open(image_path, encoding="utf-8") as f:
                self.plant_image = json.load(f)

        self._build_indexes()

    @staticmethod
    def _load_json(data_dir):
        with open(os.path.join(data_dir, "knowledge_graph.json"), encoding="utf-8") as f:
            return json.load(f)

    def reload(self):
        """从三元库重新加载并重建内存索引（写操作后调用）。"""
        if self.store is None:
            return
        self.kg = self.store.load_graph()
        self._build_indexes()

    # ---------------- 索引 ----------------
    def _build_indexes(self):
        nodes = self.kg["nodes"]
        self.herb_by_id = {n["id"]: n for n in nodes["herb"]}
        self.herb_by_name = {n["name"]: n for n in nodes["herb"]}
        self.formula_by_id = {n["id"]: n for n in nodes["formula"]}
        self.formula_by_name = {n["name"]: n for n in nodes["formula"]}
        self.sym_by_id = {n["id"]: n for n in nodes["symptom"]}
        self.sym_by_name = {n["name"]: n for n in nodes["symptom"]}
        self.eff_by_id = {n["id"]: n for n in nodes["efficacy"]}
        self.plant_by_id = {n["id"]: n for n in nodes.get("plant", [])}
        self.part_by_id = {n["id"]: n for n in nodes.get("part", [])}
        self.season_by_id = {n["id"]: n for n in nodes.get("season", [])}
        self.plant_by_name = {n.get("name_zh"): n for n in nodes.get("plant", []) if n.get("name_zh")}

        # 邻接表
        self.out = {}   # (relation) -> from -> [to]
        self.inn = {}   # (relation) -> to -> [from]
        for e in self.kg["edges"]:
            rel, frm, to = e["relation"], e["from"], e["to"]
            self.out.setdefault(rel, {}).setdefault(frm, []).append(to)
            self.inn.setdefault(rel, {}).setdefault(to, []).append(frm)

        # 植物 → 该植物入药的全部药材（反向 FROM_PLANT，保持图谱边顺序）
        self.plant_to_herbs = {}
        for herb_id, plant_ids in self.out.get("FROM_PLANT", {}).items():
            if herb_id not in self.herb_by_id:
                continue
            for plant_id in plant_ids:
                self.plant_to_herbs.setdefault(plant_id, []).append(herb_id)

    # ---------------- 工具 ----------------
    def _formulas_containing(self, herb_id):
        return [self.formula_by_id[f] for f in self.inn.get("CONTAINS", {}).get(herb_id, []) if f in self.formula_by_id]

    def _symptoms_of(self, node_id):
        return [self.sym_by_id[s] for s in self.out.get("TREATS", {}).get(node_id, []) if s in self.sym_by_id]

    def _formulas_treating(self, sym_id):
        return [self.formula_by_id[f] for f in self.inn.get("TREATS", {}).get(sym_id, []) if f in self.formula_by_id]

    def _herbs_of(self, formula_id):
        return [self.herb_by_id[h] for h in self.out.get("CONTAINS", {}).get(formula_id, []) if h in self.herb_by_id]

    def _herb_card(self, h):
        card = {
            "herb_id": h["id"],
            "name": h["name"],
            "latin_name": h.get("latin"),
            "plant": None,
            "part": h.get("part"),
            "aliases": h.get("aliases") or [],
            "toxic": h.get("toxic"),
            "toxicity": h.get("toxicity"),
            "origin": h.get("origin_plant"),
            "nature": h.get("nature"),
            "meridian": h.get("meridians") or [],
            "effects": h.get("efficacy") or [],
            "indications": h.get("indications") or [],
            "processing": h.get("processing"),
            "storage": h.get("storage"),
            "identification": h.get("identification"),
            "harvest": h.get("harvest"),
            "seasons": [self.season_by_id[s]["name"] for s in self.out.get("HARVEST_SEASON", {}).get(h["id"], [])
                        if s in self.season_by_id],
            "contraindications": h.get("contraindications") or [],
            "source": h.get("source"),
            "image": self._image_url(h),
        }
        plants = self.out.get("FROM_PLANT", {}).get(h["id"], [])
        if plants:
            p = self.plant_by_id.get(plants[0])
            card["plant"] = p["name_zh"] if p else None
        # 同一植物的其它入药部位：识别只给植物名时，前端据此展示全部候补药材
        card["plant_herbs"] = [
            {**item, "current": item["herb_id"] == h["id"]}
            for item in self.herbs_of_plant(plants[0] if plants else None)
        ]
        card["missing_fields"] = [k for k in ("origin", "nature", "meridian", "effects",
                                               "indications", "processing",
                                               "storage", "identification")
                                  if not card.get(k)]
        return card

    def herbs_of_plant(self, name):
        """植物名 / plant_id / 药材名 → 该植物入药的全部部位。

        返回 ``[{"herb_id","herb","part"}]``，按图谱 FROM_PLANT 边顺序；
        植物只对应一味药时返回单元素列表，无对应植物时返回空列表。
        """
        if not name:
            return []
        plant_id = None
        if name in self.plant_by_id:
            plant_id = name
        elif name in self.plant_by_name:
            plant_id = self.plant_by_name[name]["id"]
        elif name in self.herb_by_name:
            # 传入的是药材名 → 反查它所属的植物
            own = self.out.get("FROM_PLANT", {}).get(self.herb_by_name[name]["id"], [])
            plant_id = own[0] if own else None
        elif name in self.herb_by_id:
            own = self.out.get("FROM_PLANT", {}).get(name, [])
            plant_id = own[0] if own else None
        if not plant_id:
            return []
        out = []
        for herb_id in self.plant_to_herbs.get(plant_id, []):
            h = self.herb_by_id.get(herb_id)
            if h:
                out.append({"herb_id": h["id"], "herb": h["name"], "part": h.get("part")})
        return out

    def _image_url(self, h):
        """药材图片地址；对照表里没有对应植物时返回 None（前端留空）。"""
        for plant_id in self.out.get("FROM_PLANT", {}).get(h["id"], []):
            filename = self.plant_image.get(plant_id)
            if filename:
                return HERB_IMAGE_PREFIX + filename
        return None

    def _formula_card(self, f):
        return {
            "formula_id": f["id"],
            "name": f["name"],
            "composition": [h["name"] for h in self._herbs_of(f["id"])],
            "source": f.get("source"),
            "indications": f.get("indications"),
            "contraindications": f.get("contraindications"),
            "has_taboo": bool(f.get("contraindications")),
        }

    def _resolve_herb(self, name, part=None):
        """按名称/部位解析药材，返回 (herb_node, resolved_info)。

        支持的输入：
          1. 药材 id（拉丁 slug，如 mori-folium / ginseng-radix-et-rhizoma）
          2. 植物 id（plant 节点 id，如 smilax-china-l）
          3. 植物中文名（如 桑）+ 部位
          4. 药材中文名（如 桑叶）
        """
        # 0) 直接是药材 id
        if name in self.herb_by_id:
            h = self.herb_by_id[name]
            return h, {"herb": h["name"], "part": h.get("part")}
        # 0b) 是植物 id → 转中文名继续
        if name in self.plant_by_id:
            p = self.plant_by_id[name]
            name = p.get("name_zh") or name
        # 1) 植物名 + 部位
        if name in self.plant_index:
            cands = self.plant_index[name]
            if part:
                for c in cands:
                    if c.get("part") and (part in c["part"] or c["part"] in part):
                        node = self.herb_by_name.get(c["herb"])
                        if node:
                            return node, {"herb": c["herb"], "part": c.get("part")}
            if len(cands) == 1:
                node = self.herb_by_name.get(cands[0]["herb"])
                if node:
                    return node, {"herb": cands[0]["herb"], "part": cands[0].get("part")}
            # 多个候选且部位未匹配 → 返回第一个
            node = self.herb_by_name.get(cands[0]["herb"])
            if node:
                return node, {"herb": cands[0]["herb"], "part": cands[0].get("part")}
        # 2) 直接是药材名
        if name in self.herb_by_name:
            return self.herb_by_name[name], {"herb": name, "part": self.herb_by_name[name].get("part")}
        # 3) 别名/模糊未实现 → None
        return None, None

    def _safety(self, contra_list, user_profile, text):
        warns = []
        pregnant = bool((user_profile or {}).get("pregnant")) or ("孕妇" in text) or ("怀孕" in text) or ("妊娠" in text)
        if not pregnant:
            return warns
        for c in (contra_list or []):
            if any(k in c for k in PREGNANCY_KEYS):
                level = "禁用" if any(k in c for k in ("禁用", "忌服", "忌用")) else "慎用"
                warns.append({"type": "contraindication", "level": level,
                              "text": c, "source": "《中国药典》2020年版·一部"})
        return warns

    # ---------------- 接口 1：全句查询 ----------------
    def query_by_sentence(self, text, top_k=5, user_profile=None):
        """
        全句输入，检索关联信息。

        参数:
            text: str 用户输入句子，如 "我是孕妇，我能吃六味地黄丸吗"
            top_k: int 关联方剂/药材返回条数
            user_profile: dict 可选，如 {"pregnant": True}

        返回: dict
            {
              "query": str,
              "matched": {"node_id","node_type","name","score","match_type"},
              "herb_card": dict|None,
              "formula_card": dict|None,
              "related": {"formulas":[], "herbs":[], "symptoms":[]},
              "warnings": [{"type","level","text","source"}],
              "safety": "ok"|"warn"|"exclude",
              "note": str
            }
        """
        text = (text or "").strip()
        if not text:
            return {"query": text, "matched": {"node_id": None, "node_type": None,
                    "name": None, "score": 0.0, "match_type": "none"},
                    "herb_card": None, "formula_card": None,
                    "related": {"formulas": [], "herbs": [], "symptoms": []},
                    "warnings": [], "safety": "ok", "note": "空输入"}

        # 1) 实体匹配：先找被句子包含的最长实体名
        best = None
        for r in self.corpus:
            nm = r.get("name") or ""
            if nm and len(nm) >= 2 and nm in text and (
                best is None or len(nm) > len(best["name"])
            ):
                best = r
        match_type = "strong"
        if best is None:
            # 2) 退化为 bigram 相似度；语料为空则直接判未命中，避免 scored[0] 越界
            if not self.corpus:
                return {"query": text, "matched": {"node_id": None, "node_type": None,
                        "name": None, "score": 0.0, "match_type": "none"},
                        "herb_card": None, "formula_card": None,
                        "related": {"formulas": [], "herbs": [], "symptoms": []},
                        "warnings": [], "safety": "ok", "note": "未在图谱中找到相关实体"}
            scored = [(r, _jaccard(text, r.get("text", ""))) for r in self.corpus]
            scored.sort(key=lambda x: -x[1])
            best, score = scored[0]
            match_type = "weak" if score >= WEAK_MATCH_THRESHOLD else "none"
            if match_type == "none":
                return {"query": text, "matched": {"node_id": None, "node_type": None,
                        "name": None, "score": round(score, 4), "match_type": "none"},
                        "herb_card": None, "formula_card": None,
                        "related": {"formulas": [], "herbs": [], "symptoms": []},
                        "warnings": [], "safety": "ok", "note": "未在图谱中找到相关实体"}

        node_type = best["node_type"]
        node = (self.herb_by_id.get(best["node_id"]) or self.formula_by_id.get(best["node_id"])
                or self.sym_by_id.get(best["node_id"]) or self.eff_by_id.get(best["node_id"]) or {})

        herb_card = None
        formula_card = None
        related = {"formulas": [], "herbs": [], "symptoms": []}

        if node_type == "herb":
            herb_card = self._herb_card(node)
            related["formulas"] = [{"formula_id": f["id"], "name": f["name"],
                                    "indications": f.get("indications")}
                                   for f in self._formulas_containing(node["id"])[:top_k]]
            related["symptoms"] = [{"symptom_id": s["id"], "name": s["name"]}
                                   for s in self._symptoms_of(node["id"])[:top_k]]
        elif node_type == "formula":
            formula_card = self._formula_card(node)
            related["symptoms"] = [{"symptom_id": s["id"], "name": s["name"]}
                                   for s in self._symptoms_of(node["id"])[:top_k]]
        elif node_type == "symptom":
            related["formulas"] = [{"formula_id": f["id"], "name": f["name"],
                                    "indications": f.get("indications")}
                                   for f in self._formulas_treating(node["id"])[:top_k]]
            related["herbs"] = [{"herb_id": hid, "name": self.herb_by_id[hid]["name"]}
                                for hid in self.inn.get("TREATS", {}).get(node["id"], [])
                                if hid in self.herb_by_id][:top_k]
        elif node_type == "efficacy":
            related["herbs"] = [{"herb_id": hid, "name": self.herb_by_id[hid]["name"]}
                                for hid in self.inn.get("HAS_EFFICACY", {}).get(node["id"], [])
                                if hid in self.herb_by_id][:top_k]
            related["formulas"] = [{"formula_id": fid, "name": self.formula_by_id[fid]["name"]}
                                   for fid in self.inn.get("HAS_EFFICACY", {}).get(node["id"], [])
                                   if fid in self.formula_by_id][:top_k]

        # 3) 安全校验
        widgets = []
        if node_type == "formula" or node_type == "herb":
            widgets = self._safety(node.get("contraindications"), user_profile, text)

        if widgets:
            safety = "exclude" if any(w["level"] == "禁用" for w in widgets) else "warn"
            note = "命中禁忌，建议更换或咨询医师"
        else:
            safety = "ok"
            pregnant = bool((user_profile or {}).get("pregnant")) or ("孕妇" in text) or ("怀孕" in text) or ("妊娠" in text)
            if pregnant:
                if node_type in ("formula", "herb") and not node.get("contraindications"):
                    kind = "该方" if node_type == "formula" else "该药"
                    note = f"药典未标注{kind}禁忌，建议咨询医师"
                else:
                    note = "未命中孕妇相关禁忌"
            else:
                note = ""

        return {
            "query": text,
            "matched": {"node_id": best["node_id"], "node_type": node_type,
                        "name": best["name"], "score": 1.0 if match_type == "strong" else round(score, 4),
                        "match_type": match_type},
            "herb_card": herb_card,
            "formula_card": formula_card,
            "related": related,
            "warnings": widgets,
            "safety": safety,
            "note": note,
        }

    # ---------------- 接口 2：药材/植物 + 部位 ----------------
    def query_by_herb_part(self, name, part=None, top_k=5):
        """
        药材/植物名 + 部位，检索关联信息。

        参数:
            name: str 药材名或植物名，如 "桑叶"（药材）或 "桑"（植物）
            part: str 可选部位，如 "叶"；当 name 是植物名时用于消歧
            top_k: int 关联方剂返回条数

        返回: dict
            {
              "input": {"name","part"},
              "resolved": {"herb_id","herb","plant","part"} | None,
              "herb_card": dict|None,
              "formulas": [],
              "contraindications": [],
              "warnings": [],
              "error": "NOT_FOUND"|None
            }
        """
        node, info = self._resolve_herb(name, part)
        if not node:
            return {"input": {"name": name, "part": part}, "resolved": None,
                    "herb_card": None, "formulas": [], "contraindications": [],
                    "warnings": [], "error": "NOT_FOUND"}

        card = self._herb_card(node)
        formulas = [{"formula_id": f["id"], "name": f["name"],
                     "indications": f.get("indications")}
                    for f in self._formulas_containing(node["id"])[:top_k]]
        contra = node.get("contraindications") or []
        warnings = self._safety(contra, None, "")

        plants = self.out.get("FROM_PLANT", {}).get(node["id"], [])
        plant_name = None
        if plants:
            p = self.plant_by_id.get(plants[0])
            plant_name = p["name_zh"] if p else None

        return {
            "input": {"name": name, "part": part},
            "resolved": {"herb_id": node["id"], "herb": node["name"],
                         "plant": plant_name, "part": info.get("part")},
            "herb_card": card,
            "formulas": formulas,
            "contraindications": contra,
            "warnings": warnings,
            "error": None,
        }
