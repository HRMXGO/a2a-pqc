"""Regression tests for the six important findings of the Trail #3 review."""

from __future__ import annotations

import asyncio
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from market.buyer import OFFERS_DATASET, RULES_DATASET, BuyerService
from market.memory import (
    MemoryAdapter,
    MemoryError,
    configure_cognee_env,
    resolve_run_paths,
    verify_effective_cognee_config,
)
from market.peers import BuyerWorkerController

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_memory import FakeCogneeSDK, _write_seed_files  # noqa: E402


class EdgeSelectiveSDK(FakeCogneeSDK):
    """Fake SDK that only returns graph edges for the named datasets."""

    def __init__(self, edge_datasets: set[str]) -> None:
        super().__init__()
        self.edge_datasets = edge_datasets

    async def recall(self, query_text: str, query_type: Any = None, **kwargs: Any) -> list[Any]:
        entries = await super().recall(query_text, query_type, **kwargs)
        if query_type == self.SearchType.GRAPH_COMPLETION:
            for entry in entries:
                if entry.dataset_name not in self.edge_datasets:
                    entry.metadata = {"evidence": []}
        return entries


def _paths(tmp_path: Path, run: str = "fixrun"):
    return resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "st")})


# --- Finding 1: readiness requires a real graph edge in EACH dataset --------------------


@pytest.mark.parametrize("missing", [OFFERS_DATASET, RULES_DATASET])
def test_f1_load_refuses_readiness_without_graph_edge_per_dataset(tmp_path: Path, missing: str) -> None:
    offers, brief = _write_seed_files(tmp_path)
    paths = _paths(tmp_path)
    sdk = EdgeSelectiveSDK({OFFERS_DATASET, RULES_DATASET} - {missing})
    adapter = MemoryAdapter(paths, sdk=sdk)
    with pytest.raises(MemoryError) as exc:
        asyncio.run(adapter.load_seeds(offers, brief))
    assert exc.value.code == "graph_unverified"
    assert not paths.ready_file.exists()


def test_f1_feedback_refuses_readiness_without_graph_edges(tmp_path: Path) -> None:
    offers, brief = _write_seed_files(tmp_path)
    paths = _paths(tmp_path)
    sdk = EdgeSelectiveSDK({OFFERS_DATASET, RULES_DATASET})
    adapter = MemoryAdapter(paths, sdk=sdk)
    asyncio.run(adapter.load_seeds(offers, brief))
    sdk.edge_datasets = {OFFERS_DATASET}
    with pytest.raises(MemoryError) as exc:
        asyncio.run(adapter.record_feedback("speakers", 4))
    assert exc.value.code == "graph_unverified"
    assert not paths.ready_file.exists()


def test_f1_triplet_or_partial_edge_is_not_graph_proof(tmp_path: Path) -> None:
    offers, brief = _write_seed_files(tmp_path)
    paths = _paths(tmp_path)

    class PartialEdgeSDK(FakeCogneeSDK):
        async def recall(self, query_text: str, query_type: Any = None, **kwargs: Any) -> list[Any]:
            entries = await super().recall(query_text, query_type, **kwargs)
            if query_type == self.SearchType.GRAPH_COMPLETION:
                for entry in entries:
                    for ref in entry.metadata.get("evidence", []):
                        if entry.dataset_name == RULES_DATASET:
                            ref["kind"] = "triplet"
                        else:
                            ref.pop("target_node_id", None)
            return entries

    adapter = MemoryAdapter(paths, sdk=PartialEdgeSDK())
    with pytest.raises(MemoryError) as exc:
        asyncio.run(adapter.load_seeds(offers, brief))
    assert exc.value.code == "graph_unverified"


# --- Finding 2: the mis-scoped global graph-store fallback is gone -----------------------


def test_f2_global_graph_store_fallback_removed(tmp_path: Path) -> None:
    paths = _paths(tmp_path)

    async def _loader() -> Any:  # pragma: no cover - must never be called
        raise AssertionError("global graph store must not be consulted")

    with pytest.raises(TypeError):
        MemoryAdapter(paths, sdk=FakeCogneeSDK(), graph_engine_loader=_loader)  # type: ignore[call-arg]
    assert not hasattr(MemoryAdapter, "_inspect_graph_store_edges")


# --- Finding 3: load only on a clean store ------------------------------------------------


def test_f3_reload_after_failed_load_refuses_before_any_write(tmp_path: Path) -> None:
    offers, brief = _write_seed_files(tmp_path)
    paths = _paths(tmp_path)
    sdk = FakeCogneeSDK()
    sdk.fail_remember_on = "P1"
    adapter = MemoryAdapter(paths, sdk=sdk)
    with pytest.raises(MemoryError):
        asyncio.run(adapter.load_seeds(offers, brief))
    sdk.fail_remember_on = None
    calls_before = len(sdk.remember_calls)
    with pytest.raises(MemoryError) as exc:
        asyncio.run(MemoryAdapter(paths, sdk=sdk).load_seeds(offers, brief))
    assert exc.value.code == "store_not_clean"
    assert len(sdk.remember_calls) == calls_before


def test_f3_reload_after_failed_feedback_refuses_before_any_write(tmp_path: Path) -> None:
    offers, brief = _write_seed_files(tmp_path)
    paths = _paths(tmp_path)
    sdk = FakeCogneeSDK()
    adapter = MemoryAdapter(paths, sdk=sdk)
    asyncio.run(adapter.load_seeds(offers, brief))
    sdk.fail_remember_on = "F1"
    with pytest.raises(MemoryError):
        asyncio.run(adapter.record_feedback("speakers", 4))
    assert not paths.ready_file.exists()
    sdk.fail_remember_on = None
    calls_before = len(sdk.remember_calls)
    with pytest.raises(MemoryError) as exc:
        asyncio.run(adapter.load_seeds(offers, brief))
    assert exc.value.code == "store_not_clean"
    assert len(sdk.remember_calls) == calls_before


@pytest.mark.parametrize("root_attr", ["system_root", "data_root"])
def test_f3_load_refuses_when_cognee_root_holds_data(tmp_path: Path, root_attr: str) -> None:
    offers, brief = _write_seed_files(tmp_path)
    paths = _paths(tmp_path)
    (getattr(paths, root_attr) / "leftover.db").write_bytes(b"x")
    sdk = FakeCogneeSDK()
    with pytest.raises(MemoryError) as exc:
        asyncio.run(MemoryAdapter(paths, sdk=sdk).load_seeds(offers, brief))
    assert exc.value.code == "store_not_clean"
    assert sdk.remember_calls == []


# --- Finding 4: cognee.env must be an empty private regular file; effective config check --


def test_f4_non_empty_cognee_env_is_rejected(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    paths.cognee_env_file.write_text("LLM_PROVIDER=openai\nSYSTEM_ROOT_DIRECTORY=/tmp/shared\n")
    with pytest.raises(MemoryError) as exc:
        configure_cognee_env(paths, environ={"LLM_API_KEY": "k"}, dotenv_path=None)
    assert exc.value.code == "unsafe_env"


def test_f4_symlinked_or_loose_mode_cognee_env_is_rejected(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    target = tmp_path / "elsewhere.env"
    target.write_text("")
    os.chmod(target, 0o644)
    paths.cognee_env_file.unlink()
    paths.cognee_env_file.symlink_to(target)
    # Re-resolving must not chmod through the symlink.
    paths = _paths(tmp_path)
    assert stat.S_IMODE(target.stat().st_mode) == 0o644
    with pytest.raises(MemoryError) as exc:
        configure_cognee_env(paths, environ={"LLM_API_KEY": "k"}, dotenv_path=None)
    assert exc.value.code == "unsafe_env"

    paths.cognee_env_file.unlink()
    paths = _paths(tmp_path)
    os.chmod(paths.cognee_env_file, 0o644)
    with pytest.raises(MemoryError) as exc2:
        configure_cognee_env(paths, environ={"LLM_API_KEY": "k"}, dotenv_path=None)
    assert exc2.value.code == "unsafe_env"


def _good_effective(paths) -> dict[str, Any]:
    return {
        "llm_provider": "anthropic",
        "llm_model": "anthropic/claude-opus-5-5",
        "embedding_provider": "fastembed",
        "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
        "embedding_dimensions": 384,
        "system_root": str(paths.system_root),
        "data_root": str(paths.data_root),
        "cache_root": str(paths.cache_root),
        "logs_root": str(paths.cognee_logs_dir),
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("llm_provider", "openai"),
        ("llm_model", "openai/gpt-6-luna"),
        ("embedding_provider", "openai"),
        ("embedding_model", "text-embedding-3-large"),
        ("embedding_dimensions", 3072),
        ("system_root", "/tmp/shared"),
        ("data_root", "/tmp/shared"),
        ("cache_root", "/tmp/shared"),
        ("logs_root", "/tmp/shared"),
    ],
)
def test_f4_effective_cognee_config_drift_fails_closed(tmp_path: Path, field: str, value: Any) -> None:
    paths = _paths(tmp_path)
    assert verify_effective_cognee_config(paths, reader=lambda: _good_effective(paths)) is None
    drifted = {**_good_effective(paths), field: value}
    with pytest.raises(MemoryError) as exc:
        verify_effective_cognee_config(paths, reader=lambda: drifted)
    assert exc.value.code == "provider_drift"
    assert str(value) not in exc.value.message


def test_f4_get_sdk_runs_effective_config_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = _paths(tmp_path)
    monkeypatch.setattr(os, "environ", {"LLM_API_KEY": "sk-ant-synthetic"})
    monkeypatch.setitem(sys.modules, "cognee", object())
    monkeypatch.setattr(
        "market.memory._read_effective_cognee_config",
        lambda: {**_good_effective(paths), "llm_provider": "openai"},
    )
    with pytest.raises(MemoryError) as exc:
        MemoryAdapter(paths)._get_sdk()
    assert exc.value.code == "provider_drift"


# --- Finding 5: storage-redirect and isolation keys fail closed ---------------------------


@pytest.mark.parametrize(
    "key",
    [
        "SSLKEYLOGFILE",
        "GRAPH_DATABASE_PROVIDER",
        "GRAPH_DATABASE_URL",
        "VECTOR_DB_URL",
        "VECTOR_DB_PROVIDER",
        "DB_PROVIDER",
        "DB_HOST",
        "DB_PASSWORD",
        "MIGRATION_DB_HOST",
        "ENABLE_BACKEND_ACCESS_CONTROL",
        "LLM_ENDPOINT",
        "EMBEDDING_ENDPOINT",
        "HUGGINGFACE_TOKENIZER",
    ],
)
def test_f5_remote_storage_and_isolation_overrides_fail_closed(tmp_path: Path, key: str) -> None:
    paths = _paths(tmp_path)
    with pytest.raises(MemoryError) as exc:
        configure_cognee_env(paths, environ={key: "remote.example.invalid", "LLM_API_KEY": "k"}, dotenv_path=None)
    assert exc.value.code == "unsafe_env"


# --- Finding 6: cutoff persists under run_dir, survives restarts, rechecked before dispatch -


class RecordingClient:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def execute_order(self, selected: Any, *, required_mode: str) -> dict[str, Any]:
        self.calls.append((selected, required_mode))
        return {"order_elapsed_ms": 1.0}


def _loaded(tmp_path: Path, run: str = "fixrun") -> tuple[Any, FakeCogneeSDK, MemoryAdapter]:
    offers, brief = _write_seed_files(tmp_path)
    paths = _paths(tmp_path, run)
    sdk = FakeCogneeSDK()
    adapter = MemoryAdapter(paths, sdk=sdk)
    asyncio.run(adapter.load_seeds(offers, brief))
    return paths, sdk, adapter


def test_f6_cutoff_persists_0600_and_survives_new_adapter(tmp_path: Path) -> None:
    paths, sdk, adapter = _loaded(tmp_path)
    state = adapter.set_cutoff(True)
    assert state == {"cutoff": True, "status": "disconnected", "message": "Memory disconnected"}
    flag = paths.run_dir / "memory_cutoff.json"
    assert flag.is_file()
    assert stat.S_IMODE(flag.stat().st_mode) == 0o600

    restarted = MemoryAdapter(paths, sdk=sdk)
    assert restarted.cutoff is True
    with pytest.raises(MemoryError) as exc:
        asyncio.run(restarted.recall_evidence())
    assert exc.value.code == "memory_disconnected"

    restarted.set_cutoff(False)
    assert not flag.exists()
    assert adapter.cutoff is False
    asyncio.run(adapter.recall_evidence())


def test_f6_cut_applied_during_recall_blocks_seller_dispatch(tmp_path: Path) -> None:
    paths, sdk, adapter = _loaded(tmp_path)
    sdk.recall_delay_s = 0.05
    client = RecordingClient()
    service = BuyerService(adapter, client=client)
    other_process_view = MemoryAdapter(paths, sdk=sdk)

    async def scenario() -> None:
        task = asyncio.create_task(service.buy())
        await asyncio.sleep(0.01)
        other_process_view.set_cutoff(True)
        await task

    with pytest.raises(MemoryError) as exc:
        asyncio.run(scenario())
    assert exc.value.code == "memory_disconnected"
    assert client.calls == []


def test_f6_buy_rechecks_cutoff_immediately_before_dispatch(tmp_path: Path) -> None:
    paths, sdk, adapter = _loaded(tmp_path)
    client = RecordingClient()
    real_recall = adapter.recall_evidence

    async def recall_then_cut(**kwargs: Any) -> dict[str, Any]:
        out = await real_recall(**kwargs)
        MemoryAdapter(paths, sdk=sdk).set_cutoff(True)
        return out

    adapter.recall_evidence = recall_then_cut  # type: ignore[method-assign]
    with pytest.raises(Exception) as exc:
        asyncio.run(BuyerService(adapter, client=client).buy())
    assert getattr(exc.value, "code", None) == "memory_disconnected"
    assert client.calls == []


def test_f6_buy_refuses_before_seller_contact_when_cognee_unreachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, _sdk, _adapter = _loaded(tmp_path)
    assert paths.ready_file.is_file()
    monkeypatch.setattr(os, "environ", {"LLM_API_KEY": "sk-ant-synthetic"})
    monkeypatch.setitem(sys.modules, "cognee", None)  # import cognee now fails
    client = RecordingClient()
    with pytest.raises(MemoryError) as exc:
        asyncio.run(BuyerService(MemoryAdapter(paths), client=client).buy())
    assert exc.value.code == "memory_unavailable"
    assert client.calls == []
    assert paths.ready_file.is_file()


def test_f6_worker_controller_cutoff_persists_across_controllers(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    ctl = BuyerWorkerController(paths, broker_port=1)
    assert ctl.cutoff is False
    state = ctl.set_cutoff(True)
    assert state["cutoff"] is True and state["status"] == "disconnected"
    assert BuyerWorkerController(paths, broker_port=1).cutoff is True
    assert MemoryAdapter(paths, sdk=FakeCogneeSDK()).cutoff is True
    ctl.set_cutoff(False)
    assert BuyerWorkerController(paths, broker_port=1).cutoff is False
