"""Request-local state. Only finish writes a completed turn to the context store."""

import asyncio
from dataclasses import dataclass, field

from app.core.exceptions import ContextExpired
from app.services.context.scope import Scope
from app.services.context.store import ContextStore, LocalContexts

from .memory import EVIDENCE_ROUTES, SessionState
from .pending import Pending, save_pending
from .store import commit_turn, load_state


@dataclass
class Turn:
    contexts: ContextStore | None
    context_id: str | None
    question: str
    stored: Scope | None = None
    memory: SessionState = field(default_factory=SessionState)
    revision: int = 0
    pending: Pending | None = None
    scope: Scope | None = None
    resolved_question: str | None = None
    labels: list[str] = field(default_factory=list)
    classic_query: str = ""
    exclude_chunks: tuple[str, ...] = ()

    async def load(self, coordinator=None):
        if not self.context_id:
            return
        if self.contexts is None:
            raise ContextExpired()
        if isinstance(self.contexts, LocalContexts):
            self.stored, self.memory, self.revision = await asyncio.to_thread(
                load_state, self.contexts, self.context_id, coordinator
            )
        else:
            self.stored = await self.contexts.resolve(self.context_id)
            if self.stored is None:
                raise ContextExpired()
            if hasattr(self.contexts, "history"):
                for row in await self.contexts.history(self.context_id):
                    self.memory.advance(row["question"], row["result"])
        self.pending = self.memory.pending

    def clarify(self, kind, candidates):
        self.pending = Pending(kind, list(candidates), self.question)
        return self.pending.prompt()

    async def finish(self, result):
        result.setdefault("entry", self.scope.name if self.scope else None)
        route = result["route"]
        group = (
            not result.get("refused")
            and route in EVIDENCE_ROUTES
            and len(result.get("matches") or []) > 1
        )
        accepted = self.scope if not result.get("refused") else None
        subjects = result.pop("_subjects", {})
        tail = result.pop("_comparison_tail", "")
        formula_list = result.pop("_formula_list", False)
        classic_refs = result.pop("_classic_refs", None)
        if self.contexts is None:
            return result
        if route == "TEXT_ID" and self.stored and self.stored.name:
            self.context_id = None
            self.memory, self.revision = SessionState(), 0
        if not self.context_id and (
            self.scope or group or formula_list or classic_refs or self.pending or route == "TEXT_ID"
        ):
            self.context_id = await self.contexts.create(accepted or Scope(""))
        result["context_id"] = self.context_id
        if not self.context_id:
            return result

        saved = dict(result)
        if classic_refs:
            saved["_classic_refs"] = classic_refs
        if formula_list:
            saved["_formula_list"] = True
        if self.scope:
            subjects[self.scope.name] = self.scope.herb_id
        if subjects:
            saved["_subjects"] = subjects
        if tail:
            saved["_comparison_tail"] = tail
        if self.classic_query and route == "VECTOR":
            saved["_classic_query"] = self.classic_query
            if self.exclude_chunks:
                saved["_exclude_chunks"] = list(self.exclude_chunks)
        if self.resolved_question:
            saved["_resolved_question"] = self.resolved_question
        if self.labels:
            saved["_followup_labels"] = self.labels
        save_pending(saved, self.pending)
        # A comparison supersedes the old single subject, even after a later chat.
        target = Scope("") if group or formula_list else accepted
        if (
            target
            and self.stored
            and self.stored.name == target.name
            and self.stored.confidence is not None
            and target.confidence is None
        ):
            # Keep the photo-recognition origin marker on follow-up turns so
            # “上一味药” keeps resolving to the recognised herb.
            target = Scope(
                target.name, target.herb_id, target.entries, self.stored.confidence
            )
        if isinstance(self.contexts, LocalContexts):
            await asyncio.to_thread(
                commit_turn,
                self.contexts,
                self.context_id,
                self.question,
                saved,
                target,
                self.memory,
                self.revision,
            )
            return result
        await self.contexts.record(self.context_id, self.question, saved)
        if (
            target
            and self.stored
            and target.name != self.stored.name
            and hasattr(self.contexts, "update_scope")
        ):
            await self.contexts.update_scope(self.context_id, target)
        return result
