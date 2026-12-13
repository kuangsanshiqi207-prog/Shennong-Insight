from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import MAX_QUESTION_CHARS


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context_id: str = Field(min_length=1, max_length=36, pattern=r"\S")
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS, pattern=r"\S")


class Citation(BaseModel):
    source_type: Literal["KG", "VECTOR"]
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
    route: Literal["KG", "VECTOR", "HYBRID", "REFUSE"]
    evidence_count: int
    degraded: bool = False
    degraded_reasons: list[str] = []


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
