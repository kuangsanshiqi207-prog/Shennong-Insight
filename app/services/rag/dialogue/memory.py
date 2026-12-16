"""Bounded semantic state. No generated answers or source passages are retained."""

from dataclasses import asdict, dataclass, field

from app.core.config.rag import HISTORY_LIMIT

from ..understanding.fields import field_labels
from .followup import followup_fields
from .pending import Pending, read_pending

EVIDENCE_ROUTES = {"KG", "VECTOR", "HYBRID", "WEB"}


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
        return [subject.name for subject in self.subjects]


@dataclass
class LastTurn:
    intent: str
    subjects: list[str]
    fields: list[str]
    cited_ids: list[str]
    transferable: bool
    comparison_tail: str = ""
    classic_query: str = ""
    seen_chunks: list[str] = field(default_factory=list)
    formula_ids: list[str] | None = None


@dataclass
class SessionState:
    history: list[SubjectGroup] = field(default_factory=list)
    last_turn: LastTurn | None = None
    pending: Pending | None = None
    route: str = ""
    observations: dict | None = None
    group_active: bool = False
    classic_refs: list[list | None] = field(default_factory=list)

    @classmethod
    def restore(cls, data):
        groups = [
            SubjectGroup(
                g["kind"], [Subject(**s) for s in g["subjects"]],
                g.get("fields", []), g.get("comparison_tail", ""),
            )
            for g in data["history"][:HISTORY_LIMIT]
        ]
        return cls(
            history=groups,
            last_turn=LastTurn(**data["last_turn"]) if data["last_turn"] else None,
            pending=Pending(**data["pending"]) if data["pending"] else None,
            route=data["route"],
            observations=data["observations"],
            group_active=data["group_active"],
            classic_refs=data.get("classic_refs", []),
        )

    def previous_group(self):
        return self.last_turn.subjects if self.group_active and self.last_turn else []

    def inherit(self, previous_name, name):
        last = self.last_turn
        if (
            last
            and last.transferable
            and self.route in EVIDENCE_ROUTES
            and last.subjects == [previous_name]
            and last.fields
        ):
            return name + "的" + "、".join(last.fields), last.fields
        return None, []

    def advance(self, question, result):
        self.route = result.get("route", "")
        # Preserve displayed citation numbers without persisting passages in memory.
        self.classic_refs = result.get("_classic_refs", [])
        self.pending = read_pending(result)
        self.observations = (
            result.get("observations") if self.route == "TEXT_ID" else None
        )
        if self.route in {"CHAT", "CONCEPT"} or (
            self.pending and self.pending.kind == "referent"
        ):
            return
        if result.get("refused") or self.route not in EVIDENCE_ROUTES:
            # A failed turn must not erase the active subject/group:
            # “之前两味是什么” after a refused turn still refers to it.
            return
        if result.get("_formula_list"):
            ids = [ref["doc_id"] for ref in result["citations"]]
            self.group_active = False
            self.last_turn = LastTurn("symptom_catalogue", [], [], ids, False, formula_ids=ids)
            return
        names = result.get("matches") or (
            [result["entry"]] if result.get("entry") else []
        )
        if not names:
            return
        meta = result.get("_subjects", {})
        tail = result.get("_comparison_tail", "")
        self.group_active = len(names) > 1
        kind = ("compare" if tail else "list") if self.group_active else "single"
        group = SubjectGroup(kind, [Subject(n, meta.get(n)) for n in names])
        if self.history and self.history[0].names == names:
            self.history[0] = group
        else:
            self.history.insert(0, group)
            del self.history[HISTORY_LIMIT:]

        text = result.get("_resolved_question") or question
        labels = (
            followup_fields(text, result, names[0]) if not self.group_active else []
        )
        ids = [
            ref.get("chunk_id") or ref.get("url") or ref.get("doc_id")
            for ref in result.get("citations") or []
            if isinstance(ref, dict)
        ]
        chunks = [
            r["chunk_id"]
            for r in result.get("citations") or []
            if isinstance(r, dict)
            and r.get("source_type") == "VECTOR"
            and r.get("chunk_id")
        ]
        classic_query = result.get("_classic_query", "")
        seen = (
            list(dict.fromkeys([*result.get("_exclude_chunks", []), *chunks]))
            if classic_query
            else []
        )
        group.fields = list(labels or field_labels(tail or text))
        group.comparison_tail = tail
        self.last_turn = LastTurn(
            kind if self.group_active else "qa",
            names,
            group.fields,
            list(dict.fromkeys(i for i in ids if i)),
            bool(labels),
            tail,
            classic_query,
            seen,
            [
                ref["doc_id"]
                for ref in result.get("citations") or []
                if isinstance(ref, dict)
                and ref.get("source_type") == "KG"
                and (ref.get("section") or "").endswith("方剂条目")
                and ref.get("doc_id")
            ],
        )

    def dump(self):
        return asdict(self)
