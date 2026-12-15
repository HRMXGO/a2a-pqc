from __future__ import annotations

import asyncio
import json
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from market.buyer import BUILD_DATASET, OFFERS_DATASET, RULES_DATASET
from market.memory import (
    BUILD_QUESTION,
    EXPECTED_PROVIDER,
    MemoryAdapter,
    MemoryError,
    check_provider_config,
    configure_cognee_env,
    parse_build_excerpt,
    resolve_run_paths,
    validate_run_name,
)


@dataclass
class FakeRememberResult:
    status: str = "completed"
    dataset_id: str | None = None
    dataset_name: str | None = None
    error: str | None = None
    after_run_error: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class FakeRecallEntry:
    source: str
    text: str
    kind: str = "chunk"
    search_type: str = "CHUNKS"
    dataset_id: str | None = None
    dataset_name: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    score: float | None = 0.95
    status: str | None = None
    error_message: str | None = None


class FakeSearchType:
    CHUNKS = "CHUNKS"
    GRAPH_COMPLETION = "GRAPH_COMPLETION"


class FakeCogneeSDK:
    SearchType = FakeSearchType

    def __init__(self) -> None:
        self.datasets_by_name: dict[str, UUID] = {}
        self.records_by_dataset: dict[UUID, list[str]] = {}
        self.remember_calls: list[dict[str, Any]] = []
        self.recall_calls: list[dict[str, Any]] = []
        self.fail_remember_on: str | None = None
        self.force_same_uuid: bool = False
        self.marker_attempts_remaining: int = 0
        self.omit_record_prefix: str | None = None
        self.inject_foreign_dataset: bool = False
        self.include_graph_edges: bool = True
        self.recall_delay_s: float = 0.0
        self.raise_on_recall: Exception | None = None

    async def remember(
        self,
        data: str,
        dataset_name: str = "main_dataset",
        *,
        dataset_id: UUID | None = None,
        run_in_background: bool = False,
        self_improvement: bool = True,
        **kwargs: Any,
    ) -> FakeRememberResult:
        self.remember_calls.append(
            {
                "data": data,
                "dataset_name": dataset_name,
                "dataset_id": dataset_id,
                "run_in_background": run_in_background,
                "self_improvement": self_improvement,
                "kwargs": kwargs,
            }
        )
        if self.fail_remember_on and self.fail_remember_on in data:
            return FakeRememberResult(
                status="errored",
                dataset_id=str(dataset_id) if dataset_id else None,
                dataset_name=dataset_name,
                error="synthetic write failure",
            )
        if dataset_id is not None:
            ds_uuid = dataset_id
        elif self.force_same_uuid and self.datasets_by_name:
            ds_uuid = next(iter(self.datasets_by_name.values()))
        else:
            ds_uuid = self.datasets_by_name.setdefault(dataset_name, uuid4())
        self.datasets_by_name.setdefault(dataset_name, ds_uuid)
        self.records_by_dataset.setdefault(ds_uuid, []).append(data)
        return FakeRememberResult(
            status="completed",
            dataset_id=str(ds_uuid),
            dataset_name=dataset_name,
            items=[{"id": str(uuid4())}],
        )

    async def recall(
        self,
        query_text: str,
        query_type: Any = None,
        *,
        dataset_ids: list[UUID] | None = None,
        scope: str | None = None,
        top_k: int = 15,
        only_context: bool = False,
        include_references: bool = False,
        **kwargs: Any,
    ) -> list[FakeRecallEntry]:
        self.recall_calls.append(
            {
                "query_text": query_text,
                "query_type": query_type,
                "dataset_ids": list(dataset_ids or []),
                "scope": scope,
                "top_k": top_k,
                "only_context": only_context,
                "include_references": include_references,
            }
        )
        if self.recall_delay_s > 0:
            await asyncio.sleep(self.recall_delay_s)
        if self.raise_on_recall is not None:
            raise self.raise_on_recall
        if self.marker_attempts_remaining > 0 and query_type == FakeSearchType.CHUNKS:
            self.marker_attempts_remaining -= 1
            return [
                FakeRecallEntry(
                    source="system",
                    text="warming up",
                    status="warming_up",
                )
            ]

        name_by_uuid = {v: k for k, v in self.datasets_by_name.items()}
        entries: list[FakeRecallEntry] = []

        if query_type == FakeSearchType.GRAPH_COMPLETION:
            for ds_uuid in dataset_ids or []:
                ds_name = name_by_uuid.get(ds_uuid, "unknown")
                evidence = []
                if self.include_graph_edges:
                    evidence = [
                        {
                            "kind": "graph_edge",
                            "artifact_id": f"edge-{ds_name}-1",
                            "role": "used_as_context",
                            "dataset_id": str(ds_uuid),
                            "source_node_id": f"{ds_name}:harbor",
                            "target_node_id": f"{ds_name}:webvtt",
                            "relationship_name": "requires" if "rules" in ds_name else "offers",
                            "label": "caption rule" if "rules" in ds_name else "caption offer",
                        }
                    ]
                entries.append(
                    FakeRecallEntry(
                        source="graph",
                        kind="graph_completion",
                        search_type="GRAPH_COMPLETION",
                        text="context prompt omitted from display",
                        dataset_id=str(ds_uuid),
                        dataset_name=ds_name,
                        metadata={"evidence": evidence},
                    )
                )
            return entries

        for ds_uuid in dataset_ids or []:
            ds_name = name_by_uuid.get(ds_uuid, "unknown")
            for idx, rec in enumerate(self.records_by_dataset.get(ds_uuid, [])):
                if self.omit_record_prefix and rec.startswith(self.omit_record_prefix):
                    continue
                entries.append(
                    FakeRecallEntry(
                        source="graph",
                        kind="chunk",
                        search_type="CHUNKS",
                        text=rec,
                        dataset_id=str(ds_uuid),
                        dataset_name=ds_name,
                        metadata={
                            "data_id": f"data-{ds_name}-{idx}",
                            "chunk_id": f"chunk-{ds_name}-{idx}",
                            "document_name": f"{ds_name}.txt",
                        },
                    )
                )
        if self.inject_foreign_dataset:
            entries.append(
                FakeRecallEntry(
                    source="graph",
                    kind="chunk",
                    search_type="CHUNKS",
                    text="M1 Mint offers basic WebVTT for 2 credits.",
                    dataset_id=str(uuid4()),
                    dataset_name="foreign_dataset",
                )
            )
        return entries


def _write_seed_files(tmp_path: Path) -> tuple[Path, Path]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    offers = data_dir / "offers.txt"
    brief = data_dir / "brief.txt"
    offers.write_text(
        "M1 Mint offers basic WebVTT for 2 credits.\n"
        "P1 Pine offers speakers WebVTT for 4 credits.\n",
        encoding="utf-8",
    )
    brief.write_text(
        "B1 Harbor needs basic WebVTT within 5 credits.\n",
        encoding="utf-8",
    )
    return offers, brief


def test_run_name_and_paths_append_once_and_set_private_modes(tmp_path: Path) -> None:
    assert validate_run_name("stage") == "stage"
    assert validate_run_name("run01") == "run01"
    for bad in ("", "STAGE", "../escape", "has_underscore", "a" * 25, "a b"):
        with pytest.raises(MemoryError):
            validate_run_name(bad)

    base_env = {
        "APP_STATE_DIR": str(tmp_path / "state"),
        "SYSTEM_ROOT_DIRECTORY": str(tmp_path / "state" / "cognee" / "system"),
        "DATA_ROOT_DIRECTORY": str(tmp_path / "state" / "cognee" / "data" / "demo1"),
        "CACHE_ROOT_DIRECTORY": str(tmp_path / "state" / "cognee" / "cache"),
        "COGNEE_LOGS_DIR": str(tmp_path / "state" / "cognee" / "logs"),
    }
    paths = resolve_run_paths(run="demo1", env=base_env)
    assert paths.system_root == (tmp_path / "state" / "cognee" / "system" / "demo1").resolve()
    # Already ends with demo1 -> must not double append
    assert paths.data_root == (tmp_path / "state" / "cognee" / "data" / "demo1").resolve()
    assert paths.run_dir == (tmp_path / "state" / "demo1").resolve()
    assert paths.cognee_env_file.is_file()
    assert stat.S_IMODE(paths.run_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(paths.cognee_env_file.stat().st_mode) == 0o600


def test_configure_cognee_env_sets_provider_and_rejects_unsafe_overrides(tmp_path: Path) -> None:
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text("LLM_API_KEY=sk-ant-synthetic-test-value\n", encoding="utf-8")
    paths = resolve_run_paths(run="probe", env={"APP_STATE_DIR": str(tmp_path / "st")})

    target_env: dict[str, str] = {}
    status = configure_cognee_env(paths, environ=target_env, dotenv_path=dotenv_file)
    assert status["has_llm_api_key"] is True
    assert status["provider_valid"] is True
    assert "sk-ant-synthetic-test-value" not in json.dumps(status)
    assert target_env["LLM_PROVIDER"] == "anthropic"
    assert target_env["LLM_MODEL"] == "anthropic/claude-opus-5-5"
    assert target_env["EMBEDDING_PROVIDER"] == "fastembed"
    assert target_env["EMBEDDING_MODEL"] == "sentence-transformers/all-MiniLM-L6-v2"
    assert target_env["EMBEDDING_DIMENSIONS"] == "384"
    assert target_env["COGNEE_ENV_FILE"] == str(paths.cognee_env_file)
    assert target_env["TELEMETRY_DISABLED"] == "1"
    assert target_env["CACHING"] == "false"
    assert target_env["IMPROVE_AUTO_ENABLED"] == "false"

    # Missing key fails closed
    with pytest.raises(MemoryError) as exc:
        configure_cognee_env(paths, environ={}, dotenv_path=tmp_path / "missing.env")
    assert exc.value.code == "missing_api_key"

    # Rejects SSLKEYLOGFILE and remote COGNEE_API_URL
    with pytest.raises(MemoryError) as exc2:
        configure_cognee_env(
            paths,
            environ={"SSLKEYLOGFILE": "/tmp/keys.log", "LLM_API_KEY": "k"},
            dotenv_path=None,
        )
    assert exc2.value.code == "unsafe_env"

    with pytest.raises(MemoryError) as exc3:
        configure_cognee_env(
            paths,
            environ={"COGNEE_API_URL": "https://example.invalid", "LLM_API_KEY": "k"},
            dotenv_path=None,
        )
    assert exc3.value.code == "unsafe_env"

    # Boolean config check never exposes secrets
    flags = check_provider_config(environ={"LLM_API_KEY": "secret"}, dotenv_path=None)
    assert flags == {
        "has_llm_api_key": True,
        "llm_provider": "anthropic",
        "llm_model": "anthropic/claude-opus-5-5",
        "embedding_provider": "fastembed",
        "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
        "embedding_dimensions": 384,
    }


def test_load_recall_feedback_and_cutoff_end_to_end_offline(tmp_path: Path) -> None:
    offers_file, brief_file = _write_seed_files(tmp_path)
    paths = resolve_run_paths(run="p2test", env={"APP_STATE_DIR": str(tmp_path / "st")})
    sdk = FakeCogneeSDK()
    adapter = MemoryAdapter(paths, sdk=sdk)

    # Recall before load fails closed
    with pytest.raises(MemoryError) as exc_unloaded:
        asyncio.run(adapter.recall_evidence())
    assert exc_unloaded.value.code == "not_loaded"

    # Load seeds
    load_res = asyncio.run(adapter.load_seeds(offers_file, brief_file))
    assert load_res["status"] == "loaded"
    assert load_res["offers_dataset_id"] != load_res["rules_dataset_id"]
    assert load_res["graph_status"] == "verified_evidence_edges"
    assert len(sdk.remember_calls) == 3
    for call in sdk.remember_calls:
        assert call["run_in_background"] is False
        assert call["self_improvement"] is False
        assert "session_id" not in call["kwargs"]

    # ready.json contains NO prices, seller names, or raw evidence
    ready_raw = paths.ready_file.read_text(encoding="utf-8")
    assert "Mint" not in ready_raw and "Pine" not in ready_raw and "WebVTT" not in ready_raw
    assert stat.S_IMODE(paths.ready_file.stat().st_mode) == 0o600

    # Repeated load refuses
    with pytest.raises(MemoryError) as exc_dup:
        asyncio.run(adapter.load_seeds(offers_file, brief_file))
    assert exc_dup.value.code == "already_loaded"

    # Fresh recall selects Mint at 2 and returns graph links
    recalled = asyncio.run(adapter.recall_evidence())
    assert recalled["decision"]["selected"]["seller_id"] == "mint"
    assert recalled["decision"]["selected"]["credits"] == 2
    assert len(recalled["evidence"]["excerpts"]) == 3
    assert len(recalled["evidence"]["graph_links"]) >= 2
    assert recalled["evidence"]["graph_status"] == "verified_evidence_edges"

    # Warm-up marker succeeds on single retry
    sdk.marker_attempts_remaining = 1
    recalled_retry = asyncio.run(adapter.recall_evidence())
    assert recalled_retry["decision"]["selected"]["seller_id"] == "mint"

    # Two consecutive markers fail closed
    sdk.marker_attempts_remaining = 2
    with pytest.raises(MemoryError) as exc_marker:
        asyncio.run(adapter.recall_evidence())
    assert exc_marker.value.code == "memory_unavailable"
    sdk.marker_attempts_remaining = 0

    # Reversible cutoff blocks recall without deleting store
    adapter.set_cutoff(True)
    calls_before = len(sdk.recall_calls)
    with pytest.raises(MemoryError) as exc_cut:
        asyncio.run(adapter.recall_evidence())
    assert exc_cut.value.code == "memory_disconnected"
    assert len(sdk.recall_calls) == calls_before
    assert paths.ready_file.is_file()

    # Restore cutoff -> recall succeeds again
    adapter.set_cutoff(False)
    restored = asyncio.run(adapter.recall_evidence())
    assert restored["decision"]["selected"]["seller_id"] == "mint"

    # Record speaker correction at cap 5 -> Pine wins
    fb = asyncio.run(adapter.record_feedback("speakers", 5))
    assert fb["mutated"] is True
    assert fb["decision"]["selected"]["seller_id"] == "pine"
    assert fb["decision"]["selected"]["credits"] == 4

    # Repeating identical feedback is a verified no-op (no remember call)
    rem_before = len(sdk.remember_calls)
    fb_repeat = asyncio.run(adapter.record_feedback("speakers", 5))
    assert fb_repeat["mutated"] is False
    assert len(sdk.remember_calls) == rem_before

    # Conflicting correction cap refuses without mutation
    with pytest.raises(MemoryError) as exc_conflict:
        asyncio.run(adapter.record_feedback("speakers", 3))
    assert exc_conflict.value.code == "conflicting_correction"
    assert len(sdk.remember_calls) == rem_before


def test_negative_recall_and_write_guards(tmp_path: Path) -> None:
    offers_file, brief_file = _write_seed_files(tmp_path)

    # Same UUID across domains fails closed on load
    paths_same = resolve_run_paths(run="sameuuid", env={"APP_STATE_DIR": str(tmp_path / "s1")})
    sdk_same = FakeCogneeSDK()
    sdk_same.force_same_uuid = True
    with pytest.raises(MemoryError) as exc_same:
        asyncio.run(MemoryAdapter(paths_same, sdk=sdk_same).load_seeds(offers_file, brief_file))
    assert exc_same.value.code == "dataset_isolation_error"
    assert not paths_same.ready_file.exists()

    # Write failure during feedback leaves ready.json removed so reads fail closed
    paths_fb = resolve_run_paths(run="fbfail", env={"APP_STATE_DIR": str(tmp_path / "s2")})
    sdk_fb = FakeCogneeSDK()
    adapter_fb = MemoryAdapter(paths_fb, sdk=sdk_fb)
    asyncio.run(adapter_fb.load_seeds(offers_file, brief_file))
    sdk_fb.fail_remember_on = "F1"
    with pytest.raises(MemoryError) as exc_wf:
        asyncio.run(adapter_fb.record_feedback("speakers", 5))
    assert exc_wf.value.code == "memory_write_failed"
    assert not paths_fb.ready_file.exists()
    with pytest.raises(MemoryError) as exc_after:
        asyncio.run(adapter_fb.recall_evidence())
    assert exc_after.value.code == "not_loaded"

    # Missing record (omitted F1) fails closed on recall
    paths_omit = resolve_run_paths(run="omit", env={"APP_STATE_DIR": str(tmp_path / "s3")})
    sdk_omit = FakeCogneeSDK()
    adapter_omit = MemoryAdapter(paths_omit, sdk=sdk_omit)
    asyncio.run(adapter_omit.load_seeds(offers_file, brief_file))
    asyncio.run(adapter_omit.record_feedback("speakers", 5))
    sdk_omit.omit_record_prefix = "F1"
    with pytest.raises(MemoryError) as exc_omit:
        asyncio.run(adapter_omit.recall_evidence())
    assert exc_omit.value.code == "incomplete_evidence"
    sdk_omit.omit_record_prefix = None

    # Foreign dataset entry rejected
    sdk_omit.inject_foreign_dataset = True
    with pytest.raises(MemoryError) as exc_foreign:
        asyncio.run(adapter_omit.recall_evidence())
    assert exc_foreign.value.code == "unexpected_dataset"
    sdk_omit.inject_foreign_dataset = False

    # Provider drift in ready.json fails closed
    ready_data = json.loads(paths_omit.ready_file.read_text(encoding="utf-8"))
    ready_data["provider"] = dict(EXPECTED_PROVIDER, llm_provider="openai")
    paths_omit.ready_file.write_text(json.dumps(ready_data), encoding="utf-8")
    with pytest.raises(MemoryError) as exc_drift:
        asyncio.run(adapter_omit.recall_evidence())
    assert exc_drift.value.code == "provider_drift"


def test_concurrency_lock_rejects_overlap(tmp_path: Path) -> None:
    offers_file, brief_file = _write_seed_files(tmp_path)
    paths = resolve_run_paths(run="busy", env={"APP_STATE_DIR": str(tmp_path / "st")})
    sdk = FakeCogneeSDK()
    adapter = MemoryAdapter(paths, sdk=sdk)
    asyncio.run(adapter.load_seeds(offers_file, brief_file))
    sdk.recall_delay_s = 0.08

    async def _overlap() -> None:
        t1 = asyncio.create_task(adapter.recall_evidence())
        await asyncio.sleep(0.01)
        with pytest.raises(MemoryError) as exc:
            await adapter.recall_evidence()
        assert exc.value.code == "memory_busy"
        res = await t1
        assert res["decision"]["selected"]["seller_id"] == "mint"

    asyncio.run(_overlap())


def test_separate_build_decision_dataset_and_isolation(tmp_path: Path) -> None:
    offers_file, brief_file = _write_seed_files(tmp_path)
    build_file = tmp_path / "data" / "build_decision.txt"
    build_file.write_text(
        "CHECKPOINT 01M9XPKVBZFQ3X44MTYQ3BN7W9: "
        "We enforced fail-closed completeness checking for F1 so missing corrections "
        "refuse instead of regressing to Mint.\n",
        encoding="utf-8",
    )

    # Parser validation
    cid, body = parse_build_excerpt(build_file.read_text(encoding="utf-8"))
    assert cid == "01M9XPKVBZFQ3X44MTYQ3BN7W9"
    assert "fail-closed" in body
    with pytest.raises(MemoryError):
        parse_build_excerpt("No checkpoint header here.")
    with pytest.raises(MemoryError):
        parse_build_excerpt("CHECKPOINT BAD: sk-ant-secret")

    paths = resolve_run_paths(run="buildds", env={"APP_STATE_DIR": str(tmp_path / "st")})
    sdk = FakeCogneeSDK()
    adapter = MemoryAdapter(paths, sdk=sdk, build_excerpt_path=build_file)
    asyncio.run(adapter.load_seeds(offers_file, brief_file))

    # Before loading build excerpt, ask_build_decision fails cleanly
    with pytest.raises(MemoryError) as exc_nobuild:
        asyncio.run(adapter.ask_build_decision())
    assert exc_nobuild.value.code == "build_memory_unavailable"

    # Load reviewed build excerpt
    bl = asyncio.run(adapter.load_build_decision())
    assert bl["dataset_name"] == BUILD_DATASET
    assert bl["checkpoint_id"] == "01M9XPKVBZFQ3X44MTYQ3BN7W9"
    assert bl["build_dataset_id"] not in {
        bl["offers_dataset_id"],
        bl["rules_dataset_id"],
    }

    # Routing recall NEVER queries build_dataset_id
    sdk.recall_calls.clear()
    recalled = asyncio.run(adapter.recall_evidence())
    assert recalled["decision"]["selected"]["seller_id"] == "mint"
    for call in sdk.recall_calls:
        assert UUID(bl["build_dataset_id"]) not in call["dataset_ids"]

    # Build answer queries ONLY build_dataset_id and returns checkpoint ID + excerpt
    sdk.recall_calls.clear()
    ans = asyncio.run(adapter.ask_build_decision())
    assert ans["question"] == BUILD_QUESTION
    assert ans["checkpoint_id"] == "01M9XPKVBZFQ3X44MTYQ3BN7W9"
    assert "fail-closed" in ans["answer"]
    assert all(call["dataset_ids"] == [UUID(bl["build_dataset_id"])] for call in sdk.recall_calls)

    # Cutoff also blocks build answer
    adapter.set_cutoff(True)
    with pytest.raises(MemoryError) as exc_cut:
        asyncio.run(adapter.ask_build_decision())
    assert exc_cut.value.code == "memory_disconnected"


def test_graph_store_fallback_sanitization_and_error_branches(tmp_path: Path) -> None:
    offers_file, brief_file = _write_seed_files(tmp_path)
    paths = resolve_run_paths(run="gstore", env={"APP_STATE_DIR": str(tmp_path / "st")})
    sdk = FakeCogneeSDK()
    sdk.include_graph_edges = False

    class FakeGraphEngine:
        async def get_graph_data(self) -> tuple[list[Any], list[Any]]:
            return (
                [("n1", {"name": "/private/abs/Harbor"}), ("n2", {"name": "Pine"})],
                [("n1", "n2", "requires_speakers"), ("n1", "n2", "requires_speakers")],
            )

    async def _loader() -> FakeGraphEngine:
        return FakeGraphEngine()

    adapter = MemoryAdapter(paths, sdk=sdk, graph_engine_loader=_loader)
    loaded = asyncio.run(adapter.load_seeds(offers_file, brief_file))
    assert loaded["graph_status"] == "verified_graph_store"
    assert len(loaded["graph_links"]) == 1
    assert loaded["graph_links"][0]["source"] == "Harbor"
    assert "/private" not in loaded["graph_links"][0]["source"]

    # Without store loader and without evidence edges -> honest no_graph_edges
    adapter_no_graph = MemoryAdapter(paths, sdk=sdk)
    rec = asyncio.run(adapter_no_graph.recall_evidence())
    assert rec["evidence"]["graph_status"] == "no_graph_edges"
    assert rec["evidence"]["graph_links"] == []
    assert adapter_no_graph.cutoff is False

    # Timeout and runtime exception on recall
    sdk.recall_delay_s = 0.2
    adapter_fast_timeout = MemoryAdapter(paths, sdk=sdk, read_timeout_s=0.02)
    with pytest.raises(MemoryError) as exc_to:
        asyncio.run(adapter_fast_timeout.recall_evidence())
    assert exc_to.value.code == "memory_timeout"
    sdk.recall_delay_s = 0.0

    sdk.raise_on_recall = RuntimeError("boom")
    with pytest.raises(MemoryError) as exc_boom:
        asyncio.run(adapter_no_graph.recall_evidence())
    assert exc_boom.value.code == "memory_unavailable"
    sdk.raise_on_recall = None

    # Invalid feedback inputs fail closed without touching ready.json
    with pytest.raises(MemoryError) as exc_bad_fb:
        asyncio.run(adapter_no_graph.record_feedback("basic", 5))
    assert exc_bad_fb.value.code == "invalid_feedback"
    with pytest.raises(MemoryError) as exc_hi_cap:
        asyncio.run(adapter_no_graph.record_feedback("speakers", 9))
    assert exc_hi_cap.value.code == "invalid_feedback"
    assert paths.ready_file.is_file()

    # Missing build file fails cleanly
    with pytest.raises(MemoryError) as exc_miss:
        asyncio.run(
            MemoryAdapter(
                paths, sdk=sdk, build_excerpt_path=tmp_path / "does_not_exist.txt"
            ).load_build_decision()
        )
    assert exc_miss.value.code == "missing_build_excerpt"

    # Bad seed files fail closed before any remember call
    bad_offers = tmp_path / "bad_offers.txt"
    bad_offers.write_text("M1 Mint offers basic WebVTT for 2 credits.\n", encoding="utf-8")
    paths_bad = resolve_run_paths(run="badseed", env={"APP_STATE_DIR": str(tmp_path / "st2")})
    sdk_bad = FakeCogneeSDK()
    with pytest.raises(MemoryError) as exc_seed:
        asyncio.run(MemoryAdapter(paths_bad, sdk=sdk_bad).load_seeds(bad_offers, brief_file))
    assert exc_seed.value.code == "invalid_seed_files"
    assert sdk_bad.remember_calls == []


def test_readiness_and_chunk_validation_negatives(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="neg", env={"APP_STATE_DIR": str(tmp_path / "st")})
    adapter = MemoryAdapter(paths, sdk=FakeCogneeSDK())

    # Corrupted JSON
    paths.ready_file.write_text("{not-json", encoding="utf-8")
    with pytest.raises(MemoryError) as exc:
        adapter.read_readiness()
    assert exc.value.code == "invalid_readiness"

    # Non-dict JSON
    paths.ready_file.write_text("[]", encoding="utf-8")
    with pytest.raises(MemoryError) as exc:
        adapter.read_readiness()
    assert exc.value.code == "invalid_readiness"

    # Wrong run name
    paths.ready_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "run": "other",
                "provider": EXPECTED_PROVIDER,
                "offers_dataset_id": str(uuid4()),
                "rules_dataset_id": str(uuid4()),
                "expected_rule_count": 1,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(MemoryError) as exc:
        adapter.read_readiness()
    assert exc.value.code == "invalid_readiness"

    # Invalid UUID and identical UUIDs
    same_id = str(uuid4())
    for bad_fields, expected_code in (
        ({"expected_rule_count": 3}, "invalid_readiness"),
        ({"offers_dataset_id": "not-a-uuid"}, "invalid_readiness"),
        ({"offers_dataset_id": same_id, "rules_dataset_id": same_id}, "dataset_isolation_error"),
    ):
        payload = {
            "schema_version": 1,
            "run": "neg",
            "provider": EXPECTED_PROVIDER,
            "offers_dataset_id": str(uuid4()),
            "rules_dataset_id": str(uuid4()),
            "expected_rule_count": 1,
            **bad_fields,
        }
        paths.ready_file.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(MemoryError) as exc:
            adapter.read_readiness()
        assert exc.value.code == expected_code

    # Bad chunk source/kind/empty text rejected by _parse_market_chunks
    u1, u2 = str(uuid4()), str(uuid4())
    with pytest.raises(MemoryError) as exc_empty:
        adapter._parse_market_chunks([], u1, u2)
    assert exc_empty.value.code == "incomplete_evidence"

    with pytest.raises(MemoryError) as exc_kind:
        adapter._parse_market_chunks(
            [FakeRecallEntry(source="graph", kind="summary", search_type="CHUNKS", text="hi", dataset_id=u1)],
            u1,
            u2,
        )
    assert exc_kind.value.code == "invalid_chunk_entry"

    with pytest.raises(MemoryError) as exc_blank:
        adapter._parse_market_chunks(
            [FakeRecallEntry(source="graph", kind="chunk", search_type="CHUNKS", text="   ", dataset_id=u1)],
            u1,
            u2,
        )
    assert exc_blank.value.code == "malformed_evidence"

