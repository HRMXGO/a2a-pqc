"""orjson 3.13.0 (cognee -> dlt) has unpatched advisories PYSEC-2026-4403..4406.

dlt chooses its JSON backend once, at import time, from DLT_USE_JSON, so the app sets
DLT_USE_JSON=simplejson itself before anything can import cognee or dlt. dlt then never
parses or serializes with orjson. The orjson module itself is still imported by
"import cognee" (dlt's filesystem destination imports it unconditionally and
fastapi.responses imports it for ORJSONResponse); neither is reached by the app, and
blocking the module makes "import cognee" fail, so these tests pin dlt's backend.
"""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from market.memory import MemoryError, configure_cognee_env, resolve_run_paths

REPO_ROOT = Path(__file__).resolve().parent.parent
ADVISORY_IDS = ("PYSEC-2026-4403", "PYSEC-2026-4404", "PYSEC-2026-4405", "PYSEC-2026-4406")

# Production order: import the market package, build the memory adapter, then let
# MemoryAdapter._get_sdk() configure the environment and import cognee.
_PROBE = """
import json, os, sys
from market.memory import MemoryAdapter, resolve_run_paths
adapter = MemoryAdapter(resolve_run_paths("orjsonprobe"))
adapter._get_sdk()
# dlt.common rebinds its "json" attribute to the chosen impl; read the package itself.
dlt_json = sys.modules["dlt.common.json"]
print(json.dumps({
    "dlt_orjson_backend_loaded": "dlt.common.json._orjson" in sys.modules,
    "dlt_json_impl": dlt_json.json.__name__,
    "dlt_use_json": os.environ.get("DLT_USE_JSON"),
}))
"""


def _probe_env(tmp_path: Path, inherited: str | None) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path / "home"),
        "PYTHONPATH": str(REPO_ROOT),
        "APP_STATE_DIR": str(tmp_path / "state"),
        "MARKET_RUN": "orjsonprobe",
        # Never used: importing cognee makes no provider call.
        "LLM_API_KEY": "offline-test-key",
        "TELEMETRY_DISABLED": "1",
        "HF_HUB_OFFLINE": "1",
    }
    if inherited is not None:
        env["DLT_USE_JSON"] = inherited
    return env


@pytest.mark.parametrize("inherited", [None, "orjson"], ids=["unset", "inherited-orjson"])
def test_memory_runtime_dlt_never_uses_orjson_backend(tmp_path: Path, inherited: str | None) -> None:
    (tmp_path / "home").mkdir()
    proc = subprocess.run(  # nosec B603
        [sys.executable, "-c", _PROBE],
        cwd=str(tmp_path),  # keep any repo .env out of Cognee's reach
        env=_probe_env(tmp_path, inherited),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["dlt_orjson_backend_loaded"] is False
    assert result["dlt_json_impl"] == "dlt.common.json._simplejson"
    assert result["dlt_use_json"] == "simplejson"


def test_configure_cognee_env_sets_simplejson_backend(tmp_path: Path) -> None:
    paths = resolve_run_paths("orjsonenv", env={"APP_STATE_DIR": str(tmp_path / "state")})
    target: dict[str, str] = {"LLM_API_KEY": "k", "DLT_USE_JSON": "orjson"}
    configure_cognee_env(paths, environ=target, dotenv_path=None)
    assert target["DLT_USE_JSON"] == "simplejson"


def test_trail8_guard_accepts_simplejson_switch(tmp_path: Path) -> None:
    paths = resolve_run_paths("orjsonok", env={"APP_STATE_DIR": str(tmp_path / "state")})
    target: dict[str, str] = {"LLM_API_KEY": "k", "DLT_USE_JSON": "simplejson"}
    status = configure_cognee_env(paths, environ=target, dotenv_path=None)
    assert status["provider_valid"] is True
    assert target["DLT_USE_JSON"] == "simplejson"


@pytest.mark.parametrize(
    "key",
    ["DB_HOST", "VECTOR_DB_URL", "GRAPH_DATABASE_URL", "LLM_ENDPOINT", "SSLKEYLOGFILE"],
)
def test_trail8_guard_still_rejects_other_overrides(tmp_path: Path, key: str) -> None:
    paths = resolve_run_paths("orjsonbad", env={"APP_STATE_DIR": str(tmp_path / "state")})
    target = {"LLM_API_KEY": "k", "DLT_USE_JSON": "simplejson", key: "remote.example.invalid"}
    with pytest.raises(MemoryError) as exc:
        configure_cognee_env(paths, environ=target, dotenv_path=None)
    assert exc.value.code == "unsafe_env"


def test_readme_documents_dependency_advisories() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Dependency advisories" in readme
    section = readme.split("## Dependency advisories", 1)[1].split("\n## ", 1)[0]
    for advisory in ADVISORY_IDS:
        assert advisory in section
    assert "DLT_USE_JSON=simplejson" in section
    assert "-X importtime" in section
