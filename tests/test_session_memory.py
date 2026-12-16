"""Chat session memory through Cognee's session APIs: offline, with an in-memory session cache.

The store under test calls Cognee's own functions and models as they are: the real ``QAEntry``,
``SessionContextEntry``, ``CandidateContextUpdate`` and ``ServedContextRating`` models and the real
``apply_candidate_updates`` (gate, 280-character limit, duplicate merge) and
``apply_served_context_ratings``. Only the storage underneath is faked: the session cache
(``FakeSessionManager``), ``remember``/``get_session`` and ``improve`` (``FakeSessionCognee``).
"""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import logging
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from market.chat_session import (
    CHAT_DATASET,
    ChatSessionError,
    FilterState,
    permanent_session_id,
    promoted_entries,
    promotion_context,
    speaker_rule_cap,
)
from market.memory import MemoryAdapter, MemoryError, resolve_run_paths
from market.session_memory import CogneeSessionStore, SessionApi, SessionStoreError
from tests.test_memory import FakeCogneeSDK

USER_ID = UUID("00000000-0000-4000-8000-000000000001")


class FakeSessionManager:
    """Cognee's session cache, in memory: the three SessionManager methods Cognee's helpers call."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
        self.fail_reads = False
        self.drop_creates = False
        self.drop_updates = False

    async def get_session_context_entries(
        self, *, user_id: str, session_id: str | None = None, raise_on_error: bool = False
    ) -> list[dict]:
        if self.fail_reads:
            if raise_on_error:
                raise RuntimeError("session cache unavailable")
            return []
        return [dict(row) if isinstance(row, dict) else row for row in self.rows.get((user_id, session_id), [])]

    async def update_session_context_entry(
        self, *, user_id: str, entry_id: str, merge: dict, session_id: str | None = None
    ) -> bool:
        if self.drop_updates:
            return False
        for row in self.rows.get((user_id, session_id), []):
            if row["id"] == entry_id:
                row.update(merge)
                return True
        return False

    async def create_session_context_entry(
        self, *, user_id: str, entry_dump: dict, session_id: str | None = None
    ) -> bool:
        if self.drop_creates:
            return False
        self.rows.setdefault((user_id, session_id), []).append(dict(entry_dump))
        return True

    def notes(self, session_id: str) -> list[dict[str, Any]]:
        return self.rows.get((str(USER_ID), session_id), [])


class FakeSessionCognee:
    """``remember(QAEntry, session_id=...)``, ``session.get_session`` and ``improve`` shaped as in Cognee 1.6.13."""

    def __init__(self) -> None:
        from cognee.infrastructure.databases.cache.models import SessionQAEntry

        self._entry = SessionQAEntry
        self.turns: dict[str, list[Any]] = {}
        self.remember_calls: list[dict[str, Any]] = []
        self.improve_calls: list[dict[str, Any]] = []
        self.fail_remember = False
        self.hide_turns = False
        self.improve_error: BaseException | None = None
        self.improve_stages: list[tuple[str, str]] = [
            ("persist_session_qa", "completed"),
            ("distill_sessions", "completed"),
        ]
        self.session = SimpleNamespace(get_session=self.get_session)

    async def remember(self, data: Any, dataset_name: str = "main_dataset", *, session_id: str | None = None,
                       self_improvement: bool = True, **kwargs: Any) -> Any:
        self.remember_calls.append({
            "data": data, "dataset_name": dataset_name, "session_id": session_id,
            "self_improvement": self_improvement, "kwargs": kwargs,
        })
        if self.fail_remember:
            return SimpleNamespace(status="errored", entry_id=None, error="session cache write failed")
        qa_id = str(uuid4())
        self.turns.setdefault(session_id, []).append(self._entry(
            time=datetime.now(timezone.utc).isoformat(), qa_id=qa_id,
            question=data.question, context=data.context, answer=data.answer,
        ))
        return SimpleNamespace(status="session_stored", entry_id=qa_id, error=None, dataset_name=dataset_name)

    async def get_session(self, session_id: str | None = None, last_n: int | None = None, user: Any = None) -> list:
        return [] if self.hide_turns else list(self.turns.get(session_id, []))

    async def improve(self, dataset: str = "main_dataset", *, session_ids: list[str] | None = None, **kwargs: Any) -> Any:
        from cognee.modules.improve.result import ImproveResult, StageResult

        self.improve_calls.append({"dataset": dataset, "session_ids": session_ids, "kwargs": kwargs})
        if self.improve_error is not None:
            raise self.improve_error
        return ImproveResult(
            dataset_name=dataset,
            session_ids=list(session_ids or []),
            stages=[
                StageResult(stage=name, status=status, counts={"lessons": 1} if name == "distill_sessions" else {},
                            reason=None if status != "skipped" else "nothing to distill")
                for name, status in self.improve_stages
            ],
        )


def session_api(manager: FakeSessionManager) -> SessionApi:
    """Cognee's real session functions and models; only the user lookup and the cache are fakes."""

    async def default_user() -> Any:
        return SimpleNamespace(id=USER_ID)

    return dataclasses.replace(
        SessionApi.load(), get_default_user=default_user, get_session_manager=lambda dataset_id=None: manager
    )


def make_store() -> tuple[CogneeSessionStore, FakeSessionCognee, FakeSessionManager]:
    cognee, manager = FakeSessionCognee(), FakeSessionManager()
    return CogneeSessionStore(cognee, api=session_api(manager)), cognee, manager


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


SESSION = "chat-" + "a" * 32 + "-" + "b" * 32


# --- The store: Cognee's session APIs as they are ------------------------------------------


def test_the_store_uses_cognees_own_session_functions_with_their_real_signatures() -> None:
    api = SessionApi.load()
    from cognee.infrastructure.session.session_context_builder import apply_candidate_updates
    from cognee.infrastructure.session.session_turn import apply_served_context_ratings
    from cognee.memory import QAEntry

    assert api.apply_candidate_updates is apply_candidate_updates
    assert api.apply_served_context_ratings is apply_served_context_ratings
    assert api.qa_entry is QAEntry
    inspect.signature(apply_candidate_updates).bind(
        session_manager=None, user_id="u", session_id="s", source_id="q", candidates=[], qa_id="q"
    )
    inspect.signature(apply_served_context_ratings).bind(None, user_id="u", session_id="s", ratings=[])
    import cognee

    inspect.signature(cognee.remember).bind("x", dataset_name=CHAT_DATASET, session_id="s", self_improvement=False)
    inspect.signature(cognee.improve).bind(dataset=CHAT_DATASET, session_ids=["s"])
    inspect.signature(cognee.session.get_session).bind(session_id="s")


def test_turns_are_typed_session_entries_in_the_chat_dataset_and_read_back() -> None:
    store, cognee, _ = make_store()
    state = FilterState("captions", "speakers", cap=4)
    qa_id = _run(store.write_turn(SESSION, question="max 4", answer="ok", context=state.to_context()))
    (call,) = cognee.remember_calls
    assert type(call["data"]).__name__ == "QAEntry"
    assert call["dataset_name"] == CHAT_DATASET and call["session_id"] == SESSION
    assert call["self_improvement"] is False and call["kwargs"] == {}
    (turn,) = _run(store.read_turns(SESSION))
    assert turn["qa_id"] == qa_id and FilterState.from_context(turn["context"]) == state
    cognee.fail_remember = True
    with pytest.raises(SessionStoreError) as exc:
        _run(store.write_turn(SESSION, question="q", answer="a", context=""))
    assert exc.value.code == "session_write_failed"


def test_notes_go_through_cognees_gate_and_duplicate_merge() -> None:
    store, _, manager = make_store()
    first = _run(store.add_note(SESSION, section="rules", content="Never hire Oak for workshop captions.",
                                confidence=0.9, source_id="qa-1"))
    again = _run(store.add_note(SESSION, section="rules", content="Never hire Oak for workshop captions.",
                                confidence=0.95, source_id="qa-2"))
    assert first and again == first  # Cognee merged the duplicate and linked the new source
    (row,) = manager.notes(SESSION)
    assert row["source_qa_ids"] == ["qa-1", "qa-2"] and row["kind"] == "context" and row["context_profile"] == "qa"
    (note,) = _run(store.notes(SESSION))
    assert "embedding" not in note and note["id"] == first
    for bad in [dict(confidence=0.74), dict(content="x" * 281), dict(section="goals"), dict(content="")]:
        kwargs = {"section": "rules", "content": "A rule.", "confidence": 0.9, "source_id": "q", **bad}
        with pytest.raises(SessionStoreError):
            _run(store.add_note(SESSION, **kwargs))
    _run(store.rate_note(SESSION, first, "helpful"))
    _run(store.rate_note(SESSION, first, "harmful"))
    assert (row["helpful_count"], row["harmful_count"]) == (1, 1)
    manager.fail_reads = True
    with pytest.raises(RuntimeError):
        _run(store.notes(SESSION))  # a cache that can't be read is an error, never "no notes"


def test_malformed_and_foreign_rows_are_skipped() -> None:
    store, _, manager = make_store()
    manager.rows[(str(USER_ID), SESSION)] = [
        {"kind": "feedback", "id": "f"}, {"kind": "context", "id": ""}, "junk",
    ]
    assert _run(store.notes(SESSION)) == []


def test_improve_names_the_dataset_and_only_the_given_sessions() -> None:
    store, cognee, _ = make_store()
    out = _run(store.improve(["s-1"]))
    assert cognee.improve_calls == [{"dataset": CHAT_DATASET, "session_ids": ["s-1"], "kwargs": {}}]
    assert out["status"] == "completed"
    assert [s["stage"] for s in out["stages"]] == ["persist_session_qa", "distill_sessions"]
    assert out["stages"][1]["counts"] == {"lessons": 1}


def test_a_user_without_an_id_is_unavailable() -> None:
    manager = FakeSessionManager()

    async def nobody() -> Any:
        return SimpleNamespace(id=None)

    api = dataclasses.replace(session_api(manager), get_default_user=nobody)
    with pytest.raises(SessionStoreError) as exc:
        _run(CogneeSessionStore(FakeSessionCognee(), api=api).notes(SESSION))
    assert exc.value.code == "session_unavailable"


# --- The adapter: locking, cutoff, read-back confirmation ----------------------------------


def _adapter(tmp_path: Path) -> tuple[MemoryAdapter, FakeSessionCognee, FakeSessionManager]:
    store, cognee, manager = make_store()
    paths = resolve_run_paths(run="sess", env={"APP_STATE_DIR": str(tmp_path / "state")})
    return MemoryAdapter(paths, sdk=FakeCogneeSDK(), session_store=store), cognee, manager


RULE = {"kind": "rule", "section": "rules", "content": "Workshop captions must include speaker names, within 4 credits.",
        "confidence": 0.92}


def test_a_turn_is_stored_and_confirmed_by_reading_it_back(tmp_path: Path) -> None:
    adapter, cognee, _ = _adapter(tmp_path)
    state = FilterState("captions", "speakers", cap=4, exclude=("oak",), lasting=True)
    out = _run(adapter.session_write(SESSION, message="max 4, not Oak", reply="ok", filters=state.to_dict(), note=RULE))
    assert out["filters"] == state.to_dict() and out["turns"] == 1
    assert out["note"]["ok"] is True and out["note"]["new"] is True
    assert out["note"]["note"]["content"] == RULE["content"] and out["note"]["note"]["confidence"] == 0.92
    again = _run(adapter.session_write(SESSION, message="again", reply="ok", filters=state.to_dict(), note=RULE))
    assert again["note"]["new"] is False and len(again["notes"]) == 1
    read = _run(adapter.session_read(SESSION))
    assert read["filters"] == state.to_dict() and read["turns"] == 2 and read["notes"][0]["permanent"] is None
    # Cognee said "stored" but the turn never shows up: Harbor does not claim it was saved.
    cognee.hide_turns = True
    with pytest.raises(MemoryError) as exc:
        _run(adapter.session_write(SESSION, message="m", reply="r", filters=state.to_dict()))
    assert exc.value.code == "session_write_failed"


def test_a_note_that_cognee_did_not_keep_is_reported_not_raised(tmp_path: Path) -> None:
    adapter, _, manager = _adapter(tmp_path)
    state = FilterState("captions", "speakers", cap=4)
    manager.drop_creates = True
    out = _run(adapter.session_write(SESSION, message="m", reply="r", filters=state.to_dict(), note=RULE))
    assert out["stored"]["filters"] == state.to_dict()
    assert out["note"] == {"ok": False, "code": "note_failed", "message": "Cognee did not store the note."}
    bad = _run(adapter.session_write(SESSION, message="m", reply="r", filters=state.to_dict(), note={"kind": "rule"}))
    assert bad["note"]["code"] == "invalid_note"
    low = _run(adapter.session_write(SESSION, message="m", reply="r", filters=state.to_dict(),
                                     note={**RULE, "confidence": 0.5}))
    assert low["note"]["code"] == "invalid_note"


def test_session_calls_respect_the_cutoff_the_lock_and_strict_inputs(tmp_path: Path) -> None:
    adapter, cognee, manager = _adapter(tmp_path)
    state = FilterState("captions").to_dict()
    for bad in [
        lambda: adapter.session_read("chat-nope"),
        lambda: adapter.session_write(SESSION, message="", reply="r", filters=state),
        lambda: adapter.session_write(SESSION, message="m" * 601, reply="r", filters=state),
        lambda: adapter.session_write(SESSION, message="m", reply="r", filters={**state, "cap": 0}),
        lambda: adapter.note_rate(SESSION, "id", "love"),
        lambda: adapter.note_promote(SESSION, ""),
    ]:
        with pytest.raises((MemoryError, ChatSessionError)) as exc:
            _run(bad())
        assert getattr(exc.value, "code", "bad_request") == "bad_request"

    async def busy() -> None:
        async with adapter._lock:
            with pytest.raises(MemoryError) as held:
                await adapter.session_read(SESSION)
            assert held.value.code == "memory_busy"

    _run(busy())
    manager.fail_reads = True
    with pytest.raises(MemoryError) as down:
        _run(adapter.session_read(SESSION))
    assert down.value.code == "session_unavailable"
    adapter.set_cutoff(True)
    with pytest.raises(MemoryError) as cut:
        _run(adapter.session_read(SESSION))
    assert cut.value.code == "memory_disconnected"
    assert cognee.remember_calls == []


def _with_note(adapter: MemoryAdapter, note: dict[str, Any] = RULE) -> str:
    state = FilterState("captions", "speakers", cap=4, lasting=True)
    out = _run(adapter.session_write(SESSION, message="speaker names from now on, max 4", reply="ok",
                                     filters=state.to_dict(), note=note))
    return out["note"]["note"]["id"]


def test_ratings_are_counted_by_cognee_and_confirmed(tmp_path: Path) -> None:
    adapter, _, manager = _adapter(tmp_path)
    entry = _with_note(adapter)
    out = _run(adapter.note_rate(SESSION, entry, "helpful"))
    assert (out["rated"]["helpful"], out["rated"]["harmful"], out["rated"]["usable"]) == (1, 0, True)
    out = _run(adapter.note_rate(SESSION, entry, "harmful"))
    assert out["rated"]["usable"] is False  # Cognee's serving gate: any harmful rating
    with pytest.raises(MemoryError) as missing:
        _run(adapter.note_rate(SESSION, "not-a-note", "helpful"))
    assert missing.value.code == "note_not_found"
    manager.drop_updates = True  # Cognee's rating helper fails open; Harbor checks and says so
    with pytest.raises(MemoryError) as lost:
        _run(adapter.note_rate(SESSION, entry, "helpful"))
    assert lost.value.code == "rating_failed"


def test_promotion_copies_only_the_confirmed_note_into_its_own_session(tmp_path: Path) -> None:
    adapter, cognee, manager = _adapter(tmp_path)
    entry = _with_note(adapter)
    promoted = _run(adapter.note_promote(SESSION, entry))
    pid = permanent_session_id(SESSION, entry)
    assert promoted == {"note": promoted["note"], "permanent_session": pid, "already": None, "said": promoted["said"]}
    # What the buyer said that made the note, and when: the reason a rule version keeps.
    (turn,) = [t for t in cognee.turns[SESSION] if t.question == "speaker names from now on, max 4"]
    assert promoted["said"] == {"words": "speaker names from now on, max 4", "at": turn.time} and turn.time
    (p_turn,) = cognee.turns[pid]
    assert p_turn.answer == RULE["content"] and p_turn.question == "speaker names from now on, max 4"
    (p_note,) = manager.notes(pid)
    assert p_note["content"] == RULE["content"] and p_note["helpful_count"] == 1
    assert manager.notes(SESSION)[0]["helpful_count"] == 1  # the click confirmed it in the conversation too
    # Promoting again reuses the copy: one turn, one note, no extra ratings.
    _run(adapter.note_promote(SESSION, entry))
    assert len(cognee.turns[pid]) == 1 and len(manager.notes(pid)) == 1 and manager.notes(pid)[0]["helpful_count"] == 1
    improved = _run(adapter.session_distill(SESSION, entry))
    assert cognee.improve_calls[-1]["session_ids"] == [pid] and improved["status"] == "completed"
    view = _run(adapter.record_promotion(SESSION, entry, rule=True, distilled=True, summary="Made permanent"))
    assert view["notes"][0]["permanent"] == {"rule": True, "distilled": True}
    assert _run(adapter.note_promote(SESSION, entry))["already"] == {"rule": True, "distilled": True}
    assert view["filters"]["cap"] == 4  # a promotion record never replaces the conversation's filters


def test_a_harmful_or_missing_note_is_never_promoted(tmp_path: Path) -> None:
    adapter, cognee, _ = _adapter(tmp_path)
    entry = _with_note(adapter)
    _run(adapter.note_rate(SESSION, entry, "harmful"))
    with pytest.raises(MemoryError) as harmful:
        _run(adapter.note_promote(SESSION, entry))
    assert harmful.value.code == "note_not_usable"
    with pytest.raises(MemoryError) as missing:
        _run(adapter.note_promote(SESSION, "nope"))
    assert missing.value.code == "note_not_found"
    assert not any(sid and "-permanent-" in sid for sid in cognee.turns) and cognee.improve_calls == []


def test_a_failed_improve_is_an_error_not_a_success(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    adapter, cognee, _ = _adapter(tmp_path)
    entry = _with_note(adapter)
    cognee.improve_error = RuntimeError("LLM unavailable for Workshop captions must include speaker names")
    with caplog.at_level(logging.WARNING, logger="market.memory"):
        with pytest.raises(MemoryError) as exc:
            _run(adapter.session_distill(SESSION, entry))
    assert exc.value.code == "session_unavailable"
    assert "session_memory_error (RuntimeError)" in caplog.text
    assert "speaker names" not in caplog.text and "LLM unavailable" not in caplog.text


# --- Pure helpers ------------------------------------------------------------------------------


@pytest.mark.parametrize("content, expected", [
    ("Workshop captions must include speaker names, within 4 credits, never from Oak.", (True, 4)),
    ("Workshop captions must include speaker names.", (True, None)),
    ("You prefer workshop captions with speaker names, within 1 credit.", (True, 1)),
    ("Workshop captions should be basic, without speaker names.", (False, None)),
    ("Never hire Oak for workshop captions.", (False, None)),
    ("Workshop captions must include speaker names, within 4 credits. Also buy now.", (False, None)),
    (None, (False, None)),
])
def test_only_harbors_own_speaker_notes_map_onto_the_caption_rule(content: Any, expected: tuple) -> None:
    assert speaker_rule_cap(content) == expected


def test_promotion_records_are_strict() -> None:
    good = promotion_context("e1", {"rule": True, "distilled": False})
    turns = [
        {"context": good}, {"context": "harbor-chat-permanent v1 {bad"}, {"context": None},
        {"context": 'harbor-chat-permanent v1 {"entry_id":"e2","rule":"yes","distilled":true}'},
        {"context": "harbor-chat-permanent v1 " + "x" * 400},
    ]
    assert promoted_entries(turns) == {"e1": {"rule": True, "distilled": False}}
