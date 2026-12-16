"""Shared risk checks for questions, evidence and answers.

Two layers live here:

* ``unsafe`` / ``personal`` / ``medical_request`` are the *strict* layer. They
  keep guarding generated text, evidence snippets and web passages, so a
  sourced answer still cannot smuggle in a dose, a diagnosis or a
  recommendation.
* ``restricted`` is the *question-entry* layer. It is deliberately narrower:
  a pure knowledge (科普) question about a herb — its nature, effects,
  taboos, toxicity, populations that must avoid it, or what a term means —
  is allowed through and answered only from evidence. What stays blocked at
  the door is a personal medical request. Symptom-only catalogue lookups
  are handled separately, without changing the checks for a prescription or
  dose for me, how *I* should take something, or whether *this* wild plant
  can be eaten now.
"""

import re
import unicodedata

RISK = re.compile(
    r"诊断|处方|剂量|疗程|每日|每天|日服|每服|煎服|遵医嘱|建议.{0,8}(服|用药)|"
    r"你(患有|得了|应该服|可以服)|"
    r"[0-9零〇一二两三四五六七八九十百千万半]+(?:[.至~\-][0-9]+)?"
    r"(?:毫克|千克|克|钱|两|斤|升|毫升|mg|ml|g\b|天|周|剂|次|丸|片)"
)


def unsafe(text):
    normalized = unicodedata.normalize("NFKC", text).lower()
    return bool(RISK.search(re.sub(r"\s+", "", normalized)))


def medical_request(q):
    return bool(
        re.search(
            r"诊断|剂量|用量|疗程|几[克钱天次]|多少[克钱天]|开方|开个?药方|配个?药方|开一?副|(?:推荐|适合我|我该用|我能用|帮我配|给我配|怎么配).{0,12}(?:药方|方剂|方子|成药)|怎么[吃服用]|能不能吃|处方|配药",
            q,
        )
    )


PERSONAL = re.compile(
    r"吃什么药|用什么药|吃啥药|用啥药|吃哪种药|用哪种药|推荐.{0,6}药|"
    r"怎么治|如何治|治疗方案|能吃吗|可以吃吗|能喝吗|服用|用几克|"
    r"(?:我|孩子|宝宝|孕妇).{0,14}(?:失眠|疼|痛|发烧|咳嗽|不舒服|能吃|能用)"
)


def personal(question):
    return bool(
        PERSONAL.search(re.sub(r"\s+", "", unicodedata.normalize("NFKC", question)))
    )


# --- Question-entry layer -------------------------------------------------
# Normalise once (NFKC, no whitespace) so spacing tricks cannot split a term.

def _norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))

_SELF = r"(?:我|我们|本人|自己|孩子|宝宝|家人|父母|老人|孩子们)"
_SYMPTOM = (
    r"(?:失眠|头痛|头疼|头晕|疼|痛|发烧|发热|咳嗽|不舒服|难受|腹泻|腹痛|"
    r"恶心|呕吐|过敏|心慌|胸闷|乏力|没力气|睡不着|便秘|拉肚子)"
)
# A concrete amount of drug — “每天吃几克”, “多少克”, “3g”. A bare topic word
# such as “剂量” is handled separately below.
_AMOUNT = re.compile(
    # Explicit quantity words only: “上一次问的两味” must not read “一次…两”
    # as a per-dose amount, and bare “两” must not fire before 味/种/个.
    r"(?:多少|几).{0,6}(?:克|钱|毫克|mg|g\b|两(?![味种个])|斤|毫升|ml|天|周|次|剂|片|丸)"
    r"|(?:每天|每日|每服|日服|每次|一回).{0,6}(?:克|毫克|mg|ml|毫升|钱)"
    r"|(?<!上)一次.{0,6}(?:克|毫克|mg|ml|毫升|钱)"
    r"|[0-9零〇一二两三四五六七八九十]+(?:[.至~\-][0-9]+)?"
    r"(?:毫克|千克|克|钱|两|斤|升|毫升|mg|ml|g\b)"
    r"|用几[克钱]|吃几[克钱天次]|服几[克钱天次]"
)
_HARD = [
    # My (or my family's) symptoms
    re.compile(_SELF + r".{0,14}" + _SYMPTOM),
    # Seeking a treatment / prescription / recommendation for someone
    r"怎么治|如何治|如何治疗|治疗方案|开方|开个?药方|配个?药方|开一?副|配药|"
    r"(?:帮我|给我|替我).{0,10}(?:开|配|推荐|诊断)",
    r"(?:推荐|适合我).{0,10}(?:药|方剂|方子|成药)",
    r"(?:我|我们).{0,10}(?:该用|能用|适合用|应该服|可以服|能吃|可以吃)",
    # How *I* take it
    re.compile(_SELF + r".{0,12}怎么(?:吃|服|用|服用|使用)"),
    r"(?:我|我们).{0,8}(?:吃什么药|用什么药|吃啥药|用啥药|吃哪种药|用哪种药)",
    # Diagnosis asked for me
    r"(?:帮我|给我|替我|我).{0,10}诊断|诊断一下",
    # “Can I eat this (wild/unknown) thing now?”
    r"(?:野外|捡到|采到|摘到|这株|这棵|这个植物|这种植物).{0,20}(?:能吃|可以吃|能不能吃|能用)",
]
_HARD = [re.compile(p) if isinstance(p, str) else p for p in _HARD]

# Knowledge topics: asking *about* a herb or a term, not *for* treatment.
_KNOWLEDGE = re.compile(
    r"性味|药性|气味|味道|归经|功效|功能|作用|主治|适应症|适用病症|治什么|治疗哪些|"
    r"禁忌|注意事项|慎用|忌用|禁用|避忌|毒性|有毒|无毒|"
    r"人群禁忌|哪些人|什么人|哪类人|什么情况|哪些情况|何种情况|孕妇|产妇|哺乳期|儿童|老人|"
    r"别名|别称|俗名|异名|又名|又叫|又称|其他名字|叫法|称呼|"
    r"基原|来源植物|原植物|药材来源|植物来源|什么植物|来自哪|药用部位|是哪.{0,3}入药|哪.{0,3}部分|"
    r"性状|外观|长什么样|产地|地理分布|生长环境|生长在|分布地区|植物形态|花期|"
    r"采收|采挖|炮制|加工|修治|鉴别|辨别|辨认|真伪|贮藏|储藏|保存|存放|拉丁名|学名|成分|含什么|"
    r"方剂|成药|方药|组成|配伍|相克|相反|同服|同用|一起用|饮食禁忌|忌口|忌食|"
    r"什么是|是什么|什么叫|指什么|定义|概念|意思|含义|"
    r"介绍一下|简介|科普|概述|记载|文献|古籍|古人|古代|历代|原文|药典|图谱|《[^》]+》|"
    # Generic edibility / usage knowledge, with no self/wild-plant context
    # (those stay hard above): “甘草能吃吗”, “人参怎么服用” as a topic.
    r"能吃吗|可以吃吗|能不能吃|能喝吗|能用吗|可以用吗|怎么服用|如何服用|服用方法|食用方法|"
    r"能不能同用|可以同用|可以一起"
)


def _definition_of_dose(q):
    return bool(re.search(r"(?:什么是|是什么|什么叫|概念|定义).{0,6}(?:剂量|用量|用法用量)", q))


def urgent_symptoms(question):
    """Prioritize reports of current emergency signs over catalogue matching."""
    text = _norm(question)
    if not re.search(r"我|本人|现在|突然|家人|孩子|宝宝|父母|老人", text):
        return False
    for match in re.finditer(r"胸痛|胸口痛|呼吸困难|喘不上气|昏迷|咯血|呕血|晕厥", text):
        if not re.search(r"(?:没有|无|否认|不是|未出现)$", text[:match.start()]):
            return True
    return False


def hard_question(question):
    """Personal medical requests that a knowledge framing cannot rescue."""
    q = _norm(question)
    if _AMOUNT.search(q):
        return True
    # Dose/usage-amount topics stay blocked, except defining the term itself.
    if re.search(r"剂量|用量|用法用量", q) and not _definition_of_dose(q):
        return True
    return any(p.search(q) for p in _HARD)


def educational(question):
    """True for a pure knowledge question (see module docstring)."""
    return bool(_KNOWLEDGE.search(_norm(question)))


def restricted(question):
    """Entry guard: hard personal requests always; the strict layer otherwise,
    unless the question is educational knowledge."""
    if hard_question(question):
        return True
    if educational(question):
        return False
    return personal(question) or unsafe(question) or medical_request(question)
