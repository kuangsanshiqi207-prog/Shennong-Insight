from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.core.config import MAX_QUESTION_CHARS


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    web_mode: Literal["off", "auto", "on"] = "off"
    # 可选：识别建立的上下文 id。缺失时按问题文本逐轮解析实体（无识别也能自由问答）；
    # 传入时仅作“它/这味药”类追问以及问题未明写药名时的回落，不再锁死整段对话。
    context_id: str | None = Field(default=None, min_length=1, max_length=36, pattern=r"\S")
    # 可选软提示：前端当前选中药材名，仅当问题未明写药名时生效，可随时被问题文本覆盖。
    entry: str | None = Field(default=None, max_length=64)
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS, pattern=r"\S")


class Citation(BaseModel):
    source_type: Literal["KG", "VECTOR", "TERM", "PLANT", "PHARMACOPOEIA", "WEB"]
    url: str | None = None
    doc_id: str
    chunk_id: str | None = None
    title: str
    section: str
    snippet: str


class Answer(BaseModel):
    answer: str
    citations: list[Citation]
    refused: bool
    reason: str
    route: Literal["KG", "VECTOR", "HYBRID", "REFUSE", "GENERAL", "CHAT", "SYSTEM", "CONCEPT", "TEXT_ID", "WEB"]
    matches: list[str] = []
    is_comparison: bool = False
    evidence_count: int
    degraded: bool = False
    degraded_reasons: list[str] = []
    # 本轮实际解析到的实体与（新建/沿用的）上下文 id，供前端保存以便追问“它”。
    entry: str | None = None
    context_id: str | None = None
    candidates: list[str] = []

    @computed_field
    @property
    def source_types(self) -> list[str]:
        if self.refused:
            return []
        if self.route == "GENERAL":
            return ["AI"]
        return list(dict.fromkeys(
            "PHARMACOPOEIA" if c.source_type == "KG" and "药典" in c.title else c.source_type
            for c in self.citations
        ))


class AskResponse(BaseModel):
    code: int
    message: str
    data: Answer
    request_id: str
    timestamp: str


class AskError(BaseModel):
    code: int
    message: str
    data: dict
    error: str
    request_id: str
    timestamp: str
