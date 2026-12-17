from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping, MutableMapping, Sequence
from uuid import UUID

from dotenv import dotenv_values

from market import DLT_JSON_BACKEND
from market.groceries import ITEMS as GROCERY_ITEMS, canonical_items as canonical_grocery_items
from market.chat_session import (
    ChatSessionError,
    FilterState,
    check_session_id_shape,
    latest_filters,
    note_view,
    permanent_session_id,
    promoted_entries,
    promotion_context,
)
from market.session_memory import CogneeSessionStore, SessionStoreError
from market.buyer import (
    BUILD_DATASET,
    CONTRACT_OFFERS_DATASET,
    CONTRACT_RULES_DATASET,
    GROCERY_OFFERS_DATASET,
    GROCERY_RULES_DATASET,
    OFFERS_DATASET,
    RULES_DATASET,
    EvidenceError,
    decide_contract_from_records,
    decide_from_records,
    decide_grocery_from_records,
    MAX_CORRECTION_VERSIONS,
    NOTE_ID_RE,
    format_contract_feedback_sentence,
    format_feedback_sentence,
    format_grocery_feedback_sentence,
    parse_contract_offer_record,
    parse_contract_rule_record,
    parse_grocery_offer_record,
    parse_grocery_rule_record,
    parse_offer_record,
    parse_rule_record,
)

RUN_NAME_RE = re.compile(r"^[a-z0-9]{1,24}$")
# One line: "CHECKPOINT <26-char Crockford ULID>: <summary>".
CHECKPOINT_LINE_RE = re.compile(r"^CHECKPOINT ([0-7][0-9A-HJKMNP-TV-Z]{25}): (\S.*)$")
# The only excerpt load-build reads: the reviewed sample committed in the repo.
DEFAULT_BUILD_EXCERPT_PATH = Path(__file__).resolve().parent.parent / "data" / "build_decision.txt"
_SECRET_LEAK_RE = re.compile(r"(sk-ant-|sk-proj-|LLM_API_KEY=|ANTHROPIC_API_KEY=)")

RECALL_QUERY = "Harbor WebVTT offers, requirements and producer corrections"
GRAPH_QUERY = "Harbor caption offers, rules, and relationships"
CONTRACT_RECALL_QUERY = "Harbor contract review offers, contract brief and producer corrections"
CONTRACT_GRAPH_QUERY = "Harbor contract review offers, rules, and relationships"
GROCERY_RECALL_QUERY = "Harbor grocery store offers, grocery brief and producer corrections"
GROCERY_GRAPH_QUERY = "Harbor grocery store offers, rules, and relationships"
BUILD_QUESTION = "Why did we change how the buyer verifies memory and corrections?"

EXPECTED_PROVIDER: dict[str, Any] = {
    "llm_provider": "anthropic",
    "llm_model": "anthropic/claude-opus-5-5",
    "embedding_provider": "fastembed",
    "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
    "embedding_dimensions": 384,
}

_LOG = logging.getLogger(__name__)
SCHEMA_VERSION = 1
READ_TIMEOUT_S = 30.0
WRITE_TIMEOUT_S = 90.0
# improve() cognifies the note's session and distills it with the LLM.
IMPROVE_TIMEOUT_S = 180.0
MAX_TURN_CHARS = 600
# Why each rule changed (README "Why each rule changed"): a correction taught in the chat names its
# note by id, and the buyer's own words are kept here, one session turn per rule version, so the
# rule history can show them without an LLM call or a graph search.
RULE_REASONS_SESSION = "harbor-rule-reasons"
_REASON_KEYS = {"rule", "version", "note", "said_at"}
_UNSAFE_ENV_KEYS = ("SSLKEYLOGFILE", "COGNEE_API_URL", "COGNEE_REMOTE_URL")
# Keys Cognee reads that can redirect memory to a remote store, change endpoints or
# disable per-dataset isolation. Any inherited key with one of these prefixes fails closed.
_UNSAFE_ENV_PREFIXES = (
    "GRAPH_DATABASE_",
    "VECTOR_DB_",
    "DB_",
    "MIGRATION_DB_",
    "ENABLE_BACKEND_ACCESS_CONTROL",
    "LLM_ENDPOINT",
    "EMBEDDING_ENDPOINT",
    "HUGGINGFACE_TOKENIZER",
)
CUTOFF_FILE_NAME = "memory_cutoff.json"
LOADING_MARKER_NAME = "loading.json"
CONTRACT_LOADING_MARKER_NAME = "contracts_loading.json"
GROCERY_LOADING_MARKER_NAME = "groceries_loading.json"
_CONTRACT_KEYS = ("contract_offers_dataset_id", "contract_rules_dataset_id", "contract_expected_rule_count")
_GROCERY_KEYS = ("grocery_offers_dataset_id", "grocery_rules_dataset_id", "grocery_expected_rule_count")
_DATASET_ID_KEYS = (
    "offers_dataset_id",
    "rules_dataset_id",
    "build_dataset_id",
    "contract_offers_dataset_id",
    "contract_rules_dataset_id",
    "grocery_offers_dataset_id",
    "grocery_rules_dataset_id",
)


def _dataset_ids(ready: Mapping[str, Any]) -> list[str]:
    """Every dataset UUID currently present in readiness, across all products and build."""
    return [str(ready[key]) for key in _DATASET_ID_KEYS if ready.get(key)]


def _check_taught(taught: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The link from a rule version to the chat note it was taught from, strictly shaped."""
    if taught is None:
        return None
    if not isinstance(taught, Mapping) or set(taught) != {"note", "words", "said_at", "content"}:
        raise MemoryError("bad_request", "A taught rule names its note, the words and when they were said.")
    note, words, said_at, content = taught["note"], taught["words"], taught["said_at"], taught["content"]
    if (
        not isinstance(note, str) or not NOTE_ID_RE.fullmatch(note)
        or not isinstance(words, str) or not 0 < len(words.strip()) <= MAX_TURN_CHARS
        or not (said_at is None or (isinstance(said_at, str) and 0 < len(said_at) <= 40))
        or not isinstance(content, str) or not 0 < len(content) <= MAX_TURN_CHARS
    ):
        raise MemoryError("bad_request", "A taught rule names its note, the words and when they were said.")
    return {"note": note, "words": words.strip(), "said_at": said_at, "content": content}


class MemoryError(RuntimeError):
    """Fail-closed error from the Cognee memory adapter."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class RunPaths:
    run: str
    state_root: Path
    run_dir: Path
    ready_file: Path
    cognee_env_file: Path
    logs_dir: Path
    system_root: Path
    data_root: Path
    cache_root: Path
    cognee_logs_dir: Path


def validate_run_name(run: str) -> str:
    if not isinstance(run, str) or not RUN_NAME_RE.fullmatch(run):
        raise MemoryError(
            "invalid_run_name",
            "Run name must be 1-24 lowercase letters or digits.",
        )
    return run


def _ensure_private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _append_run_once(base: Path, run: str) -> Path:
    resolved = base.expanduser().resolve()
    if resolved.name == run:
        return resolved
    return resolved / run


def resolve_run_paths(
    run: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    repo_root: Path | None = None,
) -> RunPaths:
    source_env = env if env is not None else os.environ
    validated_run = validate_run_name(
        run if run is not None else source_env.get("MARKET_RUN", "stage")
    )
    root_dir = repo_root.resolve() if repo_root else Path.cwd().resolve()
    state_base_raw = source_env.get("APP_STATE_DIR", "").strip()
    state_root = (
        Path(state_base_raw).expanduser().resolve()
        if state_base_raw
        else (root_dir / ".market-state").resolve()
    )

    def _root_for(var: str, default_leaf: str) -> Path:
        raw = source_env.get(var, "").strip()
        base = Path(raw) if raw else (state_root / "cognee" / default_leaf)
        return _append_run_once(base, validated_run)

    system_root = _root_for("SYSTEM_ROOT_DIRECTORY", "system")
    data_root = _root_for("DATA_ROOT_DIRECTORY", "data")
    cache_root = _root_for("CACHE_ROOT_DIRECTORY", "cache")
    cognee_logs_dir = _root_for("COGNEE_LOGS_DIR", "logs")

    _ensure_private_dir(state_root)
    run_dir = _ensure_private_dir(state_root / validated_run)
    logs_dir = _ensure_private_dir(run_dir / "logs")
    _ensure_private_dir(system_root)
    _ensure_private_dir(data_root)
    _ensure_private_dir(cache_root)
    _ensure_private_dir(cognee_logs_dir)

    cognee_env_file = run_dir / "cognee.env"
    if not os.path.lexists(cognee_env_file):
        fd = os.open(
            cognee_env_file,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)

    return RunPaths(
        run=validated_run,
        state_root=state_root,
        run_dir=run_dir,
        ready_file=run_dir / "ready.json",
        cognee_env_file=cognee_env_file,
        logs_dir=logs_dir,
        system_root=system_root,
        data_root=data_root,
        cache_root=cache_root,
        cognee_logs_dir=cognee_logs_dir,
    )


def _private_key_lookup(
    environ: Mapping[str, str],
    dotenv_path: Path | None,
) -> str | None:
    direct = environ.get("LLM_API_KEY", "").strip()
    if direct:
        return direct
    if dotenv_path is not None and dotenv_path.is_file():
        values = dotenv_values(dotenv_path)
        candidate = (values.get("LLM_API_KEY") or "").strip()
        if candidate:
            return candidate
    return None


def check_provider_config(
    *,
    environ: Mapping[str, str] | None = None,
    dotenv_path: Path | None = None,
) -> dict[str, Any]:
    env_map = environ if environ is not None else os.environ
    has_key = _private_key_lookup(env_map, dotenv_path) is not None
    return {
        "has_llm_api_key": has_key,
        **EXPECTED_PROVIDER,
    }


def _validate_cognee_env_file(path: Path) -> None:
    """Cognee loads COGNEE_ENV_FILE with override, so it must be empty, private and ours."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise MemoryError("unsafe_env", "Per-run cognee.env is missing.") from exc
    if (
        not stat.S_ISREG(st.st_mode)
        or st.st_uid != os.getuid()
        or stat.S_IMODE(st.st_mode) != 0o600
        or st.st_size != 0
    ):
        raise MemoryError(
            "unsafe_env",
            "Per-run cognee.env must be an empty regular 0600 file owned by this user.",
        )


def configure_cognee_env(
    paths: RunPaths,
    *,
    environ: MutableMapping[str, str] | None = None,
    dotenv_path: Path | None = None,
) -> dict[str, Any]:
    target = environ if environ is not None else os.environ
    for forbidden in _UNSAFE_ENV_KEYS:
        if target.get(forbidden, "").strip():
            raise MemoryError(
                "unsafe_env",
                f"Disallowed runtime environment override detected ({forbidden}).",
            )
    for key in list(target.keys()):
        if any(key.startswith(prefix) for prefix in _UNSAFE_ENV_PREFIXES):
            raise MemoryError(
                "unsafe_env",
                f"Disallowed runtime environment override detected ({key}).",
            )
    _validate_cognee_env_file(paths.cognee_env_file)

    api_key = _private_key_lookup(target, dotenv_path)
    if not api_key:
        raise MemoryError(
            "missing_api_key",
            "Anthropic API credential is not configured for the memory runtime.",
        )

    target["LLM_PROVIDER"] = str(EXPECTED_PROVIDER["llm_provider"])
    target["LLM_MODEL"] = str(EXPECTED_PROVIDER["llm_model"])
    target["LLM_API_KEY"] = api_key
    target["EMBEDDING_PROVIDER"] = str(EXPECTED_PROVIDER["embedding_provider"])
    target["EMBEDDING_MODEL"] = str(EXPECTED_PROVIDER["embedding_model"])
    target["EMBEDDING_DIMENSIONS"] = str(EXPECTED_PROVIDER["embedding_dimensions"])
    target["TELEMETRY_DISABLED"] = "1"
    # Session memory (chat conversations and their notes) lives in Cognee's session cache, a
    # SQLite file under this run's SYSTEM_ROOT_DIRECTORY. Cognee never analyses turns with its
    # own LLM (AUTO_FEEDBACK) and never bridges sessions into the graph on its own
    # (IMPROVE_AUTO_ENABLED): only the buyer's "Make this a permanent rule" click runs improve().
    target["CACHING"] = "true"
    target["CACHE_BACKEND"] = "sqlite"
    target["AUTO_FEEDBACK"] = "false"
    target["IMPROVE_AUTO_ENABLED"] = "false"
    target["COGNEE_ENV_FILE"] = str(paths.cognee_env_file)
    target["SYSTEM_ROOT_DIRECTORY"] = str(paths.system_root)
    target["DATA_ROOT_DIRECTORY"] = str(paths.data_root)
    target["CACHE_ROOT_DIRECTORY"] = str(paths.cache_root)
    target["COGNEE_LOGS_DIR"] = str(paths.cognee_logs_dir)
    # Keep orjson (PYSEC-2026-4403..4406) out of the runtime: dlt reads this when
    # cognee first imports it. Set by the app; an inherited value never wins.
    target["DLT_USE_JSON"] = DLT_JSON_BACKEND
    # Remove any inherited OpenAI key so Cognee can never fall back to OpenAI, and the
    # chat's Gemini key, which only the web process's intent reader may use.
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        target.pop(key, None)

    return {
        "has_llm_api_key": True,
        "provider_valid": True,
        "run": paths.run,
    }


def _read_effective_cognee_config() -> dict[str, Any]:
    """Read the configuration Cognee actually resolved (values are never logged)."""
    from cognee.base_config import get_base_config
    from cognee.infrastructure.databases.vector.embeddings.config import get_embedding_config
    from cognee.infrastructure.llm.config import get_llm_config

    llm = get_llm_config()
    emb = get_embedding_config()
    base = get_base_config()
    return {
        "llm_provider": llm.llm_provider,
        "llm_model": llm.llm_model,
        "embedding_provider": emb.embedding_provider,
        "embedding_model": emb.embedding_model,
        "embedding_dimensions": emb.embedding_dimensions,
        "system_root": base.system_root_directory,
        "data_root": base.data_root_directory,
        "cache_root": base.cache_root_directory,
        "logs_root": base.logs_root_directory,
    }


def verify_effective_cognee_config(paths: RunPaths, *, reader: Any = None) -> None:
    """Fail closed if Cognee's resolved provider, embedding or roots drift from this run."""
    try:
        effective = (reader or _read_effective_cognee_config)()
    except Exception as exc:
        raise MemoryError(
            "provider_drift", "Memory runtime configuration could not be verified."
        ) from exc
    for key, expected in EXPECTED_PROVIDER.items():
        actual = effective.get(key)
        if key == "embedding_dimensions":
            try:
                matches = int(actual) == int(expected)
            except (TypeError, ValueError):
                matches = False
        else:
            matches = str(actual or "").strip().lower() == str(expected).lower()
        if not matches:
            raise MemoryError(
                "provider_drift",
                f"Memory runtime {key} does not match the configured provider ruling.",
            )
    for key, expected_path in (
        ("system_root", paths.system_root),
        ("data_root", paths.data_root),
        ("cache_root", paths.cache_root),
        ("logs_root", paths.cognee_logs_dir),
    ):
        raw = str(effective.get(key) or "")
        if not raw or Path(raw).expanduser().resolve() != expected_path.resolve():
            raise MemoryError(
                "provider_drift",
                f"Memory runtime {key} is not this run's private directory.",
            )
    return None


def _cutoff_path(paths: RunPaths) -> Path:
    return paths.run_dir / CUTOFF_FILE_NAME


def read_cutoff_flag(paths: RunPaths) -> bool:
    """The persisted cutoff flag is authoritative; any file present (even unreadable) means cut."""
    return os.path.lexists(_cutoff_path(paths))


def write_cutoff_flag(paths: RunPaths, enabled: bool) -> bool:
    flag = _cutoff_path(paths)
    if enabled:
        _atomic_write_json(flag, {"cutoff": True, "run": paths.run})
    else:
        flag.unlink(missing_ok=True)
    return read_cutoff_flag(paths)


GROCERY_ORDERS_FILE = "grocery_orders.json"


def _grocery_orders_path(paths: RunPaths) -> Path:
    return paths.run_dir / GROCERY_ORDERS_FILE


def read_grocery_orders(paths: RunPaths) -> dict[str, Any]:
    """Read private buyer-owned grocery delivery state (delivered count + last items)."""
    path = _grocery_orders_path(paths)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {"delivered": 0, "last_items": ()}
    except OSError as exc:
        raise MemoryError("invalid_readiness", "Grocery order state is unreadable or unsafe.") from exc
    try:
        with os.fdopen(fd, "rb") as handle:
            st = os.fstat(handle.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
                raise MemoryError(
                    "invalid_readiness",
                    "Grocery order state must be a private file owned by this user.",
                )
            raw = handle.read(4097)
    except MemoryError:
        raise
    except OSError as exc:  # pragma: no cover
        raise MemoryError("invalid_readiness", "Grocery order state could not be read.") from exc
    if len(raw) > 4096:
        raise MemoryError("invalid_readiness", "Grocery order state exceeds size limit.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MemoryError("invalid_readiness", "Grocery order state is not valid JSON.") from exc
    if not isinstance(data, dict) or set(data.keys()) != {"delivered", "last_items"}:
        raise MemoryError("invalid_readiness", "Grocery order state has invalid fields.")
    delivered = data["delivered"]
    last_items = data["last_items"]
    if type(delivered) is not int or delivered < 0:
        raise MemoryError("invalid_readiness", "Grocery delivered count is invalid.")
    if not isinstance(last_items, list) or len(last_items) > len(GROCERY_ITEMS):
        raise MemoryError("invalid_readiness", "Grocery last_items list is invalid.")
    try:
        canon = canonical_grocery_items(last_items)
    except ValueError as exc:
        raise MemoryError("invalid_readiness", "Grocery last_items contains an unknown item.") from exc
    if list(canon) != last_items:
        raise MemoryError("invalid_readiness", "Grocery last_items must be unique and in canonical order.")
    return {"delivered": delivered, "last_items": canon}


def record_grocery_delivery(paths: RunPaths, items: Sequence[str]) -> dict[str, Any]:
    """Increment the grocery delivery counter and store the delivered list atomically."""
    current = read_grocery_orders(paths)
    canon = canonical_grocery_items(items)
    if not canon:
        raise MemoryError("invalid_readiness", "Delivered grocery basket cannot be empty.")
    updated = {"delivered": current["delivered"] + 1, "last_items": list(canon)}
    _atomic_write_json(_grocery_orders_path(paths), updated)
    return {"delivered": updated["delivered"], "last_items": canon}


def parse_build_excerpt(raw: str) -> tuple[str, str]:
    if not isinstance(raw, str):
        raise MemoryError("invalid_build_excerpt", "Build excerpt must be text.")
    text = raw.strip()
    if not text or len(text) > 2000:
        raise MemoryError(
            "invalid_build_excerpt",
            "Build excerpt must be non-empty and at most 2000 characters.",
        )
    if _SECRET_LEAK_RE.search(text):
        raise MemoryError(
            "invalid_build_excerpt",
            "Build excerpt contains disallowed credential markers.",
        )
    if len(text.splitlines()) != 1:
        raise MemoryError("invalid_build_excerpt", "Build excerpt must be a single line.")
    match = CHECKPOINT_LINE_RE.fullmatch(text)
    if not match:
        raise MemoryError(
            "invalid_build_excerpt",
            "Build excerpt must be 'CHECKPOINT <26-character ULID>: <summary>'.",
        )
    checkpoint_id, body = match.groups()
    cleaned_body = " ".join(body.split())
    if len(cleaned_body) < 12:
        raise MemoryError("invalid_build_excerpt", "Build excerpt summary is too short.")
    return checkpoint_id, f"CHECKPOINT {checkpoint_id}: {cleaned_body}"


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ready.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _enum_name(value: Any) -> str:
    if hasattr(value, "value"):
        return str(value.value)
    if hasattr(value, "name"):
        return str(value.name)
    return str(value)


def _attr_or_key(obj: Any, *names: str) -> Any:
    for name in names:
        if isinstance(obj, Mapping) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            return getattr(obj, name)
    return None


def _valid_rule_count(value: Any) -> bool:
    """Readiness counts the brief plus each stored correction version."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_CORRECTION_VERSIONS + 1


def _recall_top_k(offer_count: int, expected_rule_count: int) -> int:
    # Every record must come back: offers, the brief and the whole correction history.
    return max(8, offer_count + expected_rule_count + 2)


def _sanitize_label(raw: Any, fallback: str = "") -> str:
    if raw is None:
        return fallback
    text = " ".join(str(raw).strip().split())
    if not text:
        return fallback
    # Strip any absolute filesystem paths if accidentally echoed in metadata.
    if text.startswith("/") and "/" in text[1:]:
        return Path(text).name
    return text[:180]


def _extract_graph_links_from_entries(
    entries: list[Any],
    dataset_labels: Mapping[str, str],
) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for entry in entries:
        ds_id = str(_attr_or_key(entry, "dataset_id") or "")
        ds_name = dataset_labels.get(ds_id) or str(_attr_or_key(entry, "dataset_name") or "")
        metadata = _attr_or_key(entry, "metadata") or {}
        if not isinstance(metadata, Mapping):
            continue
        evidence_list = metadata.get("evidence") or []
        if not isinstance(evidence_list, list):
            continue
        for ref in evidence_list:
            if not isinstance(ref, Mapping):
                continue
            kind = str(ref.get("kind") or "")
            if kind not in ("graph_edge", "triplet"):
                continue
            src = _sanitize_label(
                ref.get("source_node_id") or ref.get("sourceNodeId") or ref.get("label"),
                "node",
            )
            dst = _sanitize_label(
                ref.get("target_node_id") or ref.get("targetNodeId") or ref.get("artifact_id"),
                "node",
            )
            rel = _sanitize_label(
                ref.get("relationship_name") or ref.get("relationshipName") or kind,
                "related_to",
            )
            ref_ds = str(ref.get("dataset_id") or ref.get("datasetId") or ds_id)
            key = (ref_ds, src, rel, dst)
            if key in seen:
                continue
            seen.add(key)
            links.append(
                {
                    "id": _sanitize_label(
                        ref.get("artifact_id") or ref.get("artifactId"), f"edge-{len(links) + 1}"
                    ),
                    "kind": kind,
                    "dataset_id": ref_ds,
                    "dataset_name": dataset_labels.get(ref_ds, ds_name),
                    "source": src,
                    "relationship": rel,
                    "target": dst,
                    "label": _sanitize_label(ref.get("label"), f"{src} -> {rel} -> {dst}"),
                    "data_id": _sanitize_label(ref.get("data_id") or ref.get("dataId")) or None,
                }
            )
            if len(links) >= 24:
                break
    return links


def _has_strict_graph_edge(entries: list[Any], ds_id: str) -> bool:
    """True only for a real graph_edge with both node IDs and a relationship, read from ds_id."""
    for entry in entries:
        entry_ds = str(_attr_or_key(entry, "dataset_id") or ds_id)
        metadata = _attr_or_key(entry, "metadata") or {}
        if not isinstance(metadata, Mapping):
            continue
        evidence_list = metadata.get("evidence") or []
        if not isinstance(evidence_list, list):
            continue
        for ref in evidence_list:
            if not isinstance(ref, Mapping) or ref.get("kind") != "graph_edge":
                continue
            ref_ds = str(ref.get("dataset_id") or ref.get("datasetId") or entry_ds)
            if ref_ds != ds_id:
                continue
            src = ref.get("source_node_id") or ref.get("sourceNodeId")
            dst = ref.get("target_node_id") or ref.get("targetNodeId")
            rel = ref.get("relationship_name") or ref.get("relationshipName")
            if all(isinstance(v, str) and v.strip() for v in (src, dst, rel)):
                return True
    return False


class MemoryAdapter:
    """Single-owner Cognee memory adapter with strict validation and demo cutoff."""

    def __init__(
        self,
        paths: RunPaths,
        *,
        sdk: Any | None = None,
        dotenv_path: Path | None = None,
        read_timeout_s: float = READ_TIMEOUT_S,
        write_timeout_s: float = WRITE_TIMEOUT_S,
        build_excerpt_path: Path | None = None,
        session_store: Any | None = None,
        improve_timeout_s: float = IMPROVE_TIMEOUT_S,
        clock: Any = None,
    ) -> None:
        self.paths = paths
        self._session_store = session_store
        self._improve_timeout_s = improve_timeout_s
        # Correction versions carry the time they were saved (UTC); tests inject the clock.
        self._clock = clock or (lambda: datetime.now(UTC))
        self._build_excerpt_path = (
            Path(build_excerpt_path).resolve()
            if build_excerpt_path is not None
            else DEFAULT_BUILD_EXCERPT_PATH
        )
        self._sdk = sdk
        self._dotenv_path = dotenv_path
        self._read_timeout_s = read_timeout_s
        self._write_timeout_s = write_timeout_s
        self._lock = asyncio.Lock()

    @property
    def cutoff(self) -> bool:
        # Persisted under run_dir so restarts and other processes see the same flag.
        return read_cutoff_flag(self.paths)

    @property
    def build_excerpt_path(self) -> Path:
        return self._build_excerpt_path

    def set_cutoff(self, enabled: bool) -> dict[str, Any]:
        cut = write_cutoff_flag(self.paths, bool(enabled))
        return {
            "cutoff": cut,
            "status": "disconnected" if cut else "connected",
            "message": "Memory disconnected" if cut else "Memory connected",
        }

    def _require_connected(self) -> None:
        if read_cutoff_flag(self.paths):
            raise MemoryError("memory_disconnected", "Memory disconnected")

    def _get_sdk(self) -> Any:
        if self._sdk is not None:
            return self._sdk
        configure_cognee_env(self.paths, dotenv_path=self._dotenv_path)
        try:
            import cognee  # lazy import ONLY after env & roots are configured
        except Exception as exc:
            raise MemoryError("memory_unavailable", "Memory runtime could not be loaded.") from exc
        verify_effective_cognee_config(self.paths)
        self._sdk = cognee
        return self._sdk

    def read_readiness(self) -> dict[str, Any]:
        if not self.paths.ready_file.is_file():
            raise MemoryError(
                "not_loaded",
                f"Run '{self.paths.run}' has no ready memory store. Load sample sources first.",
            )
        try:
            data = json.loads(self.paths.ready_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MemoryError("invalid_readiness", "Readiness file could not be read.") from exc

        if not isinstance(data, dict):
            raise MemoryError("invalid_readiness", "Readiness manifest must be a JSON object.")
        if data.get("schema_version") != SCHEMA_VERSION or data.get("run") != self.paths.run:
            raise MemoryError("invalid_readiness", "Readiness manifest does not match this run.")
        if data.get("provider") != EXPECTED_PROVIDER:
            raise MemoryError(
                "provider_drift",
                "Memory store provider/embedding settings do not match the configured runtime.",
            )
        if not _valid_rule_count(data.get("expected_rule_count")):
            raise MemoryError("invalid_readiness", "Invalid expected rule count in readiness.")
        for key in ("offers_dataset_id", "rules_dataset_id"):
            raw_id = data.get(key)
            try:
                UUID(str(raw_id))
            except ValueError as exc:
                raise MemoryError("invalid_readiness", f"Invalid dataset UUID for {key}.") from exc
        if data["offers_dataset_id"] == data["rules_dataset_id"]:
            raise MemoryError(
                "dataset_isolation_error",
                "Offers and rules datasets share the same UUID.",
            )
        for label, keys in (("Contract", _CONTRACT_KEYS), ("Grocery", _GROCERY_KEYS)):
            present = [key in data for key in keys]
            if not any(present):
                continue
            if not all(present):
                raise MemoryError("invalid_readiness", f"{label} memory readiness is incomplete.")
            if not _valid_rule_count(data[keys[2]]):
                raise MemoryError("invalid_readiness", f"Invalid {label.lower()} rule count in readiness.")
            for key in keys[:2]:
                try:
                    UUID(str(data[key]))
                except ValueError as exc:
                    raise MemoryError("invalid_readiness", f"Invalid dataset UUID for {key}.") from exc
        ids = _dataset_ids(data)
        if len(set(ids)) != len(ids):
            raise MemoryError("dataset_isolation_error", "Marketplace datasets must not share a UUID.")
        return data

    async def _remember_one(
        self,
        sdk: Any,
        text: str,
        *,
        dataset_name: str,
        dataset_id: UUID | None = None,
    ) -> UUID:
        kwargs: dict[str, Any] = {
            "dataset_name": dataset_name,
            "run_in_background": False,
            "self_improvement": False,
        }
        if dataset_id is not None:
            kwargs["dataset_id"] = dataset_id
        try:
            result = await asyncio.wait_for(
                sdk.remember(text, **kwargs),
                timeout=self._write_timeout_s,
            )
        except TimeoutError as exc:
            raise MemoryError("memory_timeout", "Memory write timed out.") from exc
        except Exception as exc:
            raise MemoryError("memory_write_failed", "Memory write failed.") from exc

        status = _attr_or_key(result, "status")
        err = _attr_or_key(result, "error")
        after_err = _attr_or_key(result, "after_run_error")
        ds_id_raw = _attr_or_key(result, "dataset_id")
        if status != "completed" or err or after_err or not ds_id_raw:
            raise MemoryError(
                "memory_write_failed",
                f"Memory write for {dataset_name} did not complete cleanly.",
            )
        try:
            returned_uuid = UUID(str(ds_id_raw))
        except ValueError as exc:
            raise MemoryError(
                "memory_write_failed",
                f"Memory write returned an invalid dataset UUID for {dataset_name}.",
            ) from exc
        if dataset_id is not None and returned_uuid != dataset_id:
            raise MemoryError(
                "dataset_isolation_error",
                f"Memory write returned unexpected dataset UUID for {dataset_name}.",
            )
        return returned_uuid

    async def _recall_chunks_with_retry(
        self,
        sdk: Any,
        query: str,
        dataset_ids: list[UUID],
        *,
        top_k: int = 8,
    ) -> list[Any]:
        deadline = time.monotonic() + self._read_timeout_s
        for attempt in range(2):
            remaining = max(0.1, deadline - time.monotonic())
            try:
                entries = await asyncio.wait_for(
                    sdk.recall(
                        query,
                        query_type=sdk.SearchType.CHUNKS,
                        scope="graph",
                        dataset_ids=dataset_ids,
                        top_k=top_k,
                        only_context=False,
                    ),
                    timeout=remaining,
                )
            except TimeoutError as exc:
                raise MemoryError("memory_timeout", "Memory recall timed out.") from exc
            except Exception as exc:
                raise MemoryError("memory_unavailable", "Memory recall failed.") from exc

            if not isinstance(entries, list):
                raise MemoryError("memory_unavailable", "Memory recall returned invalid payload.")

            has_system_marker = any(_attr_or_key(e, "source") == "system" for e in entries)
            if has_system_marker:
                if attempt == 0:
                    continue
                raise MemoryError(
                    "memory_unavailable",
                    "Memory store returned a system marker instead of graph chunks.",
                )
            return entries
        raise MemoryError("memory_unavailable", "Memory recall did not succeed.")  # pragma: no cover

    async def _recall_graph_evidence(
        self,
        sdk: Any,
        dataset_labels: Mapping[str, str],
        *,
        require_each: bool = False,
        query: str = GRAPH_QUERY,
    ) -> tuple[str, list[dict[str, Any]]]:
        all_links: list[dict[str, Any]] = []
        unverified: list[str] = []
        for ds_id_str in dataset_labels:
            entries: list[Any] = []
            try:
                raw_entries = await asyncio.wait_for(
                    sdk.recall(
                        query,
                        query_type=sdk.SearchType.GRAPH_COMPLETION,
                        scope="graph",
                        dataset_ids=[UUID(ds_id_str)],
                        top_k=6,
                        only_context=True,
                        include_references=True,
                    ),
                    timeout=self._read_timeout_s,
                )
                if isinstance(raw_entries, list):
                    entries = raw_entries
            except Exception:
                entries = []
            if entries:
                all_links.extend(_extract_graph_links_from_entries(entries, dataset_labels))
            if not _has_strict_graph_edge(entries, ds_id_str):
                unverified.append(dataset_labels[ds_id_str])

        if require_each and unverified:
            raise MemoryError(
                "graph_unverified",
                "Memory graph returned no verified relationship for: "
                + ", ".join(sorted(unverified))
                + ".",
            )
        if all_links:
            return "verified_evidence_edges", all_links
        return "no_graph_edges", []

    def _parse_market_chunks(
        self,
        entries: list[Any],
        offers_id: str,
        rules_id: str,
        *,
        names: tuple[str, str] = (OFFERS_DATASET, RULES_DATASET),
        correction_id: str = "F1",
        brief_label: str = "From the workshop brief",
    ) -> tuple[list[str], list[str], list[dict[str, Any]]]:
        if not entries:
            raise MemoryError("incomplete_evidence", "Memory recall returned no records.")
        allowed = {offers_id: names[0], rules_id: names[1]}
        offer_texts: list[str] = []
        rule_texts: list[str] = []
        excerpts: list[dict[str, Any]] = []

        for entry in entries:
            source = _attr_or_key(entry, "source")
            kind = _enum_name(_attr_or_key(entry, "kind")).lower()
            search_type = _enum_name(_attr_or_key(entry, "search_type")).upper()
            ds_id = str(_attr_or_key(entry, "dataset_id") or "")
            text = _attr_or_key(entry, "text")

            if source != "graph" or kind != "chunk" or search_type != "CHUNKS":
                raise MemoryError(
                    "invalid_chunk_entry",
                    "Memory recall returned an entry with unexpected source or type.",
                )
            if ds_id not in allowed:
                raise MemoryError(
                    "unexpected_dataset",
                    "Memory recall returned an entry from an unrecognized dataset.",
                )
            if not isinstance(text, str) or not text.strip():
                raise MemoryError("malformed_evidence", "Memory chunk text is empty.")

            ds_name = allowed[ds_id]
            metadata = _attr_or_key(entry, "metadata") or {}
            if not isinstance(metadata, Mapping):
                metadata = {}
            words = text.strip().split()
            record_id = words[0]
            version = words[1] if len(words) > 1 and re.fullmatch(r"v[1-9][0-9]?", words[1]) else "v1"
            if ds_id == offers_id:
                offer_texts.append(text)
            else:
                rule_texts.append(text)

            excerpts.append(
                {
                    "record_id": record_id,
                    "dataset_name": ds_name,
                    "dataset_id": ds_id,
                    "source_label": (
                        "From the seller bulletin"
                        if ds_name == names[0]
                        else (f"From your correction {version}" if record_id == correction_id else brief_label)
                    ),
                    "text": " ".join(text.strip().split()),
                    "data_id": _sanitize_label(metadata.get("data_id")) or None,
                    "chunk_id": _sanitize_label(metadata.get("chunk_id")) or None,
                }
            )
        return offer_texts, rule_texts, excerpts

    async def load_seeds(
        self,
        offers_path: Path,
        brief_path: Path,
    ) -> dict[str, Any]:
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            if self.paths.ready_file.exists():
                raise MemoryError(
                    "already_loaded",
                    f"Run '{self.paths.run}' is already loaded. Choose a fresh run name to reload.",
                )
            try:
                offer_lines = [
                    line.strip()
                    for line in offers_path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                brief_lines = [
                    line.strip()
                    for line in brief_path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
            except (OSError, UnicodeDecodeError) as exc:
                raise MemoryError(
                    "invalid_seed_files",
                    "Seed files could not be read as UTF-8 text files.",
                ) from exc
            try:
                parsed_offers = [parse_offer_record(line) for line in offer_lines]
                parsed_rules = [parse_rule_record(line) for line in brief_lines]
            except EvidenceError as exc:
                raise MemoryError(exc.code, exc.message) from exc
            if {o.record_id for o in parsed_offers} != {"M1", "P1"} or {
                r.record_id for r in parsed_rules
            } != {"B1"}:
                raise MemoryError(
                    "invalid_seed_files",
                    "Seed files must contain M1 and P1 offers plus B1 brief.",
                )

            self._require_clean_store()
            sdk = self._get_sdk()
            t0 = time.perf_counter()
            # Never cleared: any later load attempt on this run sees a dirty store.
            _atomic_write_json(
                self.paths.run_dir / LOADING_MARKER_NAME,
                {"run": self.paths.run, "started": True},
            )

            offer_uuids: set[UUID] = set()
            for rec in parsed_offers:
                ds_uuid = await self._remember_one(sdk, rec.text, dataset_name=OFFERS_DATASET)
                offer_uuids.add(ds_uuid)
            if len(offer_uuids) != 1:
                raise MemoryError(
                    "dataset_isolation_error",
                    "Offer records resolved to inconsistent dataset UUIDs.",
                )
            offers_uuid = next(iter(offer_uuids))

            rule_uuids: set[UUID] = set()
            for rec in parsed_rules:
                ds_uuid = await self._remember_one(sdk, rec.text, dataset_name=RULES_DATASET)
                rule_uuids.add(ds_uuid)
            if len(rule_uuids) != 1:
                raise MemoryError(
                    "dataset_isolation_error",
                    "Rule records resolved to inconsistent dataset UUIDs.",
                )
            rules_uuid = next(iter(rule_uuids))

            if offers_uuid == rules_uuid:
                raise MemoryError(
                    "dataset_isolation_error",
                    "Offers and rules domains must have distinct dataset UUIDs.",
                )

            # Verify full CHUNKS readback and decision before marking ready.
            entries = await self._recall_chunks_with_retry(
                sdk, RECALL_QUERY, [offers_uuid, rules_uuid], top_k=8
            )
            offer_texts, rule_texts, excerpts = self._parse_market_chunks(
                entries, str(offers_uuid), str(rules_uuid)
            )
            try:
                decision = decide_from_records(offer_texts, rule_texts, expected_rule_count=1)
            except EvidenceError as exc:
                raise MemoryError(exc.code, exc.message) from exc

            dataset_labels = {
                str(offers_uuid): OFFERS_DATASET,
                str(rules_uuid): RULES_DATASET,
            }
            graph_status, graph_links = await self._recall_graph_evidence(
                sdk, dataset_labels, require_each=True
            )

            ready_manifest = {
                "schema_version": SCHEMA_VERSION,
                "run": self.paths.run,
                "provider": dict(EXPECTED_PROVIDER),
                "offers_dataset_id": str(offers_uuid),
                "rules_dataset_id": str(rules_uuid),
                "expected_rule_count": 1,
                "build_dataset_id": None,
                "build_checkpoint_id": None,
            }
            _atomic_write_json(self.paths.ready_file, ready_manifest)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "status": "loaded",
                "run": self.paths.run,
                "pid": os.getpid(),
                "offers_dataset_id": str(offers_uuid),
                "rules_dataset_id": str(rules_uuid),
                "expected_rule_count": 1,
                "graph_status": graph_status,
                "graph_links": graph_links,
                "excerpts": excerpts,
                "decision": decision,
                "timing_ms": elapsed_ms,
            }

    def _require_clean_store(self) -> None:
        if os.path.lexists(self.paths.run_dir / LOADING_MARKER_NAME):
            raise MemoryError(
                "store_not_clean",
                f"Run '{self.paths.run}' already had a load attempt. Choose a fresh run name.",
            )
        for root in (self.paths.system_root, self.paths.data_root):
            try:
                dirty = any(root.iterdir())
            except OSError as exc:
                raise MemoryError("store_not_clean", "Memory store could not be inspected.") from exc
            if dirty:
                raise MemoryError(
                    "store_not_clean",
                    f"Run '{self.paths.run}' memory store already holds data. Choose a fresh run name.",
                )

    async def _recall_unlocked(
        self,
        ready: Mapping[str, Any],
        *,
        include_graph: bool = True,
        require_graph: bool = False,
    ) -> dict[str, Any]:
        sdk = self._get_sdk()
        offers_id = str(ready["offers_dataset_id"])
        rules_id = str(ready["rules_dataset_id"])
        expected_rule_count = int(ready["expected_rule_count"])

        t0 = time.perf_counter()
        entries = await self._recall_chunks_with_retry(
            sdk, RECALL_QUERY, [UUID(offers_id), UUID(rules_id)], top_k=_recall_top_k(2, expected_rule_count)
        )
        recall_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        offer_texts, rule_texts, excerpts = self._parse_market_chunks(
            entries, offers_id, rules_id
        )
        try:
            decision = decide_from_records(
                offer_texts, rule_texts, expected_rule_count=expected_rule_count
            )
        except EvidenceError as exc:
            raise MemoryError(exc.code, exc.message) from exc

        dataset_labels = {offers_id: OFFERS_DATASET, rules_id: RULES_DATASET}
        graph_status = "skipped"
        graph_links: list[dict[str, Any]] = []
        if include_graph:
            graph_status, graph_links = await self._recall_graph_evidence(
                sdk, dataset_labels, require_each=require_graph
            )

        return {
            "status": decision["status"],
            "run": self.paths.run,
            "pid": os.getpid(),
            "decision": decision,
            "evidence": {
                "sources": [
                    {"dataset_name": OFFERS_DATASET, "dataset_id": offers_id, "label": "Seller bulletin"},
                    {"dataset_name": RULES_DATASET, "dataset_id": rules_id, "label": "Workshop brief & rules"},
                ],
                "excerpts": excerpts,
                "graph_status": graph_status,
                "graph_links": graph_links,
            },
            "readiness": {
                "offers_dataset_id": offers_id,
                "rules_dataset_id": rules_id,
                "expected_rule_count": expected_rule_count,
                "build_loaded": bool(ready.get("build_dataset_id")),
            },
            "timing_ms": {
                "recall_ms": recall_ms,
                "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            },
        }

    async def recall_evidence(self, *, include_graph: bool = True) -> dict[str, Any]:
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = self.read_readiness()
            recalled = await self._recall_unlocked(ready, include_graph=include_graph)
            await self._attach_reasons(recalled)
            # A cut applied while recall was in flight must still stop the caller.
            self._require_connected()
            return recalled

    async def record_feedback(self, mode: str, cap: int, *, taught: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Store a caption rule as the next version of F1 (README "Rule history")."""
        return await self._record_correction(
            mode,
            cap,
            recall=self._recall_unlocked,
            ready_for=lambda ready: ready,
            count_key="expected_rule_count",
            dataset_key="rules_dataset_id",
            dataset_name=RULES_DATASET,
            sentence=format_feedback_sentence,
            rule_id="F1",
            taught=taught,
        )

    async def _record_correction(
        self,
        mode: str,
        cap: int,
        *,
        recall: Any,
        ready_for: Any,
        count_key: str,
        dataset_key: str,
        dataset_name: str,
        sentence: Any,
        rule_id: str,
        taught: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Write a new rule as the next correction version; the rule Harbor already follows is a no-op.

        Readiness counts the brief plus every version, so a restarted buyer must recall the whole
        history (v1..vN) or fail closed. The brief's cap stays the ceiling for every version.
        ``taught`` links a version made in the chat to its note: the record names the note by id
        and the buyer's own words are kept beside it in session memory, under the same lock.
        """
        self._require_connected()
        if isinstance(cap, bool) or not isinstance(cap, int):
            raise MemoryError("invalid_feedback", "Budget cap must be an integer.")
        taught = _check_taught(taught)
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = ready_for(self.read_readiness())
            current = await recall(ready, include_graph=False)
            rules = current["decision"]["rules"]
            brief, history = rules[0], rules[1:]
            latest = history[-1] if history else brief
            if (mode, cap) == (latest["mode"], latest["cap"]):
                verified = await recall(ready, include_graph=True)
                await self._attach_reasons(verified)
                verified.update(mutated=False, feedback_text=latest["text"], version=len(history))
                return verified
            version = len(history) + 1
            saved = self._clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            if history and history[-1]["saved_at"]:
                saved = max(saved, history[-1]["saved_at"])  # a clock step back never reorders history
            try:
                text = sentence(
                    mode,
                    cap,
                    max_cap=int(brief["cap"]),
                    version=min(version, MAX_CORRECTION_VERSIONS),
                    saved_at=saved,
                    note=taught["note"] if taught else None,
                )
            except ValueError as exc:
                raise MemoryError("invalid_feedback", str(exc)) from exc
            if version > MAX_CORRECTION_VERSIONS:
                raise MemoryError(
                    "too_many_corrections",
                    f"This run already holds {MAX_CORRECTION_VERSIONS} versions of this rule; "
                    "start a new run to keep teaching Harbor.",
                )

            sdk = self._get_sdk()
            rules_uuid = UUID(str(ready[dataset_key]))
            self._require_connected()
            # Remove readiness before mutating so a crash or failure fails closed.
            self.paths.ready_file.unlink(missing_ok=True)
            await self._remember_one(sdk, text, dataset_name=dataset_name, dataset_id=rules_uuid)
            updated = {**ready, count_key: version + 1}
            verified = await recall(updated, include_graph=True, require_graph=True)
            _atomic_write_json(self.paths.ready_file, updated)
            if taught:
                # The rule is stored and verified; the words beside it can still fail on their own.
                try:
                    await asyncio.wait_for(
                        self._write_reason(rule_id, version, taught), timeout=self._write_timeout_s
                    )
                except Exception as exc:
                    _LOG.warning("rule_reason_write_failed (%s)", type(exc).__name__)
                    verified["reason_error"] = {
                        "code": "reason_not_saved",
                        "message": "Cognee did not keep your words with this rule version.",
                    }
            await self._attach_reasons(verified)
            verified.update(mutated=True, feedback_text=text, version=version)
            return verified

    # --- Why each rule changed: the buyer's words beside each version taught in the chat ---

    async def _write_reason(self, rule_id: str, version: int, taught: Mapping[str, Any]) -> None:
        """Keep the buyer's own words for one rule version, then confirm them by reading back."""
        store = self._session()
        context = json.dumps(
            {"rule": rule_id, "version": version, "note": taught["note"], "said_at": taught["said_at"]},
            sort_keys=True,
        )
        await store.write_turn(
            RULE_REASONS_SESSION, question=taught["words"], answer=taught["content"], context=context
        )
        if (rule_id, version, taught["note"]) not in await self._read_reasons():
            raise SessionStoreError("reason_not_saved", "Cognee did not confirm the words for this rule.")

    async def _read_reasons(self) -> dict[tuple[str, int, str], dict[str, Any]]:
        """Every kept reason, by (rule, version, note). Session cache read: no LLM, no graph."""
        reasons: dict[tuple[str, int, str], dict[str, Any]] = {}
        for turn in await self._session().read_turns(RULE_REASONS_SESSION):
            try:
                link = json.loads(turn["context"])
            except (TypeError, ValueError):
                continue
            words = turn.get("question")
            if (
                not isinstance(link, dict) or set(link) != _REASON_KEYS
                or link["rule"] not in ("F1", "F2", "F3")
                or isinstance(link["version"], bool) or not isinstance(link["version"], int)
                or not 1 <= link["version"] <= MAX_CORRECTION_VERSIONS
                or not isinstance(link["note"], str) or not NOTE_ID_RE.fullmatch(link["note"])
                or not (link["said_at"] is None or (isinstance(link["said_at"], str) and len(link["said_at"]) <= 40))
                or not isinstance(words, str) or not 0 < len(words.strip()) <= MAX_TURN_CHARS
            ):
                continue
            reasons[(link["rule"], link["version"], link["note"])] = {
                "words": words.strip(), "said_at": link["said_at"], "note": link["note"],
            }
        return reasons

    async def _attach_reasons(self, recalled: MutableMapping[str, Any]) -> None:
        """Give each version taught in the chat its words, when the link to its note checks out.

        Called with the memory lock held. A version shows words only when its record names the
        same note as the kept reason; a missing or unreadable reason shows none and never stops
        the recall.
        """
        rules = ((recalled.get("decision") or {}).get("rules")) or []
        linked = [r for r in rules if r.get("kind") == "feedback" and r.get("note")]
        if not linked:
            return
        try:
            reasons = await asyncio.wait_for(self._read_reasons(), timeout=self._read_timeout_s)
        except Exception as exc:
            _LOG.warning("rule_reason_read_failed (%s)", type(exc).__name__)
            recalled["reasons_error"] = "session_unavailable"
            return
        for row in linked:
            row["reason"] = reasons.get((row["record_id"], int(row["version"]), row["note"]))

    # --- Chat session memory (Cognee session cache) ---------------------------------------

    def _session(self) -> Any:
        if self._session_store is None:
            self._session_store = CogneeSessionStore(self._get_sdk())
        return self._session_store

    async def _locked_session(self, work: Any, *, timeout: float) -> Any:
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            store = self._session()
            try:
                out = await asyncio.wait_for(work(store), timeout=timeout)
            except MemoryError:
                raise
            except SessionStoreError as exc:
                raise MemoryError(exc.code, exc.message) from exc
            except ChatSessionError as exc:
                raise MemoryError("bad_request", exc.message) from exc
            except TimeoutError as exc:
                raise MemoryError("memory_timeout", "Session memory timed out.") from exc
            except Exception as exc:
                # Only the exception class is logged: Cognee messages can carry session content.
                _LOG.warning("session_memory_error (%s)", type(exc).__name__)
                raise MemoryError("session_unavailable", "Session memory is unavailable.") from exc
            # A cut applied while the call was in flight must still stop the caller.
            self._require_connected()
            return out

    @staticmethod
    def _session_view(session_id: str, turns: list[dict[str, Any]], notes: list[dict[str, Any]]) -> dict[str, Any]:
        state = latest_filters(turns)
        promoted = promoted_entries(turns)
        views = []
        for raw in notes:
            view = note_view(raw)
            if view is not None:
                view["permanent"] = promoted.get(view["id"])
                views.append(view)
        return {
            "session_id": session_id,
            "turns": sum(1 for t in turns if FilterState.from_context(t.get("context")) is not None),
            "filters": state.to_dict() if state else None,
            "notes": views,
        }

    async def session_read(self, session_id: str) -> dict[str, Any]:
        """The conversation's latest filters and notes, recalled from Cognee session memory."""
        sid = check_session_id_shape(session_id)

        async def work(store: Any) -> dict[str, Any]:
            return self._session_view(sid, await store.read_turns(sid), await store.notes(sid))

        return await self._locked_session(work, timeout=self._read_timeout_s)

    async def session_write(
        self,
        session_id: str,
        *,
        message: str,
        reply: str,
        filters: Mapping[str, Any],
        note: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store one applied turn (and an optional note), then read both back to confirm them."""
        sid = check_session_id_shape(session_id)
        state = FilterState.from_dict(filters)
        for text in (message, reply):
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_TURN_CHARS:
                raise MemoryError("bad_request", "A session turn needs short text.")

        async def work(store: Any) -> dict[str, Any]:
            qa_id = await store.write_turn(sid, question=message, answer=reply, context=state.to_context())
            turns = await store.read_turns(sid)
            if not any(t["qa_id"] == qa_id and FilterState.from_context(t["context"]) == state for t in turns):
                raise SessionStoreError("session_write_failed", "Cognee did not confirm this turn in session memory.")
            note_result = await self._store_note(store, sid, note, qa_id) if note is not None else None
            view = self._session_view(sid, turns, await store.notes(sid))
            return {**view, "stored": {"qa_id": qa_id, "filters": state.to_dict()}, "note": note_result}

        return await self._locked_session(work, timeout=self._write_timeout_s)

    @staticmethod
    async def _store_note(store: Any, sid: str, note: Mapping[str, Any], qa_id: str) -> dict[str, Any]:
        """Store a note through Cognee and confirm it by reading it back. Never raises."""
        failed = {"ok": False, "code": "note_failed", "message": "Cognee did not store the note."}
        if not isinstance(note, Mapping) or set(note) != {"kind", "section", "content", "confidence"}:
            return {**failed, "code": "invalid_note", "message": "Harbor could not word this note."}
        try:
            before = {n["id"] for n in await store.notes(sid)}
            entry_id = await store.add_note(
                sid,
                section=note["section"],
                content=note["content"],
                confidence=float(note["confidence"]),
                source_id=qa_id,
            )
            after = {n["id"]: n for n in await store.notes(sid)}
        except SessionStoreError as exc:
            return {"ok": False, "code": exc.code, "message": exc.message}
        except Exception:
            return failed
        if not entry_id or entry_id not in after or note_view(after[entry_id]) is None:
            return failed
        return {"ok": True, "new": entry_id not in before, "note": note_view(after[entry_id])}

    async def note_rate(self, session_id: str, entry_id: str, rating: str) -> dict[str, Any]:
        """Count one helpful or harmful rating on a note, confirmed by reading it back."""
        sid = check_session_id_shape(session_id)
        if rating not in ("helpful", "harmful") or not isinstance(entry_id, str) or not 0 < len(entry_id) <= 100:
            raise MemoryError("bad_request", "Rate a note as helpful or harmful.")
        key = f"{rating}_count"

        async def work(store: Any) -> dict[str, Any]:
            before = {n["id"]: n for n in await store.notes(sid)}
            if entry_id not in before:
                raise SessionStoreError("note_not_found", "Harbor can’t find that note in this conversation.")
            await store.rate_note(sid, entry_id, rating)
            notes = await store.notes(sid)
            after = next((n for n in notes if n["id"] == entry_id), None)
            if after is None or int(after.get(key) or 0) != int(before[entry_id].get(key) or 0) + 1:
                raise SessionStoreError("rating_failed", "Cognee did not record the rating.")
            view = self._session_view(sid, await store.read_turns(sid), notes)
            return {**view, "rated": note_view(after)}

        return await self._locked_session(work, timeout=self._write_timeout_s)

    async def note_promote(self, session_id: str, entry_id: str) -> dict[str, Any]:
        """Copy one confirmed note into its own session, so improve() distills only that note."""
        sid = check_session_id_shape(session_id)
        if not isinstance(entry_id, str) or not 0 < len(entry_id) <= 100:
            raise MemoryError("bad_request", "Choose a note to make permanent.")
        pid = permanent_session_id(sid, entry_id)

        async def work(store: Any) -> dict[str, Any]:
            notes = {n["id"]: n for n in await store.notes(sid)}
            note = notes.get(entry_id)
            if note is None:
                raise SessionStoreError("note_not_found", "Harbor can’t find that note in this conversation.")
            view = note_view(note)
            if view is None or not view["usable"]:
                raise SessionStoreError(
                    "note_not_usable",
                    "This note was rated harmful or is below 75% confidence, so Harbor won’t make it permanent.",
                )
            turns = await store.read_turns(sid)
            sources = set(note.get("source_qa_ids") or []) | set(note.get("source_feedback_ids") or [])
            source = next((t for t in turns if t["qa_id"] in sources), None)
            if not await store.read_turns(pid):
                await store.write_turn(
                    pid,
                    question=(source or {}).get("question") or note["content"],
                    answer=note["content"],
                    context=(source or {}).get("context") or "",
                )
            p_turns = await store.read_turns(pid)
            if not p_turns:
                raise SessionStoreError("session_write_failed", "Cognee did not store the note for distillation.")
            p_entry = await store.add_note(
                pid,
                section=note["section"],
                content=note["content"],
                confidence=float(note["confidence"]),
                source_id=p_turns[0]["qa_id"],
            )
            p_note = next((n for n in await store.notes(pid) if n["id"] == p_entry), None)
            if p_note is None:
                raise SessionStoreError("note_failed", "Cognee did not store the note for distillation.")
            # The click confirms the note: Cognee's distillation counts that helpful rating.
            if int(p_note.get("helpful_count") or 0) == 0:
                await store.rate_note(pid, p_entry, "helpful")
            if int(note.get("helpful_count") or 0) == 0:
                await store.rate_note(sid, entry_id, "helpful")
            confirmed = next((n for n in await store.notes(pid) if n["id"] == p_entry), None)
            if confirmed is None or int(confirmed.get("helpful_count") or 0) < 1:
                raise SessionStoreError("rating_failed", "Cognee did not record your confirmation.")
            # Made permanent before in this conversation: improve() would find nothing new.
            already = promoted_entries(turns).get(entry_id)
            # What the buyer said that made this note, and when: the reason a rule keeps.
            words = (source or {}).get("question", "").strip()
            said = {"words": words, "at": (source or {}).get("time") or None} if words else None
            return {"note": view, "permanent_session": pid, "already": already, "said": said}

        return await self._locked_session(work, timeout=self._write_timeout_s)

    async def session_distill(self, session_id: str, entry_id: str) -> dict[str, Any]:
        """Run Cognee improve() over the note's own session only. The buyer's click starts this."""
        pid = permanent_session_id(check_session_id_shape(session_id), entry_id)

        async def work(store: Any) -> dict[str, Any]:
            return await store.improve([pid])

        return await self._locked_session(work, timeout=self._improve_timeout_s)

    async def record_promotion(self, session_id: str, entry_id: str, *, rule: bool, distilled: bool, summary: str) -> dict[str, Any]:
        """Note in the conversation's own session memory that this note was made permanent."""
        sid = check_session_id_shape(session_id)

        async def work(store: Any) -> dict[str, Any]:
            await store.write_turn(
                sid,
                question="Make this a permanent rule.",
                answer=summary[:MAX_TURN_CHARS],
                context=promotion_context(entry_id, {"rule": rule, "distilled": distilled}),
            )
            return self._session_view(sid, await store.read_turns(sid), await store.notes(sid))

        return await self._locked_session(work, timeout=self._write_timeout_s)

    async def permanent_notes(self, items: Sequence[Mapping[str, Any]]) -> dict[str, bool]:
        """Whether each pinned note is still confirmed in the session improve() distilled it from.

        True: its own permanent session holds it with a helpful rating and no harmful one, and
        the conversation's note was never rated harmful. Session cache reads only: no LLM call
        and no graph search, so pins can be checked at every startup.
        """
        checked: list[tuple[str, str, str, str]] = []
        for item in items:
            if not isinstance(item, Mapping) or set(item) != {"pin_id", "session_id", "entry_id", "content"}:
                raise MemoryError("bad_request", "Check pinned notes by pin, conversation, note and wording.")
            pid, sid, eid, content = item["pin_id"], item["session_id"], item["entry_id"], item["content"]
            if (
                not isinstance(pid, str) or not 0 < len(pid) <= 40
                or not isinstance(eid, str) or not 0 < len(eid) <= 100
                or not isinstance(content, str) or not 0 < len(content) <= 400
            ):
                raise MemoryError("bad_request", "Check pinned notes by pin, conversation, note and wording.")
            checked.append((pid, check_session_id_shape(sid), eid, content))

        async def work(store: Any) -> dict[str, bool]:
            out: dict[str, bool] = {}
            for pin, sid, eid, content in checked:
                kept = [note_view(n) for n in await store.notes(permanent_session_id(sid, eid))]
                confirmed = any(
                    v is not None and v["content"] == content and v["helpful"] >= 1 and v["harmful"] == 0 for v in kept
                )
                source = next((note_view(n) for n in await store.notes(sid) if n.get("id") == eid), None)
                out[pin] = confirmed and (source is None or source["harmful"] == 0)
            return out

        return await self._locked_session(work, timeout=self._read_timeout_s)

    def _recall_for_product(self, product: str) -> Any:
        recalls = {
            "captions": self.recall_evidence,
            "contract_review": self.recall_contract_evidence,
            "groceries": self.recall_grocery_evidence,
        }
        if product not in recalls:
            raise MemoryError("bad_request", f"Unknown product '{product}'.")
        return recalls[product]

    async def rule_state(self, product: str = "captions") -> dict[str, Any]:
        """A product's brief (B1, B2 or B3) and its latest correction version, freshly recalled.

        A permanent rule from the chat can only lower the brief's cap, and the thread names
        the rule it replaces.
        """
        recall = self._recall_for_product(product)
        rules = (await recall(include_graph=False))["decision"]["rules"]
        brief = next(r for r in rules if r["kind"] == "brief")
        versions = [r for r in rules if r["kind"] == "feedback"]
        latest = versions[-1] if versions else None
        return {
            "brief": {"mode": brief["mode"], "cap": int(brief["cap"])},
            "latest": None if latest is None else {
                "mode": latest["mode"], "cap": int(latest["cap"]), "version": int(latest.get("version") or 1),
            },
        }

    # --- contract review memory: same proof as captions, in two more datasets -------------

    async def load_contracts(self, contracts_path: Path) -> dict[str, Any]:
        """Add contract offers (C1, C2, W1) and brief B2 to a loaded run, once."""
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = self.read_readiness()
            if "contract_offers_dataset_id" in ready:
                raise MemoryError("already_loaded", f"Run '{self.paths.run}' already has contract memory.")
            marker = self.paths.run_dir / CONTRACT_LOADING_MARKER_NAME
            if os.path.lexists(marker):
                raise MemoryError(
                    "store_not_clean",
                    f"Run '{self.paths.run}' already had a contract load attempt. Choose a fresh run name.",
                )
            try:
                lines = [
                    line.strip()
                    for line in Path(contracts_path).read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
            except (OSError, UnicodeDecodeError) as exc:
                raise MemoryError("invalid_seed_files", "Contract seed file could not be read as UTF-8 text.") from exc
            try:
                rule_lines = [line for line in lines if line.startswith("B2 ")]
                parsed_rules = [parse_contract_rule_record(line) for line in rule_lines]
                parsed_offers = [parse_contract_offer_record(line) for line in lines if line not in rule_lines]
            except EvidenceError as exc:
                raise MemoryError(exc.code, exc.message) from exc
            if sorted(o.record_id for o in parsed_offers) != ["C1", "C2", "W1"] or [
                r.record_id for r in parsed_rules
            ] != ["B2"]:
                raise MemoryError(
                    "invalid_seed_files", "Contract seed file must contain C1, C2 and W1 offers plus the B2 brief."
                )

            sdk = self._get_sdk()
            t0 = time.perf_counter()
            # Never cleared: a failed contract load leaves a dirty store that must not be retried.
            _atomic_write_json(marker, {"run": self.paths.run, "started": True})
            offer_uuids = {
                await self._remember_one(sdk, rec.text, dataset_name=CONTRACT_OFFERS_DATASET) for rec in parsed_offers
            }
            rule_uuids = {
                await self._remember_one(sdk, rec.text, dataset_name=CONTRACT_RULES_DATASET) for rec in parsed_rules
            }
            if len(offer_uuids) != 1 or len(rule_uuids) != 1:
                raise MemoryError("dataset_isolation_error", "Contract records resolved to inconsistent dataset UUIDs.")
            offers_uuid, rules_uuid = next(iter(offer_uuids)), next(iter(rule_uuids))
            existing = set(_dataset_ids(ready))
            if offers_uuid == rules_uuid or {str(offers_uuid), str(rules_uuid)} & existing:
                raise MemoryError("dataset_isolation_error", "Contract datasets must have their own UUIDs.")

            updated = {
                **ready,
                "contract_offers_dataset_id": str(offers_uuid),
                "contract_rules_dataset_id": str(rules_uuid),
                "contract_expected_rule_count": 1,
            }
            verified = await self._recall_contract_unlocked(updated, include_graph=True, require_graph=True)
            _atomic_write_json(self.paths.ready_file, updated)
            verified.update(
                status="loaded",
                contract_offers_dataset_id=str(offers_uuid),
                contract_rules_dataset_id=str(rules_uuid),
                load_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
            return verified

    def _contract_ready(self, ready: Mapping[str, Any]) -> Mapping[str, Any]:
        if "contract_offers_dataset_id" not in ready:
            raise MemoryError(
                "not_loaded",
                f"Run '{self.paths.run}' has no contract review memory. Load the contract sample first.",
            )
        return ready

    async def _recall_contract_unlocked(
        self,
        ready: Mapping[str, Any],
        *,
        include_graph: bool = True,
        require_graph: bool = False,
    ) -> dict[str, Any]:
        sdk = self._get_sdk()
        offers_id = str(ready["contract_offers_dataset_id"])
        rules_id = str(ready["contract_rules_dataset_id"])
        expected = int(ready["contract_expected_rule_count"])
        t0 = time.perf_counter()
        entries = await self._recall_chunks_with_retry(
            sdk, CONTRACT_RECALL_QUERY, [UUID(offers_id), UUID(rules_id)], top_k=_recall_top_k(3, expected)
        )
        recall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        offer_texts, rule_texts, excerpts = self._parse_market_chunks(
            entries,
            offers_id,
            rules_id,
            names=(CONTRACT_OFFERS_DATASET, CONTRACT_RULES_DATASET),
            correction_id="F2",
            brief_label="From the contract brief",
        )
        try:
            decision = decide_contract_from_records(offer_texts, rule_texts, expected_rule_count=expected)
        except EvidenceError as exc:
            raise MemoryError(exc.code, exc.message) from exc
        graph_status, graph_links = "skipped", []
        if include_graph:
            graph_status, graph_links = await self._recall_graph_evidence(
                sdk,
                {offers_id: CONTRACT_OFFERS_DATASET, rules_id: CONTRACT_RULES_DATASET},
                require_each=require_graph,
                query=CONTRACT_GRAPH_QUERY,
            )
        return {
            "status": decision["status"],
            "run": self.paths.run,
            "pid": os.getpid(),
            "decision": decision,
            "evidence": {
                "sources": [
                    {"dataset_name": CONTRACT_OFFERS_DATASET, "dataset_id": offers_id, "label": "Contract seller bulletin"},
                    {"dataset_name": CONTRACT_RULES_DATASET, "dataset_id": rules_id, "label": "Contract brief & corrections"},
                ],
                "excerpts": excerpts,
                "graph_status": graph_status,
                "graph_links": graph_links,
            },
            "readiness": {
                "offers_dataset_id": offers_id,
                "rules_dataset_id": rules_id,
                "expected_rule_count": expected,
                "contract_expected_rule_count": expected,
                "build_loaded": bool(ready.get("build_dataset_id")),
            },
            "timing_ms": {
                "recall_ms": recall_ms,
                "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            },
        }

    async def recall_contract_evidence(self, *, include_graph: bool = True) -> dict[str, Any]:
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = self._contract_ready(self.read_readiness())
            recalled = await self._recall_contract_unlocked(ready, include_graph=include_graph)
            await self._attach_reasons(recalled)
            self._require_connected()
            return recalled

    async def record_contract_feedback(
        self, mode: str, cap: int, *, taught: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """Store a contract review rule as the next version of F2, as captions do with F1."""
        return await self._record_correction(
            mode,
            cap,
            recall=self._recall_contract_unlocked,
            ready_for=self._contract_ready,
            count_key="contract_expected_rule_count",
            dataset_key="contract_rules_dataset_id",
            dataset_name=CONTRACT_RULES_DATASET,
            sentence=format_contract_feedback_sentence,
            rule_id="F2",
            taught=taught,
        )

    # --- grocery memory: same proof as captions and contracts, in two more datasets --------

    async def load_groceries(self, groceries_path: Path) -> dict[str, Any]:
        """Add grocery offers (G1-G5) and brief B3 to a loaded run, once."""
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = self.read_readiness()
            if "grocery_offers_dataset_id" in ready:
                raise MemoryError("already_loaded", f"Run '{self.paths.run}' already has grocery memory.")
            marker = self.paths.run_dir / GROCERY_LOADING_MARKER_NAME
            if os.path.lexists(marker):
                raise MemoryError(
                    "store_not_clean",
                    f"Run '{self.paths.run}' already had a grocery load attempt. Choose a fresh run name.",
                )
            try:
                lines = [
                    line.strip()
                    for line in Path(groceries_path).read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
            except (OSError, UnicodeDecodeError) as exc:
                raise MemoryError("invalid_seed_files", "Grocery seed file could not be read as UTF-8 text.") from exc
            try:
                rule_lines = [line for line in lines if line.startswith("B3 ")]
                parsed_rules = [parse_grocery_rule_record(line) for line in rule_lines]
                parsed_offers = [parse_grocery_offer_record(line) for line in lines if line not in rule_lines]
            except EvidenceError as exc:
                raise MemoryError(exc.code, exc.message) from exc
            if sorted(o.record_id for o in parsed_offers) != ["G1", "G2", "G3", "G4", "G5"] or [
                r.record_id for r in parsed_rules
            ] != ["B3"]:
                raise MemoryError(
                    "invalid_seed_files", "Grocery seed file must contain G1-G5 offers plus the B3 brief."
                )

            sdk = self._get_sdk()
            t0 = time.perf_counter()
            # Never cleared: a failed grocery load leaves a dirty store that must not be retried.
            _atomic_write_json(marker, {"run": self.paths.run, "started": True})
            offer_uuids = {
                await self._remember_one(sdk, rec.text, dataset_name=GROCERY_OFFERS_DATASET) for rec in parsed_offers
            }
            rule_uuids = {
                await self._remember_one(sdk, rec.text, dataset_name=GROCERY_RULES_DATASET) for rec in parsed_rules
            }
            if len(offer_uuids) != 1 or len(rule_uuids) != 1:
                raise MemoryError("dataset_isolation_error", "Grocery records resolved to inconsistent dataset UUIDs.")
            offers_uuid, rules_uuid = next(iter(offer_uuids)), next(iter(rule_uuids))
            existing = set(_dataset_ids(ready))
            if offers_uuid == rules_uuid or {str(offers_uuid), str(rules_uuid)} & existing:
                raise MemoryError("dataset_isolation_error", "Grocery datasets must have their own UUIDs.")

            updated = {
                **ready,
                "grocery_offers_dataset_id": str(offers_uuid),
                "grocery_rules_dataset_id": str(rules_uuid),
                "grocery_expected_rule_count": 1,
            }
            verified = await self._recall_grocery_unlocked(updated, include_graph=True, require_graph=True)
            _atomic_write_json(self.paths.ready_file, updated)
            verified.update(
                status="loaded",
                grocery_offers_dataset_id=str(offers_uuid),
                grocery_rules_dataset_id=str(rules_uuid),
                load_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
            return verified

    def _grocery_ready(self, ready: Mapping[str, Any]) -> Mapping[str, Any]:
        if "grocery_offers_dataset_id" not in ready:
            raise MemoryError(
                "not_loaded",
                f"Run '{self.paths.run}' has no grocery memory. Load the grocery sample first.",
            )
        return ready

    async def _recall_grocery_unlocked(
        self,
        ready: Mapping[str, Any],
        *,
        include_graph: bool = True,
        require_graph: bool = False,
    ) -> dict[str, Any]:
        sdk = self._get_sdk()
        offers_id = str(ready["grocery_offers_dataset_id"])
        rules_id = str(ready["grocery_rules_dataset_id"])
        expected = int(ready["grocery_expected_rule_count"])
        t0 = time.perf_counter()
        entries = await self._recall_chunks_with_retry(
            sdk, GROCERY_RECALL_QUERY, [UUID(offers_id), UUID(rules_id)], top_k=_recall_top_k(5, expected)
        )
        recall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        offer_texts, rule_texts, excerpts = self._parse_market_chunks(
            entries,
            offers_id,
            rules_id,
            names=(GROCERY_OFFERS_DATASET, GROCERY_RULES_DATASET),
            correction_id="F3",
            brief_label="From the grocery brief",
        )
        try:
            decision = decide_grocery_from_records(offer_texts, rule_texts, expected_rule_count=expected)
        except EvidenceError as exc:
            raise MemoryError(exc.code, exc.message) from exc
        graph_status, graph_links = "skipped", []
        if include_graph:
            graph_status, graph_links = await self._recall_graph_evidence(
                sdk,
                {offers_id: GROCERY_OFFERS_DATASET, rules_id: GROCERY_RULES_DATASET},
                require_each=require_graph,
                query=GROCERY_GRAPH_QUERY,
            )
        return {
            "status": decision["status"],
            "run": self.paths.run,
            "pid": os.getpid(),
            "decision": decision,
            "evidence": {
                "sources": [
                    {"dataset_name": GROCERY_OFFERS_DATASET, "dataset_id": offers_id, "label": "Grocery store bulletin"},
                    {"dataset_name": GROCERY_RULES_DATASET, "dataset_id": rules_id, "label": "Grocery brief & corrections"},
                ],
                "excerpts": excerpts,
                "graph_status": graph_status,
                "graph_links": graph_links,
            },
            "readiness": {
                "offers_dataset_id": offers_id,
                "rules_dataset_id": rules_id,
                "expected_rule_count": expected,
                "grocery_expected_rule_count": expected,
                "build_loaded": bool(ready.get("build_dataset_id")),
            },
            "timing_ms": {
                "recall_ms": recall_ms,
                "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            },
        }

    async def recall_grocery_evidence(self, *, include_graph: bool = True) -> dict[str, Any]:
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = self._grocery_ready(self.read_readiness())
            recalled = await self._recall_grocery_unlocked(ready, include_graph=include_graph)
            await self._attach_reasons(recalled)
            self._require_connected()
            return recalled

    async def record_grocery_feedback(
        self, mode: str, cap: int, *, taught: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """Store a grocery rule as the next version of F3, as captions do with F1."""
        return await self._record_correction(
            mode,
            cap,
            recall=self._recall_grocery_unlocked,
            ready_for=self._grocery_ready,
            count_key="grocery_expected_rule_count",
            dataset_key="grocery_rules_dataset_id",
            dataset_name=GROCERY_RULES_DATASET,
            sentence=format_grocery_feedback_sentence,
            rule_id="F3",
            taught=taught,
        )

    async def load_build_decision(self) -> dict[str, Any]:
        """Remember the reviewed excerpt from the adapter's fixed path, once per run."""
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = self.read_readiness()
            if ready.get("build_dataset_id"):
                raise MemoryError(
                    "already_loaded",
                    f"Run '{self.paths.run}' already has a reviewed build decision. "
                    "Choose a fresh run name to reload.",
                )
            excerpt_path = self._build_excerpt_path
            if not excerpt_path.is_file():
                raise MemoryError(
                    "missing_build_excerpt",
                    "Reviewed build excerpt file was not found.",
                )
            try:
                raw_excerpt = excerpt_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise MemoryError(
                    "invalid_build_excerpt",
                    "Reviewed build excerpt could not be read as UTF-8 text.",
                ) from exc
            checkpoint_id, normalized = parse_build_excerpt(raw_excerpt)
            sdk = self._get_sdk()
            t0 = time.perf_counter()
            build_uuid = await self._remember_one(
                sdk,
                normalized,
                dataset_name=BUILD_DATASET,
            )
            if str(build_uuid) in set(_dataset_ids(ready)):
                raise MemoryError(
                    "dataset_isolation_error",
                    "Build dataset UUID collided with a marketplace dataset UUID.",
                )

            # Verify readback from build dataset only.
            entries = await self._recall_chunks_with_retry(
                sdk, BUILD_QUESTION, [build_uuid], top_k=4
            )
            if not entries:
                raise MemoryError(
                    "build_memory_unavailable",
                    "Build decision readback returned no chunks.",
                )
            matched = any(checkpoint_id in str(_attr_or_key(e, "text") or "") for e in entries)
            if not matched:
                raise MemoryError(
                    "build_memory_unavailable",
                    "Build decision readback did not return the verified checkpoint ID.",
                )

            updated_ready = dict(ready)
            updated_ready["build_dataset_id"] = str(build_uuid)
            updated_ready["build_checkpoint_id"] = checkpoint_id
            _atomic_write_json(self.paths.ready_file, updated_ready)
            return {
                "status": "loaded",
                "dataset_name": BUILD_DATASET,
                "build_dataset_id": str(build_uuid),
                "offers_dataset_id": str(ready["offers_dataset_id"]),
                "rules_dataset_id": str(ready["rules_dataset_id"]),
                "checkpoint_id": checkpoint_id,
                "timing_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

    async def ask_build_decision(self) -> dict[str, Any]:
        self._require_connected()
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another memory operation is already in progress.")
        async with self._lock:
            ready = self.read_readiness()
            build_id = ready.get("build_dataset_id")
            expected_cid = ready.get("build_checkpoint_id")
            if not build_id or not expected_cid:
                raise MemoryError(
                    "build_memory_unavailable",
                    "No reviewed build decision is loaded for this run.",
                )
            try:
                build_uuid = UUID(str(build_id))
            except ValueError as exc:
                raise MemoryError("invalid_readiness", "Invalid build dataset UUID.") from exc

            sdk = self._get_sdk()
            t0 = time.perf_counter()
            entries = await self._recall_chunks_with_retry(
                sdk, BUILD_QUESTION, [build_uuid], top_k=4
            )
            recall_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            excerpts: list[dict[str, Any]] = []
            matched_text: str | None = None
            for entry in entries:
                source = _attr_or_key(entry, "source")
                ds_id = str(_attr_or_key(entry, "dataset_id") or "")
                text = str(_attr_or_key(entry, "text") or "").strip()
                if source != "graph" or ds_id != str(build_uuid) or not text:
                    raise MemoryError(
                        "unexpected_dataset",
                        "Build recall returned an unexpected entry.",
                    )
                if expected_cid in text and matched_text is None:
                    matched_text = " ".join(text.split())
                metadata = _attr_or_key(entry, "metadata") or {}
                excerpts.append(
                    {
                        "dataset_name": BUILD_DATASET,
                        "dataset_id": str(build_uuid),
                        "source_label": "From our build checkpoint",
                        "text": " ".join(text.split()),
                        "data_id": _sanitize_label(metadata.get("data_id")) or None,
                        "chunk_id": _sanitize_label(metadata.get("chunk_id")) or None,
                    }
                )
            if not matched_text:
                raise MemoryError(
                    "build_memory_unavailable",
                    "Recalled build memory did not contain the expected checkpoint ID.",
                )

            graph_status, graph_links = await self._recall_graph_evidence(
                sdk, {str(build_uuid): BUILD_DATASET}
            )
            return {
                "status": "ok",
                "run": self.paths.run,
                "pid": os.getpid(),
                "question": BUILD_QUESTION,
                "checkpoint_id": str(expected_cid),
                "answer": matched_text,
                "dataset_name": BUILD_DATASET,
                "dataset_id": str(build_uuid),
                "excerpts": excerpts,
                "graph_status": graph_status,
                "graph_links": graph_links,
                "timing_ms": recall_ms,
            }
