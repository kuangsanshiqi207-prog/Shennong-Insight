"""Shared risk checks for questions, evidence and answers."""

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


def restricted(question):
    return personal(question) or unsafe(question) or medical_request(question)
