"""Standalone turns never receive a selected herb or retrieval evidence."""

import json
import re

import httpx

from app.core.config.rag import GENERAL_MAX_TOKENS

from ..generation.templates import prompt
from ..search.router import BOOKS
from ..search.terms import glossary, lookup
from ..validation.safety import medical_request, personal, unsafe

SYSTEM = prompt("conversation")

DOMAIN = re.compile(
    r"药材|中草药|草药|中药|药典|图谱|古籍|古书|本草|古人|原文|方剂|药方|方子|性状|外观|长什么样|长啥样|"
    r"配伍|相克|同服|同用|一起[吃用服]|别名|又叫|异名|又称|性味|归经|功效|"
    r"主治|禁忌|毒性|有毒|药性|炮制|基原|采收|入药|药用|药效|用法|"
    r"^(?:它|他|她|此药|这味|这种药|这个药|该药)|"
    r"^(?:还有|有|什么|有什么|有哪些|怎么|如何|介绍一下|详细说说|再说说|讲讲)?"
    r"(?:作用|用途|产地|来源|功能|性状|鉴别|保存|加工|特点|记载|介绍|注意事项)?(?:呢|吗)?$"
)


OFF_TOPIC_NOTICE = "这个问题不属于中草药范畴，我主要提供草药服务与科普服务。"

def reply(route, answer):
    if route in {"CHAT", "GENERAL"} and isinstance(answer, str) and answer.strip():
        answer = answer.strip()
        if not answer.endswith(OFF_TOPIC_NOTICE):
            answer = answer + "\n\n" + OFF_TOPIC_NOTICE
    return {
        "route": route,
        "answer": answer,
        "citations": [],
        "evidence_count": 0,
        "refused": False,
        "reason": "OK",
    }


def local_reply(question):
    q = re.sub(r"[\s，,。！!？?~～]+", "", question.lower())
    if re.fullmatch(r"你好[呀啊吗]?|您好|嗨|哈喽|早上好|晚上好|hello|hi|在吗", q):
        return reply("CHAT", "你好！我是神农智识助手。想了解哪味药材，或聊点别的？")
    if re.fullmatch(r"谢谢你?|多谢|感谢|再见|拜拜", q):
        return reply("CHAT", "下次见！" if q in ("再见", "拜拜") else "不客气！")
    if re.fullmatch(
        r"(?:你好|请问)?(?:你是谁|你叫什么|介绍一下自己|你能做什么|你能干什么|"
        r"(?:你|系统|这个系统|本系统)(?:都)?有(?:哪些|什么)功能|怎么使用这个系统)",
        q,
    ):
        return reply(
            "SYSTEM",
            "我是神农智识助手。你可以选中药材或直接输入药名，"
            "查询药典信息、古籍记载和相关方剂，也可以对照回答下方的出处核实原文。",
        )
    return None


def needs_evidence(question):
    q = question.strip(" ？?。！!")
    return bool(DOMAIN.search(q) or any(book in q for book in BOOKS))


def topic_scope(question):
    """Resolve the requested subject before a previous entity can fill it."""
    text = re.sub(r"^(?:请问|请|我想知道|帮我查一下|那么|那)+", "", question.strip())
    if re.search(r"全库|整个知识库|所有药材|全部药材", text):
        return "collection"
    if re.search(r"它们|上述|其中|两者|二者|这(?:两|几|三)(?:味|种|个)|刚才的药材", text):
        if re.search(r"(?<!有)哪(?:些|个|种|几味|一?味)", text):
            return "group_filter"
        return "group"
    if re.search(r"它|此药|该药|这味|这种|刚才|前面|上一个|第[一二三123]个", text):
        return "context"
    entity = r"(?:中草药|中药材|药材|中药|草药|药物|方剂|药方|方子)"
    if re.match(r"^(?:有)?(?:哪些|哪几(?:味|种|个)|什么|哪种)(?:常见的?|中医的?)?" + entity, text) or re.search(
        r"^.+的" + entity + r"(?:都|分别)?有哪些[呢吗？?。]*$", text
    ):
        return "collection"
    if re.match(r"(?:什么是|什么叫|如何理解|怎么理解|解释一下|解释下|名词解释|术语解释|请解释|解释).+", text) or re.search(
        r".+(?:什么意思|是什么意思|指的是什么|如何定义|怎么理解|怎么解释|含义|是指什么|是什么)[呢？?。]*$", text
    ):
        return "definition"
    return "unspecified"


def unresolved_subject(question):
    """A named but unrecognized subject must not silently inherit the previous herb."""
    text = re.sub(
        r"^(?:请问|请介绍一下|介绍一下|我想了解|请告诉我|那么|那|关于)+", "", question
    )
    match = re.match(
        r"^([㐀-鿿A-Za-z]{2,12}?)(?:有什么|有哪些|有啥|的|有何|有什么样的)?"
        r"(?:功效|主治|别名|药性|性味|归经|禁忌|药用部位|炮制方法)",
        text,
    )
    if not match:
        return False
    subject = match[1]
    if any(book in subject for book in BOOKS):
        return False
    if re.search(
        r"它|他|她|此药|这|该药|药典|古籍|古代|古书|记载|传统|图谱|现代|上面|刚才", subject
    ):
        return False
    return not re.fullmatch(
        r"(?:还|都|有|哪些|什么|其他|其它|主要|常见|具体|相关|更多|详细|说说|讲讲|介绍|补充|一下|和|与|除了)+",
        subject,
    )


def valid_explanation(answer):
    return (
        isinstance(answer, str) and bool(answer.strip())
        and not unsafe(answer) and not personal(answer) and not medical_request(answer)
        and not re.search(r"\[\d+\]|【\d+】|《|https?://|出处[：:]|原文[：:]|据.{0,12}记载|建议.{0,8}服", answer)
    )


async def general_reply(question, llm, *, concept_only=False):
    # One request handles both classification and generation. Never display
    # free-form output, failed classification or model-supplied citations.
    if llm is not None:
        try:
            raw = await llm.chat(
                [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": question},
                ],
                max_tokens=GENERAL_MAX_TOKENS,
                disable_thinking=True,
            )
            data = json.loads(raw.strip().removeprefix("```json").removesuffix("```"))
            if isinstance(data, dict):
                route = data.get("route")
                if route == "CONCEPT":
                    term = data.get("term")
                    if isinstance(term, str) and term in glossary()[1]:
                        return lookup(term)
                    explanation = data.get("answer")
                    if isinstance(term, str) and term.strip() and valid_explanation(explanation):
                        return reply("GENERAL", "AI 辅助释义（本地术语库未收录）\n\n" + explanation.strip())
                    return dict(
                        reply(
                            "REFUSE",
                            "术语库暂未收录这个概念，请补充完整术语或换一种说法。",
                        ),
                        refused=True,
                        reason="TERM_NOT_FOUND",
                    )
                if route in ("DOMAIN", "SAFETY", "CLARIFY"):
                    return route
                answer = data.get("answer")
                if not concept_only and route == "GENERAL" and isinstance(answer, str) and answer.strip():
                    if unsafe(answer) or personal(answer):
                        return "SAFETY"
                    if not re.search(r"\[\d+\]|《.{1,15}》记载", answer):
                        return reply("GENERAL", answer.strip())
        except (
            RuntimeError,
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            TimeoutError,
        ):
            pass
    return dict(
        reply("REFUSE", "通用问答暂不可用。你仍可以输入药材名，查询药典或古籍记载。"),
        refused=True,
        reason="GENERAL_UNAVAILABLE",
        degraded=True,
        degraded_reasons=["general_unavailable"],
    )
