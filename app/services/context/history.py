"""会话历史实体：识别与问答共用同一份「引入过的实体」序列。

从 rag.dialogue.memory 下沉到 context 层，让识别（recognition）无需依赖
rag 即可把识别结果记入对话历史；问答（rag）继续复用同一结构。
"""

from dataclasses import asdict, dataclass, field


@dataclass
class Subject:
    name: str
    id: str | None = None
    type: str = "herb"


@dataclass
class SubjectGroup:
    kind: str
    subjects: list[Subject]
    fields: list[str] = field(default_factory=list)
    comparison_tail: str = ""

    @property
    def names(self):
        return [s.name for s in self.subjects]

    @classmethod
    def from_dict(cls, data):
        return cls(
            data["kind"],
            [Subject(**s) for s in data["subjects"]],
            data.get("fields", []),
            data.get("comparison_tail", ""),
        )

    def to_dict(self):
        return asdict(self)
