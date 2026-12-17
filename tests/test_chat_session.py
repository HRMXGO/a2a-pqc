"""Conversation ids, stored filters and note wording: the deterministic parts of chat memory."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any

import pytest

from market.chat_session import (
    FILTERS_PREFIX,
    ChatSessionError,
    ChatSessionIds,
    FilterState,
    compose_note,
    latest_filters,
    note_view,
    permanent_session_id,
)


def test_conversation_ids_are_random_signed_and_bound_to_the_run_key(tmp_path: Path) -> None:
    ids = ChatSessionIds.for_run(tmp_path / "run")
    first, second = ids.issue(), ids.issue()
    assert first != second and ids.validate(first) == first
    key = tmp_path / "run" / "chat_session.key"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600 and key.stat().st_size == 32
    # A second reader of the same run accepts ids the first one issued.
    assert ChatSessionIds.for_run(tmp_path / "run").validate(first) == first
    for bad in [None, 7, "", first.upper(), first + "0", first[:-1] + "x", "chat-" + "0" * 32 + "-" + "0" * 32,
                ChatSessionIds(tmp_path / "other.key").issue()]:
        with pytest.raises(ChatSessionError):
            ids.validate(bad)
    pid = permanent_session_id(first, "entry-1")
    assert pid.startswith(first + "-permanent-") and pid == permanent_session_id(first, "entry-1")
    with pytest.raises(ChatSessionError):
        ids.validate(pid)  # a note's own session is never a conversation the page can open


@pytest.mark.parametrize("mode, size", [(0o644, 32), (0o600, 31)])
def test_a_key_file_that_is_not_private_is_refused(tmp_path: Path, mode: int, size: int) -> None:
    key = tmp_path / "chat_session.key"
    key.write_bytes(b"k" * size)
    os.chmod(key, mode)
    with pytest.raises(ChatSessionError):
        ChatSessionIds(key).issue()


def test_a_symlinked_key_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.write_bytes(b"k" * 32)
    os.chmod(target, 0o600)
    (tmp_path / "chat_session.key").symlink_to(target)
    with pytest.raises((ChatSessionError, OSError)):
        ChatSessionIds(tmp_path / "chat_session.key").issue()


@pytest.mark.parametrize("fields", [
    {"product": "pizza"}, {"style": "loud"}, {"depth": "deep"}, {"cap": 0}, {"cap": 100}, {"cap": True},
    {"cap": 4.0}, {"exclude": ("acme",)}, {"exclude": ("pine", "oak")}, {"exclude": ("oak", "oak")},
    {"exclude": ["oak"]}, {"lasting": "yes"},
])
def test_filters_are_strict(fields: dict[str, Any]) -> None:
    with pytest.raises(ChatSessionError):
        FilterState(**{"product": "captions", **fields})


def test_filters_round_trip_through_a_session_turns_context() -> None:
    state = FilterState("captions", "speakers", cap=4, exclude=("oak", "pine"), lasting=True)
    assert FilterState.from_context(state.to_context()) == state
    assert FilterState.from_dict(state.to_dict()) == state
    for bad in [None, "", "plain text", FILTERS_PREFIX + "{", FILTERS_PREFIX + "[]",
                FILTERS_PREFIX + '{"product":"captions"}', state.to_context() + " " * 400,
                state.to_context().replace('"cap":4', '"cap":"4"')]:
        assert FilterState.from_context(bad) is None
    with pytest.raises(ChatSessionError):
        FilterState.from_dict({**state.to_dict(), "extra": 1})
    turns = [{"context": state.to_context()}, {"context": "harbor-chat-permanent v1 {}"}, {"context": None}]
    assert latest_filters(turns) == state and latest_filters([]) is None
    assert FilterState("contract_review", depth="quick_scan", cap=1).describe() == "quick risk scan, max 1 credit"
    assert FilterState("captions", "basic", exclude=("mint",)).describe() == "basic captions, not Mint"


@pytest.mark.parametrize("state, mentioned, kind, content", [
    (FilterState("captions", cap=3), {"cap"}, "rule", "Workshop captions must stay within 3 credits."),
    (FilterState("captions", cap=3), {"cap"}, "preference", "You prefer workshop captions within 3 credits."),
    (FilterState("contract_review", cap=6), {"cap"}, "rule", "Contract reviews must stay within 6 credits."),
    (FilterState("contract_review", depth="full_review"), {"depth"}, "preference",
     "You prefer full clause reviews for contracts."),
    (FilterState("contract_review", exclude=("willow",)), {"exclude"}, "rule", "Never hire Willow for contract reviews."),
    (FilterState("captions", "basic", cap=2), {"style", "cap"}, "rule",
     "Workshop captions should be basic, without speaker names, within 2 credits."),
])
def test_notes_are_worded_from_fixed_templates(state: FilterState, mentioned: set, kind: str, content: str) -> None:
    note = compose_note(state, mentioned, kind, 0.9)
    assert note is not None and note.content == content and note.section == f"{kind}s"


def test_nothing_specific_or_an_unknown_kind_makes_no_note() -> None:
    assert compose_note(FilterState("captions"), set(), "rule", 0.9) is None
    assert compose_note(FilterState("captions", cap=3), {"cap"}, "goal", 0.9) is None
    assert compose_note(FilterState("captions", cap=3), {"cap"}, "rule", 1.5) is None


def test_the_panel_shows_only_live_rule_and_preference_notes() -> None:
    base = {"id": "n1", "section": "rules", "content": "A rule.", "confidence": 0.8, "helpful_count": 2,
            "harmful_count": 0, "created_at": "2026-12-15T00:00:00+00:00", "context_profile": "qa"}
    assert note_view(base) == {"id": "n1", "kind": "rule", "content": "A rule.", "confidence": 0.8, "helpful": 2,
                               "harmful": 0, "usable": True, "created_at": "2026-12-15T00:00:00+00:00"}
    assert note_view({**base, "confidence": 0.7})["usable"] is False
    for hidden in [{"section": "goals"}, {"expired_at": "2026-12-15"}, {"context_profile": "agent"},
                   {"id": None}, {"content": 5}]:
        assert note_view({**base, **hidden}) is None


def test_only_harbors_own_rule_notes_map_onto_a_correction() -> None:
    from market.chat_session import Correction, rule_correction, speaker_rule_cap

    assert rule_correction("Workshop captions must include speaker names, within 4 credits, never from Oak.") == (
        Correction("captions", "speakers", 4)
    )
    assert rule_correction("Contract reviews must be a full clause review.") == Correction("contract_review", "full", None)
    assert rule_correction("You prefer full clause reviews for contracts, within 5 credits.") == (
        Correction("contract_review", "full", 5)
    )
    assert rule_correction("Contract reviews should be a quick risk scan, within 3 credits.") == (
        Correction("contract_review", "scan", 3)
    )
    assert rule_correction("Workshop captions should be basic, without speaker names.") == Correction("captions", "basic", None)
    for other in [
        "Workshop captions must stay within 3 credits.",  # a budget alone is not a correction
        "Never hire Oak for contract reviews.",
        "Contract reviews must be a full clause review and also something else.",
        "Workshop captions must stay within 3 credits.",
        None,
    ]:
        assert rule_correction(other) is None
    assert speaker_rule_cap("Contract reviews must be a full clause review.") == (False, None)
    assert speaker_rule_cap("Workshop captions must include speaker names.") == (True, None)


def test_grocery_filter_state_per_product_keys_i18_and_notes() -> None:
    from market.chat_session import (
        Correction,
        KEY_FIELD,
        NoteFilters,
        compose_note,
        money,
        parse_note,
        rule_correction,
        SELLER_NAMES,
    )
    from market.groceries import ITEMS, USUAL_LIST
    from market.pins import rule_content

    assert KEY_FIELD == {"captions": "style", "contract_review": "depth", "groceries": "line"}
    assert money("groceries", 60) == "$60"
    assert money("captions", 4) == "4 credits"

    # SD3 / I24: 6 keys for captions & contracts, 8 keys for groceries; mismatches refused.
    cap_d = FilterState("captions", style="speakers", cap=4).to_dict()
    con_d = FilterState("contract_review", depth="full_review", cap=6).to_dict()
    gro_state = FilterState("groceries", line="organic", cap=60, items=USUAL_LIST + ("avocados",))
    gro_d = gro_state.to_dict()
    assert set(cap_d) == {"product", "style", "depth", "cap", "exclude", "lasting"}
    assert set(con_d) == {"product", "style", "depth", "cap", "exclude", "lasting"}
    assert set(gro_d) == {"product", "style", "depth", "cap", "exclude", "lasting", "line", "items"}
    assert FilterState.from_dict(gro_d) == gro_state
    assert gro_state.query == "groceries"
    assert gro_state.describe() == "organic groceries, 8 items, max $60"

    with pytest.raises(ChatSessionError):
        FilterState.from_dict({**cap_d, "line": "not_mentioned", "items": []})
    with pytest.raises(ChatSessionError):
        FilterState.from_dict({k: v for k, v in gro_d.items() if k not in ("line", "items")})
    with pytest.raises(ChatSessionError):
        FilterState("captions", line="organic")
    with pytest.raises(ChatSessionError):
        FilterState("captions", items=("spinach",))
    with pytest.raises(ChatSessionError):
        FilterState("groceries", items=("avocados", "spinach"))  # non-canonical order

    # I18: filter context fits <= 400 chars at schema maximum (12 items, 9 excluded, cap 99, line not_mentioned).
    max_state = FilterState(
        "groceries",
        cap=99,
        exclude=tuple(sorted(SELLER_NAMES)),
        lasting=True,
        line="not_mentioned",
        items=ITEMS,
    )
    ctx = max_state.to_context()
    assert len(ctx) <= 400
    assert FilterState.from_context(ctx) == max_state

    # SD4 / I25 / D10: grocery notes compose and parse back identically, including rule_content.
    n_org = compose_note(FilterState("groceries", line="organic", cap=60), {"line"}, "rule", 0.95)
    assert n_org is not None and n_org.content == "Groceries must be organic."
    assert parse_note(n_org.content) == NoteFilters("groceries", "rule", "organic", None, ())
    assert rule_correction(n_org.content) == Correction("groceries", "organic", None)

    rc = rule_content("groceries", "organic", 60)
    assert rc == "Groceries must be organic, within $60."
    assert parse_note(rc) == NoteFilters("groceries", "rule", "organic", 60, ())
    assert rule_correction(rc) == Correction("groceries", "organic", 60)

    n_excl = compose_note(FilterState("groceries", exclude=("corner",)), {"exclude"}, "rule", 0.95)
    assert n_excl is not None and n_excl.content == "Never hire Corner for groceries."
    assert parse_note(n_excl.content) == NoteFilters("groceries", "rule", "not_mentioned", None, ("corner",))

    # Wrong currency unit on grocery note is rejected.
    assert parse_note("Groceries must be organic, within 60 credits.") is None
