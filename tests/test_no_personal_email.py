"""Tracked files must not carry personal email addresses (owner decision, 2026-12-15).

History is left unchanged; the current tree is scrubbed and redacted values read
<redacted>. Only noreply addresses and reserved placeholder domains are allowed.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
EMAIL_RE = re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ALLOWED_DOMAIN_RE = re.compile(
    rb"@(?:[A-Za-z0-9-]+\.)*(?:example\.(?:com|org|net)|[A-Za-z0-9-]+\.(?:invalid|test|example|localhost))$"
)


def _tracked_files() -> list[Path]:
    try:
        proc = subprocess.run(  # nosec B603 B607
            ["git", "ls-files", "-z"],
            cwd=REPO_ROOT,
            capture_output=True,
            check=True,
            timeout=30,
        )
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [REPO_ROOT / name.decode() for name in proc.stdout.split(b"\0") if name]


def _is_allowed(address: bytes) -> bool:
    return b"noreply" in address.lower() or bool(ALLOWED_DOMAIN_RE.search(address))


def test_tracked_files_contain_no_personal_email() -> None:
    offenders = []
    for path in _tracked_files():
        if not path.is_file():
            continue
        for match in EMAIL_RE.finditer(path.read_bytes()):
            if not _is_allowed(match.group(0)):
                # Report the location only, never the address itself.
                offenders.append(f"{path.relative_to(REPO_ROOT)}@{match.start()}")
    assert offenders == []


@pytest.mark.parametrize(
    "address",
    [b"noreply@anthropic.com", b"buyer@example.com", b"x@remote.example.invalid", b"a@b.test"],
)
def test_allowlist_accepts_noreply_and_placeholders(address: bytes) -> None:
    assert _is_allowed(address)


# Built by concatenation so this file does not trip its own tree scan.
@pytest.mark.parametrize("address", [b"someone@" + b"gmail.com", b"admin@" + b"company.com"])
def test_allowlist_rejects_personal_addresses(address: bytes) -> None:
    assert not _is_allowed(address)
