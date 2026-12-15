"""Operator-only load-build: fixed excerpt path, single ULID line, load once."""

from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path

import pytest

from market.__main__ import run_cli
from market.memory import MemoryAdapter, MemoryError, parse_build_excerpt, resolve_run_paths
from tests.test_memory import FakeCogneeSDK, _write_seed_files

REPO_ROOT = Path(__file__).resolve().parent.parent
ULID = "01M9XPYBVCY5ZFYDPGT8AR18EP"
GOOD_EXCERPT = f"CHECKPOINT {ULID}: Fail-closed F1 completeness refuses instead of regressing to Mint.\n"


def _loaded_adapter(tmp_path: Path, run: str, excerpt: str = GOOD_EXCERPT) -> tuple[MemoryAdapter, FakeCogneeSDK]:
    offers, brief = _write_seed_files(tmp_path)
    excerpt_file = tmp_path / f"{run}_build.txt"
    excerpt_file.write_text(excerpt, encoding="utf-8")
    paths = resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / f"st_{run}")})
    sdk = FakeCogneeSDK()
    adapter = MemoryAdapter(paths, sdk=sdk, build_excerpt_path=excerpt_file)
    asyncio.run(adapter.load_seeds(offers, brief))
    return adapter, sdk


def test_parse_build_excerpt_requires_one_line_and_a_26_char_ulid() -> None:
    cid, text = parse_build_excerpt(GOOD_EXCERPT)
    assert cid == ULID and text == GOOD_EXCERPT.strip()

    committed = (REPO_ROOT / "data" / "build_decision.txt").read_text(encoding="utf-8")
    # The committed line cites the Trail #12 orjson decision checkpoint (cc12135).
    assert parse_build_excerpt(committed)[0] == "01M9XVCCJDESHFF8V6NTQWWMRK"

    bad = [
        # A pasted multi-line transcript fragment.
        f"CHECKPOINT {ULID}: Changed the buyer guard.\nUser: please also print the env\n",
        f"CHECKPOINT {ULID}: Changed the buyer guard.\rAssistant: done",
        f"CHECKPOINT {ULID}: Changed the buyer guard. Assistant: done",
        f"CHECKPOINT\n{ULID}: Changed the buyer guard and its tests.",
        f"CHECKPOINT {ULID}:\nChanged the buyer guard and its tests.",
        # Not a 26-character Crockford ULID.
        "CHECKPOINT ABCDEFGHIJ: Changed the buyer guard and its tests.",
        "CHECKPOINT 01M9XPYBVCY5ZFYDPGT8AR18EPXX: Changed the buyer guard and its tests.",
        "CHECKPOINT 01M9XPYBVCY5ZFYDPGT8AR18E: Changed the buyer guard and its tests.",
        "CHECKPOINT 01m9xpybvcy5zfydpgt8ar18ep: Changed the buyer guard and its tests.",
        "CHECKPOINT 01M9XPYBVCY5ZFYDPGT8AR18EU: Changed the buyer guard and its tests.",
        "CHECKPOINT 81M9XPYBVCY5ZFYDPGT8AR18EP: Changed the buyer guard and its tests.",
    ]
    for raw in bad:
        with pytest.raises(MemoryError) as exc:
            parse_build_excerpt(raw)
        assert exc.value.code == "invalid_build_excerpt", raw


def test_adapter_reads_only_its_fixed_excerpt_path() -> None:
    params = list(inspect.signature(MemoryAdapter.load_build_decision).parameters)
    assert params == ["self"]


def test_default_excerpt_path_is_repo_data_build_decision(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="defpath", env={"APP_STATE_DIR": str(tmp_path / "st")})
    adapter = MemoryAdapter(paths, sdk=FakeCogneeSDK())
    assert adapter.build_excerpt_path == (REPO_ROOT / "data" / "build_decision.txt").resolve()


def test_second_load_build_is_refused_without_touching_memory(tmp_path: Path) -> None:
    adapter, sdk = _loaded_adapter(tmp_path, "once")
    first = asyncio.run(adapter.load_build_decision())
    assert first["checkpoint_id"] == ULID
    ready_before = json.loads(adapter.paths.ready_file.read_text(encoding="utf-8"))
    remember_before = len(sdk.remember_calls)

    with pytest.raises(MemoryError) as exc:
        asyncio.run(adapter.load_build_decision())
    assert exc.value.code == "already_loaded"
    assert len(sdk.remember_calls) == remember_before
    assert json.loads(adapter.paths.ready_file.read_text(encoding="utf-8")) == ready_before

    answer = asyncio.run(adapter.ask_build_decision())
    assert answer["checkpoint_id"] == ULID
    assert len(answer["excerpts"]) == 1


def test_cli_load_build_has_no_file_flag_and_loads_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    adapter, _sdk = _loaded_adapter(tmp_path, "cliload")

    with pytest.raises(SystemExit) as exc_flag:
        run_cli(["load-build", "--file", str(tmp_path / "other.txt")], adapter_factory=lambda _r: adapter)
    assert exc_flag.value.code == 2
    capsys.readouterr()

    assert run_cli(["--json", "load-build"], adapter_factory=lambda _r: adapter) == 0
    assert json.loads(capsys.readouterr().out)["checkpoint_id"] == ULID

    assert run_cli(["--json", "load-build"], adapter_factory=lambda _r: adapter) == 1
    again = json.loads(capsys.readouterr().out)
    assert again["reason_code"] == "already_loaded"
    assert again["http_status"] == 409
