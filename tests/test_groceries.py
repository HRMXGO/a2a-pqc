from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from market.groceries import (
    GROCERY_SELLERS,
    GROCERY_SERVICE,
    ITEMS,
    LINE_LABELS,
    NEVER_STOCKED,
    SEED_RE,
    STORES,
    USUAL_LIST,
    WEEKS,
    ItemEdit,
    Quote,
    canonical_items,
    flyer,
    parse_items,
    parse_line,
    price_order,
    quote,
    render_receipt_text,
    week_of,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
ALL_OFFERS = tuple(offer_id for tiers in GROCERY_SELLERS.values() for offer_id in tiers)
OFFER_STORE = {
    offer_id: sid for sid, tiers in GROCERY_SELLERS.items() for offer_id in tiers
}
OFFER_LINE = {
    offer_id: line for tiers in GROCERY_SELLERS.values() for offer_id, (line, _) in tiers.items()
}

HEX_SEED_ST = st.text(alphabet="0123456789abcdef", min_size=16, max_size=16)
SEED_ST = st.one_of(st.just("demo"), HEX_SEED_ST)
WANTED_ST = st.lists(st.sampled_from(ITEMS), min_size=1, max_size=len(ITEMS), unique=True)


def test_constants_and_i22_delivery_grows_with_distance() -> None:
    assert GROCERY_SERVICE == "Grocery delivery"
    assert len(ITEMS) == 12
    assert USUAL_LIST == (
        "spinach", "carrots", "broccoli", "tomatoes", "apples", "bananas", "strawberries",
    )
    assert WEEKS == 4
    assert SEED_RE.fullmatch("demo")
    assert SEED_RE.fullmatch("0123456789abcdef")
    assert not SEED_RE.fullmatch("0123456789ABCDEF")
    assert not SEED_RE.fullmatch("short")
    assert LINE_LABELS == {"conventional": "Conventional produce", "organic": "Organic produce"}
    assert NEVER_STOCKED == {"G4": frozenset({"avocados"})}

    ordered = sorted(STORES.values(), key=lambda s: s.distance_tenths)
    assert [(s.distance_tenths, s.delivery) for s in ordered] == [
        (11, 3), (25, 5), (42, 7), (98, 14),
    ]
    for a, b in zip(ordered, ordered[1:]):
        assert a.distance_tenths < b.distance_tenths
        assert a.delivery < b.delivery


def test_data_groceries_txt_matches_catalog() -> None:
    lines = (REPO_ROOT / "data" / "groceries.txt").read_text(encoding="utf-8").splitlines()
    assert lines == [
        "G1 Corner offers conventional groceries, 4.2 miles away, delivery 7 dollars.",
        "G2 Greenleaf offers conventional groceries, 1.1 miles away, delivery 3 dollars.",
        "G3 Greenleaf offers organic groceries, 1.1 miles away, delivery 3 dollars.",
        "G4 Harvest offers organic groceries, 2.5 miles away, delivery 5 dollars.",
        "G5 Valley offers organic groceries, 9.8 miles away, delivery 14 dollars.",
        "B3 Harbor needs conventional or organic groceries within 60 dollars a week, delivery included.",
    ]


def _demo_quote(offer_id: str, week: int, wanted: tuple[str, ...]) -> Quote:
    sid = OFFER_STORE[offer_id]
    return quote(flyer("demo", offer_id), STORES[sid].delivery, week, wanted)


def test_demo_flyer_week1_and_week2_sums() -> None:
    # Week 1, 7 items (BRIEF A2)
    expected_w1 = {
        "G1": (38, 7, 45),
        "G2": (46, 3, 49),
        "G3": (52, 3, 55),
        "G4": (52, 5, 57),
        "G5": (44, 14, 58),
    }
    for oid, (sub, deliv, total) in expected_w1.items():
        q = _demo_quote(oid, 1, USUAL_LIST)
        assert (q.subtotal, q.delivery, q.total) == (sub, deliv, total)
        assert q.items == USUAL_LIST
        assert q.missing == ()

    # Week 2, 7 items (A3b / A4)
    expected_w2_7 = {
        "G1": (38, 7, 45),
        "G2": (39, 3, 42),
        "G3": (46, 3, 49),
        "G4": (50, 5, 55),
        "G5": (44, 14, 58),
    }
    for oid, (sub, deliv, total) in expected_w2_7.items():
        q = _demo_quote(oid, 2, USUAL_LIST)
        assert (q.subtotal, q.delivery, q.total) == (sub, deliv, total)
        assert q.items == USUAL_LIST
        assert q.missing == ()

    # Week 2, 8 items including avocados (A7)
    eight = USUAL_LIST + ("avocados",)
    expected_w2_8 = {
        "G1": (42, 7, 49, ()),
        "G2": (43, 3, 46, ()),
        "G3": (52, 3, 55, ()),
        "G4": (50, 5, 55, ("avocados",)),
        "G5": (49, 14, 63, ()),
    }
    for oid, (sub, deliv, total, missing) in expected_w2_8.items():
        q = _demo_quote(oid, 2, eight)
        assert (q.subtotal, q.delivery, q.total, q.missing) == (sub, deliv, total, missing)
        assert len(q.items) == 8 - len(missing)


def test_flyer_validation_caching_and_weeks_3_4() -> None:
    f1 = flyer("demo", "G3")
    f2 = flyer("demo", "G3")
    assert f1 is f2
    assert len(f1) == WEEKS
    assert all(len(row) == len(ITEMS) for row in f1)
    # Harvest never stocks avocados in any week, including generated weeks 3-4.
    av_idx = ITEMS.index("avocados")
    assert all(row[av_idx] is None for row in flyer("demo", "G4"))
    with pytest.raises(ValueError):
        flyer("bad-seed", "G1")
    with pytest.raises(ValueError):
        flyer("demo", "M1")


def test_quote_canonical_order_and_errors() -> None:
    q = quote(flyer("demo", "G4"), STORES["harvest"].delivery, 2, ["avocados", "apples", "spinach", "apples"])
    assert q.items == ("spinach", "apples")
    assert q.missing == ("avocados",)
    assert q.lines == (("spinach", 8), ("apples", 9))
    assert q.subtotal == 17
    assert q.delivery == 5
    assert q.total == 22
    assert q.to_dict() == {
        "week": 2,
        "items": ["spinach", "apples"],
        "missing": ["avocados"],
        "lines": [["spinach", 8], ["apples", 9]],
        "subtotal": 17,
        "delivery": 5,
        "total": 22,
    }

    # Out-of-stock single item
    q_empty = quote(flyer("demo", "G4"), 5, 1, ["avocados"])
    assert q_empty.items == ()
    assert q_empty.missing == ("avocados",)
    assert q_empty.subtotal == 0
    assert q_empty.total == 5

    with pytest.raises(ValueError):
        quote(flyer("demo", "G1"), 7, 0, ["spinach"])
    with pytest.raises(ValueError):
        quote(flyer("demo", "G1"), 7, 5, ["spinach"])
    with pytest.raises(ValueError):
        quote(flyer("demo", "G1"), 7, True, ["spinach"])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        quote(flyer("demo", "G1"), -1, 1, ["spinach"])
    with pytest.raises(ValueError):
        quote(flyer("demo", "G1")[:2], 7, 1, ["spinach"])
    with pytest.raises(ValueError):
        quote(((1, 2),) * 4, 7, 1, ["spinach"])
    with pytest.raises(ValueError):
        canonical_items(["spinach", "mango"])
    with pytest.raises(ValueError):
        canonical_items([123])  # type: ignore[list-item]


def test_price_order_ok_and_declines() -> None:
    code, receipt = price_order("demo", "G3", {"week": 2, "items": list(USUAL_LIST) + ["avocados"], "total": 55})
    assert code is None
    assert receipt == {
        "week": 2,
        "lines": [
            ["spinach", 7], ["carrots", 4], ["broccoli", 6], ["tomatoes", 7],
            ["apples", 8], ["bananas", 4], ["strawberries", 10], ["avocados", 6],
        ],
        "delivery": 3,
        "total": 55,
    }

    # Price mismatch
    assert price_order("demo", "G3", {"week": 2, "items": list(USUAL_LIST) + ["avocados"], "total": 54}) == (
        "price_mismatch", None,
    )
    # Out of stock -> invalid_terms
    assert price_order("demo", "G4", {"week": 2, "items": ["spinach", "avocados"], "total": 13}) == (
        "invalid_terms", None,
    )
    # Unknown offer
    with pytest.raises(ValueError):
        price_order("demo", "M1", {"week": 1, "items": ["spinach"], "total": 10})


def test_render_receipt_text_no_credits() -> None:
    _, receipt = price_order("demo", "G3", {"week": 2, "items": ["spinach", "avocados"], "total": 16})
    assert receipt is not None
    txt = render_receipt_text(receipt, company="Greenleaf Market", mode="organic")
    assert "Greenleaf Market" in txt
    assert "Week 2" in txt
    assert "Organic produce" in txt
    assert "spinach" in txt and "$7" in txt
    assert "avocados" in txt and "$6" in txt
    assert "Delivery" in txt and "$3" in txt
    assert "Total" in txt and "$16" in txt
    assert "credit" not in txt.casefold()


def test_week_of() -> None:
    assert [week_of(n) for n in range(6)] == [1, 2, 3, 4, 1, 2]
    with pytest.raises(ValueError):
        week_of(-1)
    with pytest.raises(ValueError):
        week_of(True)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Veggies and fruit for the week, under $60", ItemEdit(True, (), (), ())),
        ("Fruit and vegetables for the week", ItemEdit(True, (), (), ())),
        ("Same list, plus avocados. Under $60.", ItemEdit(True, (), ("avocados",), ())),
        ("Same list and avocados", ItemEdit(True, (), ("avocados",), ())),
        ("Same list, plus avocados and oranges, without strawberries",
         ItemEdit(True, (), ("avocados", "oranges"), ("strawberries",))),
        ("no avocados", ItemEdit(False, (), (), ("avocados",))),
        ("without strawberries", ItemEdit(False, (), (), ("strawberries",))),
        ("minus onions, drop carrots, skip bananas, remove tomatoes",
         ItemEdit(False, (), (), ("carrots", "tomatoes", "bananas", "onions"))),
        ("add avocado and lettuce, also orange", ItemEdit(False, (), ("avocados", "lettuce", "oranges"), ())),
        ("apples and bananas", ItemEdit(False, ("apples", "bananas"), (), ())),
        ("From now on, my groceries need to be organic.", ItemEdit(True, (), (), ())),
        ("My groceries: apples and spinach", ItemEdit(False, ("spinach", "apples"), (), ())),
        ("Wait, none of this is organic.", ItemEdit(False, (), (), ())),
        ("the usual without the strawberries", ItemEdit(True, (), (), ("strawberries",))),
        ("the list, no avocados or onions", ItemEdit(True, (), (), ("avocados", "onions"))),
        ("not organic, just tomato and potato", ItemEdit(False, ("tomatoes", "potatoes"), (), ())),
    ],
)
def test_parse_items(text: str, expected: ItemEdit) -> None:
    assert parse_items(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("organic groceries", "organic"),
        ("From now on, my groceries need to be organic.", "organic"),
        ("Wait, none of this is organic.", "organic"),
        ("not organic", "not_mentioned"),
        ("non-organic", "not_mentioned"),
        ("non organic produce", "not_mentioned"),
        ("no organic needed", "not_mentioned"),
        ("without organic", "not_mentioned"),
        ("doesn't need to be organic", "not_mentioned"),
        ("don't need to be organic", "not_mentioned"),
        ("does not need to be organic", "not_mentioned"),
        ("not Valley Organics", "not_mentioned"),
        ("Veggies and fruit for the week, under $60", "not_mentioned"),
        ("I got non-organic before, now I want organic", "organic"),
    ],
)
def test_parse_line(text: str, expected: str) -> None:
    assert parse_line(text) == expected


@settings(max_examples=120, deadline=None)
@given(seed=SEED_ST, offer_id=st.sampled_from(ALL_OFFERS), week=st.integers(1, WEEKS), wanted=WANTED_ST)
def test_property_i14_quote_total_and_price_order(
    seed: str, offer_id: str, week: int, wanted: list[str],
) -> None:
    sid = OFFER_STORE[offer_id]
    delivery = STORES[sid].delivery
    q = quote(flyer(seed, offer_id), delivery, week, wanted)
    assert q.total == sum(price for _, price in q.lines) + q.delivery
    assert q.subtotal == sum(price for _, price in q.lines)
    assert set(q.items) | set(q.missing) == set(wanted)
    assert not (set(q.items) & set(q.missing))
    assert q.items == tuple(i for i in ITEMS if i in q.items)
    for _, price in q.lines:
        assert 1 <= price <= 20


@settings(max_examples=120, deadline=None)
@given(seed=SEED_ST)
def test_property_i21_valley_never_dearer_than_other_organic(seed: str) -> None:
    g5 = flyer(seed, "G5")
    for other_id in ("G3", "G4"):
        other = flyer(seed, other_id)
        for w in range(WEEKS):
            for idx in range(len(ITEMS)):
                p_valley = g5[w][idx]
                p_other = other[w][idx]
                if p_valley is not None and p_other is not None:
                    assert p_valley <= p_other


@settings(max_examples=120, deadline=None)
@given(
    seed=SEED_ST,
    week=st.integers(1, WEEKS),
    wanted=WANTED_ST,
    cap=st.integers(1, 99),
    require_organic=st.booleans(),
)
def test_property_i12_i16_i17_pure_ranking_invariants(
    seed: str, week: int, wanted: list[str], cap: int, require_organic: bool,
) -> None:
    rows = []
    for oid in ALL_OFFERS:
        sid = OFFER_STORE[oid]
        line = OFFER_LINE[oid]
        q = quote(flyer(seed, oid), STORES[sid].delivery, week, wanted)
        eligible = (
            (not require_organic or line == "organic")
            and q.total <= cap
            and bool(q.items)
        )
        key = (not eligible, -len(q.items), q.total, STORES[sid].distance_tenths, sid, oid)
        rows.append((key, eligible, oid, line, q))
    rows.sort(key=lambda r: r[0])
    # Keys are strictly unique (total order, I12).
    assert len({r[0] for r in rows}) == len(rows)
    eligible_rows = [r for r in rows if r[1]]
    if eligible_rows:
        winner = rows[0]
        assert winner[1] is True
        assert winner == min(eligible_rows, key=lambda r: r[0])
        if require_organic:
            assert winner[3] == "organic"  # I16
        assert winner[4].total <= cap  # I17


def test_i10_seeded_catalog_independent_of_pythonhashseed() -> None:
    code = (
        "import json; "
        "from market.groceries import flyer, GROCERY_SELLERS; "
        "offers = [o for t in GROCERY_SELLERS.values() for o in t]; "
        "out = {s: {o: flyer(s, o) for o in offers} for s in ('demo', 'a1b2c3d4e5f60718')}; "
        "print(json.dumps(out, sort_keys=True))"
    )
    outputs = []
    for hash_seed in ("0", "1"):
        env = dict(os.environ, PYTHONHASHSEED=hash_seed, PYTHONPATH=str(REPO_ROOT))
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True, text=True, check=True, env=env, cwd=str(REPO_ROOT),
        )
        outputs.append(proc.stdout)
    assert outputs[0] == outputs[1]
    parsed = json.loads(outputs[0])
    assert set(parsed) == {"demo", "a1b2c3d4e5f60718"}
