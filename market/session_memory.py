"""Cognee session memory for chat conversations, through Cognee's own session APIs.

Used only inside the Cognee-owning buyer worker (``MemoryAdapter``). Every call is one Cognee
API used as it is:

* a conversation turn is a typed ``QAEntry`` stored with
  ``cognee.remember(entry, dataset_name=CHAT_DATASET, session_id=..., self_improvement=False)``,
  so nothing is bridged into the permanent graph on its own;
* turns are read back with ``cognee.session.get_session(session_id=...)`` (no LLM call);
* notes are Cognee session context entries: ``apply_candidate_updates`` stores one (it applies
  Cognee's 0.75 confidence gate, 280-character limit and exact-duplicate merge),
  ``apply_served_context_ratings`` counts a helpful or harmful rating, and
  ``SessionManager.get_session_context_entries`` lists them;
* a note becomes long-term memory only through ``cognee.improve(dataset, session_ids=[...])``,
  which the buyer starts with a click.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from market.chat_session import CHAT_DATASET, NOTE_GATE, NOTE_MAX_CHARS, NOTE_SECTIONS


class SessionStoreError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _field(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, Mapping) else getattr(obj, name, None)


@dataclass(frozen=True)
class SessionApi:
    """The Cognee session functions and models, imported once Cognee's env is configured."""

    get_default_user: Callable[..., Any]
    get_session_manager: Callable[..., Any]
    apply_candidate_updates: Callable[..., Any]
    apply_served_context_ratings: Callable[..., Any]
    qa_entry: type
    candidate: type
    served_rating: type
    context_entry: type

    @classmethod
    def load(cls) -> "SessionApi":
        from cognee.infrastructure.session.get_session_manager import get_session_manager
        from cognee.infrastructure.session.session_context_builder import apply_candidate_updates
        from cognee.infrastructure.session.session_context_models import (
            CandidateContextUpdate,
            ServedContextRating,
            SessionContextEntry,
        )
        from cognee.infrastructure.session.session_turn import apply_served_context_ratings
        from cognee.memory import QAEntry
        from cognee.modules.users.methods import get_default_user

        return cls(
            get_default_user=get_default_user,
            get_session_manager=get_session_manager,
            apply_candidate_updates=apply_candidate_updates,
            apply_served_context_ratings=apply_served_context_ratings,
            qa_entry=QAEntry,
            candidate=CandidateContextUpdate,
            served_rating=ServedContextRating,
            context_entry=SessionContextEntry,
        )


class CogneeSessionStore:
    """Reads and writes one conversation's session memory. Callers hold the memory lock."""

    def __init__(self, sdk: Any, *, api: SessionApi | None = None) -> None:
        self._sdk = sdk
        self._api = api
        self._user_id: str | None = None

    @property
    def api(self) -> SessionApi:
        if self._api is None:
            self._api = SessionApi.load()
        return self._api

    async def _user(self) -> str:
        if self._user_id is None:
            user = await self.api.get_default_user()
            user_id = _field(user, "id")
            if user_id is None:
                raise SessionStoreError("session_unavailable", "Cognee has no user for session memory.")
            self._user_id = str(user_id)
        return self._user_id

    async def write_turn(self, session_id: str, *, question: str, answer: str, context: str) -> str:
        entry = self.api.qa_entry(question=question, answer=answer, context=context)
        result = await self._sdk.remember(
            entry, dataset_name=CHAT_DATASET, session_id=session_id, self_improvement=False
        )
        qa_id = _field(result, "entry_id")
        if _field(result, "status") != "session_stored" or _field(result, "error") or not qa_id:
            raise SessionStoreError("session_write_failed", "Cognee did not store this turn in session memory.")
        return str(qa_id)

    async def read_turns(self, session_id: str) -> list[dict[str, Any]]:
        entries = await self._sdk.session.get_session(session_id=session_id)
        turns = []
        for entry in entries or []:
            qa_id = _field(entry, "qa_id")
            if not qa_id:
                continue
            turns.append({
                "qa_id": str(qa_id),
                "question": str(_field(entry, "question") or ""),
                "answer": str(_field(entry, "answer") or ""),
                "context": str(_field(entry, "context") or ""),
                "time": str(_field(entry, "time") or ""),
            })
        return turns

    async def notes(self, session_id: str) -> list[dict[str, Any]]:
        manager = self.api.get_session_manager()
        rows = await manager.get_session_context_entries(
            user_id=await self._user(), session_id=session_id, raise_on_error=True
        )
        notes = []
        for row in rows or []:
            if not isinstance(row, Mapping) or row.get("kind", "context") != "context":
                continue
            try:
                entry = self.api.context_entry.model_validate(row)
            except Exception:  # nosec B112
                # A malformed row is skipped, as Cognee's own readers do.
                continue
            notes.append(entry.model_dump(mode="json", exclude={"embedding"}))
        return notes

    async def add_note(self, session_id: str, *, section: str, content: str, confidence: float, source_id: str) -> str | None:
        if section not in NOTE_SECTIONS.values() or not content or len(content) > NOTE_MAX_CHARS or confidence < NOTE_GATE:
            raise SessionStoreError("invalid_note", "Harbor keeps only short notes it is at least 75% sure of.")
        candidate = self.api.candidate(section=section, content=content, confidence=confidence)
        touched = await self.api.apply_candidate_updates(
            session_manager=self.api.get_session_manager(),
            user_id=await self._user(),
            session_id=session_id,
            source_id=source_id,
            candidates=[candidate],
            qa_id=source_id,
        )
        return str(touched[0]) if touched else None

    async def rate_note(self, session_id: str, entry_id: str, rating: str) -> None:
        await self.api.apply_served_context_ratings(
            self.api.get_session_manager(),
            user_id=await self._user(),
            session_id=session_id,
            ratings=[self.api.served_rating(entry_id=entry_id, rating=rating)],
        )

    async def improve(self, session_ids: Sequence[str]) -> dict[str, Any]:
        result = await self._sdk.improve(dataset=CHAT_DATASET, session_ids=list(session_ids))
        stages = []
        for stage in _field(result, "stages") or []:
            counts = _field(stage, "counts") or {}
            stages.append({
                "stage": str(_field(stage, "stage") or ""),
                "status": str(_field(stage, "status") or ""),
                "reason": _field(stage, "reason"),
                "counts": {str(k): int(v) for k, v in dict(counts).items() if isinstance(v, int)},
            })
        return {"status": str(_field(result, "status") or ""), "error": _field(result, "error"), "stages": stages}
