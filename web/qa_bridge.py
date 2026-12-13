"""Local web bridge. Conversation scope is supplied per request, never shared."""

import json
import re
from pathlib import Path

from app.core.config import settings
from app.integration.llm import LLMClient
from app.services.context.scope import Scope
from app.services.rag.aliases import AliasIndex
from app.services.rag.coordinator import RetrievalCoordinator, entry_variants
from app.services.rag.generation import evidence as kg_evidence
from app.services.rag.generation import unsafe
from app.services.rag.intent import FIELDS, FORMULA, HERB, classify, requested_fields
from app.services.rag.retrieval import local_retriever
from app.services.rag.router import BOOKS, plan
from app.services.rag.service import GroundedRagService, refusal


def readable_nature(raw):
    match = re.fullmatch(r"([甘苦酸辛咸淡涩微、]+)，((?:微|大|稍)?[平温凉寒热])", raw)
    return f"味{match[1]}，性{match[2]}" if match else f"性味为“{raw}”"


def _raw_text(value):
    if isinstance(value, (list, tuple)):
        return "、".join(str(v).strip() for v in value if v is not None and str(v).strip())
    return str(value or "").strip()


def describe_card(card, fields, base=0):
    """复用 RAG 的真实 KG 归一化（generation.evidence），按结构化版式拼装药材回答。

    版式（模板集中在本函数，药材图谱类回答统一走这里）：
        根据药典图谱记录，<药名>的相关信息如下：
        详细信息参考：
        • <字段>：<内容>[<引用号>]
    引用号由调用方传入的 base 偏移（已有古籍引用数）保证全篇连续编号。
    返回 (fact 多行文本, citation snippet 多行, missing 标签列表, 选中证据记录)。
    """
    records = kg_evidence({"passages": [], "facts": [card]})
    wanted = []
    for key in fields:
        label = FIELDS[key][0]
        if label not in wanted:
            wanted.append(label)
    selected, seen_labels = [], set()
    for record in records:
        label = record["section"].rsplit("·", 1)[-1]
        if label in wanted and label not in seen_labels:
            selected.append(record)
            seen_labels.add(label)
    missing = []
    for key in fields:
        label = FIELDS[key][0]
        if label in seen_labels or label in missing:
            continue
        raw = card.get(key)
        if key == "harvest" and not raw:
            raw = card.get("seasons")
        note = "（包含用量信息，未展示）" if unsafe(_raw_text(raw)) else ""
        missing.append(label + note)
    bullets, evidence_lines = [], []
    for offset, record in enumerate(selected):
        label = record["section"].rsplit("·", 1)[-1]
        value = record["text"].strip().rstrip("。")
        evidence_lines.append(label + " · " + value)
        if label == "性味":
            phrase = readable_nature(value)
        elif label == "归经":
            phrase = "归" + value.removesuffix("经") + "经"
        elif label == "功效":
            phrase = "传统功效包括" + value
        elif label == "主治":
            phrase = "主治条目包括" + value
        elif label == "毒性":
            phrase = "在图谱中的毒性标注为“" + value + "”，该标注不能作为用药安全保证"
        elif label == "鉴别" and len(value) > 160:
            phrase = "鉴别资料较长，可展开参考来源查看图谱原文"
        else:
            phrase = "记载为“" + value + "”"
        bullets.append(f"• {label}：{phrase}[{base + offset + 1}]")
    if not bullets:
        return "", "\n".join(evidence_lines), missing, selected
    intro = f"根据药典图谱记录，{card.get('name', '该药材')}的相关信息如下："
    fact = intro + "\n详细信息参考：\n" + "\n".join(bullets)
    return fact, "\n".join(evidence_lines), missing, selected


def classic_answer(name, sources):
    sentences = []
    nature_seen = False
    for i, source in enumerate(sources, 1):
        quote = source["snippet"]
        book = f"《{source['title']}》"
        if quote.startswith(("【气味】", "味")) and not nature_seen:
            nature_seen = True
            text = quote.removeprefix("【气味】").rstrip("。")
            if len(sources) > 1:
                line = f"就性味而言，{book}记作“{text}”。"
            else:
                line = f"{book}将{name}的性味记为“{text}”。"
        elif "【释名】" in quote:
            text = re.sub(r"^【[^】]+】", "", quote)
            line = f"{book}的{name}篇中有相关称谓，具体指代待核：“{text}”"
        else:
            text = re.sub(r"^【[^】]+】", "", quote)
            line = f"关于{name}，{book}中有这样的记载：“{text}”"
        sentences.append(f"• {line}[{i}]")
    if not sentences:
        return ""
    return f"关于{name}的古籍记载如下：\n详细信息参考：\n" + "\n".join(sentences)


def _with_degraded(result, reasons=()):
    reasons = [r for r in dict.fromkeys([*(result.get("degraded_reasons") or []), *reasons]) if r]
    result["degraded"] = bool(reasons)
    result["degraded_reasons"] = reasons
    if reasons and result.get("reason") == "OK":
        result["reason"] = "DEGRADED"
    return result


class WebQA:
    def __init__(self, kg, herbs):
        # 意图识别：只要已配置模型密钥就启用大模型优先分类（所有网页模式），
        # 无密钥/调用失败时 classify() 回落规则，不阻断本地回答。
        self.intent_client = (
            LLMClient()
            if settings.llm_api_base and settings.llm_api_key and settings.llm_model
            else None
        )
        self.kg = kg
        path = Path(__file__).resolve().parents[1] / "ops/data/regional_names.json"
        self.regional = json.loads(path.read_text(encoding="utf-8-sig"))
        self.herbs = {h["name"]: h for h in herbs}
        self.engine = local_retriever(
            include_pending=settings.rag_mode in ("local", "course-llm")
        )
        self.names = set(self.engine.names)
        self.aliases = AliasIndex(
            r
            for r in self.engine.rows
            if r["license"] in ("公版", "授权")
            or self.engine.include_pending
            and r["license"] == "pending"
        )
        self.coordinator = RetrievalCoordinator(kg, self.engine)

    def _base_degraded_reasons(self):
        reasons = []
        if getattr(self.engine, "vector", None) is None:
            reasons.append("retrieval_bm25")
        if settings.rag_mode == "local":
            reasons.append("rag_local_mode")
        if self.intent_client is None:
            reasons.append("intent_rule_fallback")
        return reasons

    def entries_for(self, name, herb=None):
        """药名 -> 已收录古籍篇名候选（药名变体 + 图谱植物名/别名）。

        图谱药名「女贞子」对应古籍篇名「女贞/女贞实」，精确匹配为空时
        不应误报“请先确认药材和药用部位”而挡住纯古籍查询。
        """
        extra = []
        if herb:
            extra.extend(herb.get("aliases") or ())
            m = re.search(r"植物([㐀-鿿]+?)(?:[A-Za-z]|的|。|$)", herb.get("origin_plant") or herb.get("origin") or "")
            if m:
                extra.append(m.group(1))
        return tuple(c for c in entry_variants(name, extra) if c in self.names)

    def resolve(self, question, previous):
        text = question
        for book in BOOKS:
            text = text.replace(book, "")
        hits = {n for n in self.herbs if len(n) >= 2 and n in text}
        hits.update(
            n
            for n in self.names
            if len(n) >= 2 and (text.startswith(n) or "《" + n + "》" in text)
        )
        hits = {n for n in hits if not any(n != other and n in other for other in hits)}
        if len(hits) > 1:
            return None
        return next(iter(hits), previous)

    async def ask_formula(self, question, formula):
        decision = plan(question, Scope(formula["name"], "formula"))
        if unsafe(question) or decision.reason in (
            "MEDICAL_ADVICE",
            "TABOO_RULES_UNAVAILABLE",
        ):
            return refusal("REFUSE", decision.reason or "MEDICAL_ADVICE")
        name = formula["name"]
        intent = await classify(question, name, formula=True, client=self.intent_client)
        if intent == "medical":
            return refusal("REFUSE", "MEDICAL_ADVICE")
        question = FORMULA.get(intent, "")
        herbs = list(dict.fromkeys(item["name"] for item in formula["herb_list"]))
        source = formula.get("source")
        # 方剂结构化版式（模板集中在本分支）：没有的维度不写，不编造君臣佐使等图谱外信息。
        def _bulleted(label, value):
            return f"• {label}：{str(value).rstrip('。')}[1]"

        if intent in ("indications", "caution"):
            field = "indications" if intent == "indications" else "contraindications"
            value = formula.get(field)
            if not value or unsafe(str(value)):
                result = refusal("KG", "EVIDENCE_NOT_FOUND")
                result["answer"] = f"图谱中暂无可展示的{name}{question}记录。"
                return result
            answer = (
                f"根据药典图谱记录，{name}的{question}如下：\n"
                f"详细信息参考：\n{_bulleted(question, value)}"
            )
            source = (source or "图谱") + " · " + str(value)
        elif re.search("出处|来源|哪本|收录|古籍|古书|记载", question) and source:
            answer = (
                f"{name}在当前图谱中的资料来源是{source}。\n"
                "未在指定古籍范围内另行核实到原文方剂，如需指定书名可注明书名再查。[1]"
            )
        elif (
            re.search("组成|成分|药材|哪些药|什么药|包含|有哪几味|由什么|组方", question) and herbs
        ):
            answer = (
                f"根据药典图谱记录，{name}的经典组成如下：\n"
                f"详细信息参考：\n{_bulleted('组成药材', '、'.join(herbs))}"
            )
        elif intent == "overview" or intent == "unknown" or not question.strip():
            # 总览/泛问降级：拼装已有字段，不再以 FORMULA_SCOPE 整单拒答
            lines = []
            if formula.get("indications") and not unsafe(str(formula["indications"])):
                lines.append(_bulleted("功能与主治", formula["indications"]))
            if herbs:
                lines.append(_bulleted("组成药材", "、".join(herbs)))
            if formula.get("contraindications") and not unsafe(str(formula["contraindications"])):
                lines.append(_bulleted("注意事项", formula["contraindications"]))
            if source:
                lines.append(_bulleted("出处", source))
            if not lines:
                result = refusal("KG", "EVIDENCE_NOT_FOUND")
                result["answer"] = f"图谱中暂无可展示的{name}信息。"
                return result
            answer = (
                f"根据药典图谱记录，{name}的相关信息如下：\n"
                "详细信息参考：\n" + "\n".join(lines)
            )
        else:
            result = refusal("REFUSE", "FORMULA_SCOPE")
            result["answer"] = (
                f"当前选择了{name}。可以询问它的组成、功能与主治、注意事项或出处；如果想问其他药材，请先清除选择。"
            )
            return result
        citation = {
            "source_type": "KG",
            "title": name,
            "section": " · 方剂条目",
            "doc_id": formula["formula_id"],
            "chunk_id": None,
            "snippet": source or "本地知识图谱",
        }
        return _with_degraded({
            "answer": answer if answer.rstrip().endswith("[1]") else answer + "[1]",
            "citations": [citation],
            "route": "KG",
            "evidence_count": 1,
            "reason": "OK",
            "refused": False,
        }, self._base_degraded_reasons())

    def alias_lookup(self, name, herb, question):
        herb = herb or {}
        ancient = any(b in question for b in BOOKS) or re.search(
            "古籍|古称|古代|古书|历代|古人", question
        )
        modern = re.search("药典|现代|图谱", question)
        aliases = list(
            dict.fromkeys(a for a in herb.get("aliases", []) if a and a != name)
        )
        extra = self.regional.get(name)
        if not ancient and aliases:
            title, doc = "中国药典", herb["id"]
            text = f"药典图谱中，{name}的别名有" + "、".join(aliases) + "。"
            snippet = "药材别名字段：" + "、".join(aliases)
        elif (
            not ancient
            and not modern
            and extra
            and extra["species"] in (herb.get("origin_plant") or "")
        ):
            title, doc = extra["source"], extra["url"]
            groups = [
                f"在{area}，" + ("也" if i else "") + "叫" + "、".join(names)
                for i, (area, names) in enumerate(extra["regions"].items())
            ]
            text = f"{name}的别名因地区而异。" + "；".join(groups) + "。"
            snippet = f"{name}（{extra['species']}）地方别名 · {doc}"
        else:
            result = refusal("REFUSE", "EVIDENCE_NOT_FOUND")
            result.update(
                entry=name, answer=f"在当前查询范围内，暂时没有查到{name}可核实的别名。"
            )
            return result
        return _with_degraded({
            "answer": text + "[1]",
            "entry": name,
            "route": "KG",
            "reason": "OK",
            "refused": False,
            "evidence_count": 1,
            "citations": [
                {
                    "title": title,
                    "doc_id": doc,
                    "source_type": "KG",
                    "section": " · " + name,
                    "chunk_id": None,
                    "snippet": snippet,
                }
            ],
        }, self._base_degraded_reasons())

    async def formula_list(self, scope):
        rows = await self.kg.get_formulas(scope.herb_id, top_k=50)
        citations = []
        examples = []
        for row in rows:
            title = row["name"].strip()
            if not re.fullmatch(r"[㐀-鿿（）()、]+", title) or not row.get("source"):
                continue
            citations.append(
                {
                    "source_type": "KG",
                    "title": title,
                    "section": " · 方剂条目",
                    "doc_id": row["formula_id"],
                    "chunk_id": None,
                    "snippet": f"{row['source']}，图谱关联药材：{scope.name}",
                }
            )
            examples.append(f"{title}[{len(citations)}]")
            if len(citations) == 3:
                break
        if not citations:
            result = refusal("KG", "EVIDENCE_NOT_FOUND")
            result.update(
                entry=scope.name,
                answer=f"目前图谱中没有查到可核对的含{scope.name}的方剂。",
            )
            return result
        return _with_degraded({
            "answer": f"药典图谱中含{scope.name}的制剂有{'、'.join(examples)}等。这些是收录示例，不代表适合个人使用。",
            "entry": scope.name,
            "route": "KG",
            "citations": citations,
            "refused": False,
            "reason": "OK",
            "evidence_count": len(citations),
        }, self._base_degraded_reasons())

    async def ask(self, question, previous):
        reverse = re.fullmatch(
            r"(?:请问)?[“「]?([㐀-鿿]{2,8}?)[”」]?(?:是什么药材|是什么药|是哪味药|是谁的别名|是哪种药的别名|指什么|是什么)[？?。]?",
            question,
        )
        if reverse and reverse[1] in self.aliases.reverse and not unsafe(question):
            alias = reverse[1]
            entries = self.aliases.reverse[alias]
            if len(entries) > 1 or alias in self.herbs or alias in self.names:
                result = refusal("REFUSE", "CLARIFY")
                result["answer"] = (
                    f"“{alias}”有多种可能的指代，请确认是否在问{'、'.join(sorted(entries))}的古籍别名。"
                )
                return result
            return self.aliases.answer(next(iter(entries)), (), alias)
        # 两味药都在问题里（如“丁香和郁金配伍禁忌吗”）：直接走 RAG 的真实配伍校验，
        # 不再被 resolve() 的“多命中返回 None”挡成单味药追问。
        if re.search(r"配伍|相克|相反|同服|同用|一起[用吃服]|能不能一起|可以一起", question) and not unsafe(question):
            ordered = sorted(
                (question.index(n), n)
                for n in self.herbs
                if len(n) >= 2 and n in question
            )
            pair_candidates = [n for _, n in ordered]
            # “它和郁金…”：以当前会话药材为第一味
            if "它" in question and previous in self.herbs and pair_candidates:
                pair_candidates = [previous] + [n for n in pair_candidates if n != previous]
            if len(pair_candidates) >= 2:
                first = pair_candidates[0]
                service = GroundedRagService(
                    None, self.coordinator, mode=settings.rag_mode
                )
                result = await service.answer_scope(
                    Scope(first, self.herbs[first]["id"], (first,)), question
                )
                result["entry"] = first
                return result
        name = self.resolve(question, previous)
        # Single-herb label lookup only. Pairwise compatibility stays blocked.
        if name and re.fullmatch(
            r"(?:请问)?(?:它|"
            + re.escape(name)
            + r")?(?:的|有哪些|有什么)?配伍禁忌(?:有哪些|是什么)?[？?]?",
            question,
        ):
            question = "禁忌"
        if not name or name not in self.herbs and name not in self.names:
            result = refusal("REFUSE", "MAPPING_REQUIRED")
            result["answer"] = "请一次指定一味药材，例如“甘草有哪些别名？”"
            return result
        initial = plan(question, Scope(name, "check", (name,)))
        if initial.route == "REFUSE" or unsafe(question):
            return refusal("REFUSE", initial.reason or "MEDICAL_ADVICE")
        intent = await classify(question, name, client=self.intent_client)
        if intent == "medical":
            return refusal("REFUSE", "MEDICAL_ADVICE")
        if intent == "unknown":
            # 非结构化/口语问法落到 unknown 时不再硬拒：降级为总览介绍
            # （图谱结构化字段 + 古籍泛问摘录），有证据就答，没有再如实说明缺口。
            intent = "overview"
        if intent == "overview" and not re.search("古籍|药典|原文|图谱", question):
            # 总览走 HYBRID：图谱性味/功效 + 古籍多方面摘录，避免只答单一字段
            if len(question) < 180:
                question = question + " 药典和古籍记载"
            if "介绍" not in question and len(question) < 190:
                question = question + " 介绍"
        if (
            intent in HERB
            and HERB[intent] not in question
            and intent not in requested_fields(question)
        ):
            question = (
                question + " " + HERB[intent] if len(question) < 190 else question
            )
        herb = self.herbs.get(name)
        entries = self.entries_for(name, herb)
        scope = Scope(name, herb["id"] if herb else None, entries)
        if (
            entries
            and re.search("什么名字|叫什么|别称|生长|长在哪|形态|产地", question)
            and not re.search("药典|现代|图谱", question)
        ):
            scope = Scope(name, entries=entries)
        route = plan(question, scope)
        if (
            intent == "alias"
            and route.route == "VECTOR"
            and not re.search("为什么|由来|含义|来历", question)
        ):
            indexed = self.aliases.answer(name, route.books)
            if indexed:
                return indexed
            if name in self.aliases.forward:
                return self.alias_lookup(name, herb, question)
        if intent == "alias" and route.route in ("KG", "HYBRID", "REFUSE"):
            return self.alias_lookup(name, herb, question)
        if route.route == "REFUSE" or unsafe(question):
            return refusal("REFUSE", route.reason or "MEDICAL_ADVICE")
        if route.formulas:
            if route.route == "HYBRID":
                result = refusal("HYBRID", "EVIDENCE_NOT_FOUND")
                result.update(
                    entry=name,
                    answer="当前方剂查询只覆盖药典图谱，无法核实指定古籍中的方剂。",
                )
                return result
            return await self.formula_list(scope)
        result = None
        if route.route in ("VECTOR", "HYBRID"):
            # The graph snapshot has structured fields, not verified verbatim passages.
            # Keep its source separate from generated classic quotations.
            query = question
            if route.route == "HYBRID":
                query = re.sub(
                    "《?(?:中国)?药典》?|药典|现代|图谱|方剂|成药|哪些方", "", question
                )
            # 泛问（如何记载/区别/对比）保留原问题：由 extract 按方面多句摘录，
            # 不再改写成单一“性味如何记载”（那会把问题理解收窄）。
            service = GroundedRagService(
                None, self.coordinator, mode=settings.rag_mode
            )
            result = await service.answer_scope(
                Scope(name, herb["id"] if herb else None, entries), query
            )
            if result["refused"] and intent == "alias":
                return self.alias_lookup(name, herb, question)
            if result["refused"]:
                result["entry"] = name
                return result
            if settings.rag_mode == "local":
                result["answer"] = classic_answer(name, result["citations"])
        if route.route in ("KG", "HYBRID"):
            card = await self.kg.get_card(scope.herb_id)
            if not card:
                if result and not result.get("refused") and result.get("citations"):
                    # HYBRID 已有部分回答（仅古籍通道）时不因图谱卡片缺失整单拒答
                    result.update(entry=name, route=route.route)
                    return _with_degraded(result, self._base_degraded_reasons() + ["partial_channel_kg"])
                return refusal("KG", "EVIDENCE_NOT_FOUND")
            fields = requested_fields(question)
            if not fields:
                fields = ["nature"] if result else ["nature", "effects"]
            if result is None:
                result = {
                    "answer": "",
                    "citations": [],
                    "refused": False,
                    "reason": "OK",
                    "evidence_count": 0,
                }
            base = len(result["citations"])
            fact, snippet, missing, selected = describe_card(card, fields, base=base)
            if not fact and result and not result.get("refused") and result.get("citations"):
                # 已有 HYBRID 部分回答时，图谱字段缺失只跳过追加，不整单拒答
                result.update(entry=name, route=route.route)
                return _with_degraded(result, self._base_degraded_reasons() + ["kg_fields_unavailable"])
            if not fact:
                unavailable = refusal("KG", "EVIDENCE_NOT_FOUND")
                unavailable.update(
                    entry=name,
                    answer=f"当前图谱没有收录{name}的{'、'.join(missing)}信息，不能据此判断。",
                )
                return unavailable
            for offset, record in enumerate(selected):
                result["citations"].append(
                    {
                        "source_type": "KG",
                        "title": record["title"],
                        "section": record["section"],
                        "doc_id": record["doc_id"],
                        "chunk_id": None,
                        "snippet": snippet if len(selected) == 1 else record["text"],
                    }
                )
            result["answer"] += ("\n\n" if result["answer"] else "") + fact + "。"
            if missing:
                result["answer"] += "\n未能展示的项目有" + "、".join(missing) + "。"
            if set(fields) & {"contraindications", "toxicity", "indications"}:
                result["answer"] += "\n⚠ 温馨提示：以上为药典图谱资料，个人用药请咨询医师或药师。"
            result["evidence_count"] += len(selected)
        result.update(entry=name, route=route.route)
        reasons = self._base_degraded_reasons()
        if settings.rag_mode == "local" and route.route in ("VECTOR", "HYBRID"):
            reasons.append("llm_local_excerpts")
        return _with_degraded(result, reasons)
