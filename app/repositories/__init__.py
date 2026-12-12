"""数据访问层（只访问 PostgreSQL）：8 张表各一个仓库 + 会话装配。"""
from app.repositories.base import BaseRepository
from app.repositories.corpus_chunk import CorpusChunkRepository
from app.repositories.formula import FormulaRepository
from app.repositories.herb import HerbRepository
from app.repositories.plant import PlantRepository
from app.repositories.qa_record import QaRecordRepository
from app.repositories.recognize_record import RecognizeRecordRepository
from app.repositories.session import get_session
from app.repositories.session_context import SessionContextRepository
from app.repositories.user import UserRepository

__all__ = [
    "BaseRepository",
    "get_session",
    "PlantRepository",
    "HerbRepository",
    "FormulaRepository",
    "CorpusChunkRepository",
    "QaRecordRepository",
    "RecognizeRecordRepository",
    "SessionContextRepository",
    "UserRepository",
]
