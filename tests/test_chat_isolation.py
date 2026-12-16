"""The chat's Gemini key stays in the web process: never in the Cognee env or the buyer worker."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from market import peers
from market.memory import MemoryError, configure_cognee_env
from market.peers import INTENT_ONLY_ENV_KEYS, BuyerWorkerController
from tests.test_t3_fixes import _paths

GEMINI = "AIza-test-only-not-a-real-key"


def test_cognee_env_drops_the_gemini_key_from_the_environment(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    target = {"LLM_API_KEY": "sk-ant-test", "GEMINI_API_KEY": GEMINI, "GOOGLE_API_KEY": GEMINI}
    configure_cognee_env(paths, environ=target, dotenv_path=None)
    assert target["LLM_API_KEY"] == "sk-ant-test"
    assert "GEMINI_API_KEY" not in target and "GOOGLE_API_KEY" not in target
    assert GEMINI not in target.values()


def test_cognee_env_reads_only_the_llm_key_from_a_dotenv_with_the_gemini_key(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"LLM_API_KEY=sk-ant-test\nGEMINI_API_KEY={GEMINI}\n", encoding="utf-8")
    target: dict[str, str] = {}
    configure_cognee_env(paths, environ=target, dotenv_path=dotenv)
    assert target["LLM_API_KEY"] == "sk-ant-test"
    assert GEMINI not in target.values() and "GEMINI_API_KEY" not in target


@pytest.mark.parametrize("override", [
    "SSLKEYLOGFILE", "COGNEE_API_URL", "COGNEE_REMOTE_URL", "DB_PROVIDER", "VECTOR_DB_URL",
    "GRAPH_DATABASE_URL", "LLM_ENDPOINT", "EMBEDDING_ENDPOINT",
])
def test_unsafe_overrides_are_still_rejected_next_to_the_gemini_key(tmp_path: Path, override: str) -> None:
    target = {"LLM_API_KEY": "k", "GEMINI_API_KEY": GEMINI, override: "https://elsewhere.invalid"}
    with pytest.raises(MemoryError) as exc:
        configure_cognee_env(_paths(tmp_path), environ=target, dotenv_path=None)
    assert exc.value.code == "unsafe_env"


def test_buyer_worker_never_inherits_the_gemini_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", GEMINI)
    monkeypatch.setenv("GOOGLE_API_KEY", GEMINI)
    monkeypatch.setenv("LLM_API_KEY", "sk-ant-test")
    captured: dict[str, Any] = {}

    def fake_popen(argv: list[str], **kwargs: Any) -> Any:
        captured.update(kwargs["env"])
        raise OSError("stop before starting a real child")

    monkeypatch.setattr(peers.subprocess, "Popen", fake_popen)
    worker = BuyerWorkerController(_paths(tmp_path), broker_port=1)
    with pytest.raises(OSError):
        asyncio.run(worker.start())
    assert set(INTENT_ONLY_ENV_KEYS) == {"GEMINI_API_KEY", "GOOGLE_API_KEY"}
    assert captured["LLM_API_KEY"] == "sk-ant-test"  # the worker still gets what Cognee needs
    assert "GEMINI_API_KEY" not in captured and "GOOGLE_API_KEY" not in captured
    assert GEMINI not in captured.values()


def test_peers_get_no_provider_keys_at_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", GEMINI)
    env = peers.minimal_peer_env(_paths(tmp_path))
    assert GEMINI not in env.values() and not any("KEY" in name for name in env)
