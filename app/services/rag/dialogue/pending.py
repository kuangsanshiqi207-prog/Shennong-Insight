"""Resolve only complete selection replies. Never discard trailing user requests."""

import re
from dataclasses import asdict, dataclass

from ..generation.responses import refusal
from ..understanding.entities import build_index, first_mention


@dataclass(frozen=True)
class Pending:
    kind: str
    candidates: list[str]
    question: str
    ttl: int = 2

    def prompt(self):
        result = refusal("REFUSE", "CLARIFY", candidates=self.candidates)
        choices = "、".join(f"{i}. {name}" for i, name in enumerate(self.candidates, 1))
        lead = (
            "上轮提到了多味药材"
            if self.kind == "referent"
            else "这个称呼可能对应多味药材"
        )
        result["answer"] = (
            f"{lead}，你想了解哪一味？{choices}。可以直接回复序号或药名。"
        )
        return result

    def select(self, reply):
        text = reply.strip(" ？?。！!")
        for name in self.candidates:
            if text in (name, "选" + name, "就" + name, "就是" + name, "我选" + name):
                return name
        match = re.fullmatch(
            r"(?:我选|选|就选|就)?第?([一二三四五六七八九]|[0-9]{1,3})(?:个|种|味|项)?",
            text,
        )
        if not match:
            return None
        value = match[1]
        number = (
            int(value) if value.isdigit() else "一二三四五六七八九".index(value) + 1
        )
        return (
            self.candidates[number - 1] if 1 <= number <= len(self.candidates) else ""
        )

    def resume(self, name, coordinator):
        if self.kind == "alias":
            mention = first_mention(self.question, build_index(coordinator))
            if mention:
                pos, alias = mention
                return self.question[:pos] + name + self.question[pos + len(alias) :]
        tail = re.sub(
            r"^(?:那么|那)?(?:它|他|她|此药|这味药材|这味药|该药|这种药|这个药)",
            "",
            self.question,
        )
        return name + tail


def read_pending(last):
    data = last.get("_pending")
    return Pending(**data) if data else None


def save_pending(saved, pending):
    if pending:
        saved["_pending"] = asdict(pending)
