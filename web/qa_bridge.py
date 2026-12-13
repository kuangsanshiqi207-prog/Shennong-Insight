"""Local web bridge. Conversation scope is supplied per request, never shared."""

import re

from app.core.config import settings
from app.integration.llm import LLMClient
from app.services.context.scope import Scope
from app.services.rag.coordinator import RetrievalCoordinator
from app.services.rag.generation import unsafe
from app.services.rag.intent import FORMULA, HERB, classify
from app.services.rag.retrieval import local_retriever
from app.services.rag.router import BOOKS, plan
from app.services.rag.service import GroundedRagService, refusal


def readable_nature(raw):
    match = re.fullmatch(r"([甘苦酸辛咸淡涩微、]+)，((?:微|大|稍)?[平温凉寒热])", raw)
    return f"味{match[1]}，性{match[2]}" if match else f"性味为“{raw}”"


def classic_answer(name, sources):
    sentences = []
    for i, source in enumerate(sources, 1):
        quote = source["snippet"]
        book = f"《{source['title']}》"
        aliases = []
        if "【释名】" in quote:
            names = re.sub("（[^（）]*）", "", quote.split("【释名】", 1)[1])
            aliases = [
                n
                for n in names.rstrip("。").split("、")
                if re.fullmatch("[㐀-鿿]{2,6}", n)
            ]
        elif "一名" in quote:
            aliases = re.findall("一名([㐀-鿿]{2,6})(?=[，。、（])", quote)
        if aliases:
            examples = "、".join(dict.fromkeys(aliases[:5]))
            line = f"{book}记载，{name}又叫{examples}。"
        elif quote.startswith(("【气味】", "味")):
            text = quote.removeprefix("【气味】").rstrip("。")
            line = f"{book}将{name}的性味记为“{text}”。"
            if len(sources) > 1:
                line = (
                    f"就性味而言，{book}记作" if i == 1 else f"{book}则记作"
                ) + f"“{text}”。"
        else:
            text = re.sub(r"^【[^】]+】", "", quote)
            line = f"关于{name}，{book}中有这样的记载：“{text}”"
        sentences.append(f"{line}[{i}]")
    return "".join(sentences)


class WebQA:
    def __init__(self, kg, herbs):
        self.intent_client = (
            LLMClient()
            if settings.rag_mode == "course-llm" and settings.llm_api_key
            else None
        )
        self.kg = kg
        self.herbs = {h["name"]: h for h in herbs}
        self.engine = local_retriever(
            include_pending=settings.rag_mode in ("local", "course-llm")
        )
        self.names = set(self.engine.names)
        self.coordinator = RetrievalCoordinator(None, self.engine)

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
        if re.search("出处|来源|哪本|收录", question) and source:
            answer = f"{name}的资料来源是{source}。"
        elif (
            re.search("组成|成分|药材|哪些药|什么药|包含|有哪几味", question) and herbs
        ):
            answer = f"图谱中与{name}关联的药材有" + "、".join(herbs) + "。"
        else:
            result = refusal("REFUSE", "FORMULA_SCOPE")
            result["answer"] = (
                f"当前选择了{name}。可以询问它的组成或出处；如果想问其他药材，请先清除选择。"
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
        return {
            "answer": answer + "[1]",
            "citations": [citation],
            "route": "KG",
            "evidence_count": 1,
            "reason": "OK",
            "refused": False,
        }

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
        return {
            "answer": f"药典图谱中含{scope.name}的制剂有{'、'.join(examples)}等。这些是收录示例，不代表适合个人使用。",
            "entry": scope.name,
            "route": "KG",
            "citations": citations,
            "refused": False,
            "reason": "OK",
            "evidence_count": len(citations),
        }

    async def ask(self, question, previous):
        name = self.resolve(question, previous)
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
        if intent == "unknown" and not (
            initial.books or re.search("古籍|原文|古书|药典|图谱", question)
        ):
            result = refusal("REFUSE", "CLARIFY")
            result.update(
                entry=name,
                answer=f"你想了解{name}的别名、性味、功效，还是哪些方剂含有它？",
            )
            return result
        if intent in HERB and HERB[intent] not in question:
            question = (
                question + " " + HERB[intent] if len(question) < 190 else question
            )
        herb = self.herbs.get(name)
        scope = Scope(
            name, herb["id"] if herb else None, (name,) if name in self.names else ()
        )
        if (
            scope.entries
            and re.search("什么名字|叫什么|别称|生长|长在哪|形态|产地", question)
            and not re.search("药典|现代|图谱", question)
        ):
            scope = Scope(name, entries=(name,))
        route = plan(question, scope)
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
            if (
                route.route == "HYBRID"
                or (
                    settings.rag_mode == "local"
                    and len(route.books) > 1
                    and re.search("如何记载|区别|异同|对比", query)
                )
            ) and not re.search(
                "别名|异名|又叫|叫什么|性味|功效|产地|形态|主治|生长|炮制|作用|原文",
                query,
            ):
                query = " ".join(route.books) + name + "的性味在古籍中如何记载？"
            service = GroundedRagService(
                None, self.coordinator, mode=settings.rag_mode, timeout=45
            )
            result = await service.answer_scope(Scope(name, entries=(name,)), query)
            if result["refused"]:
                result["entry"] = name
                return result
            if settings.rag_mode == "local":
                result["answer"] = classic_answer(name, result["citations"])
        if route.route in ("KG", "HYBRID"):
            card = await self.kg.get_card(scope.herb_id)
            if not card:
                return refusal("KG", "EVIDENCE_NOT_FOUND")
            nature = card.get("nature") or ""
            effects = "、".join(card.get("effects") or [])
            ask_effect = bool(re.search("功效|作用|主治", question))
            ask_nature = bool(re.search("性味|气味|药性", question))
            facts = []
            if nature and (ask_nature or not ask_effect):
                facts.append(readable_nature(nature))
            if effects and (ask_effect or not ask_nature and not result):
                facts.append(("传统功效包括" if facts else "的传统功效包括") + effects)
            fact = "，".join(facts)
            if not fact:
                return refusal("KG", "EVIDENCE_NOT_FOUND")
            if result is None:
                result = {
                    "answer": "",
                    "citations": [],
                    "refused": False,
                    "reason": "OK",
                    "evidence_count": 0,
                }
            result["citations"].append(
                {
                    "source_type": "KG",
                    "title": "中国药典",
                    "section": "2020年版·一部·" + name,
                    "doc_id": scope.herb_id,
                    "chunk_id": None,
                    "snippet": "图谱字段汇总 · " + name + fact,
                }
            )
            result["answer"] += (
                "\n\n" if result["answer"] else ""
            ) + f"据《中国药典》记载，{name}{fact}。[{len(result['citations'])}]"
            result["evidence_count"] += 1
        result.update(entry=name, route=route.route)
        return result
