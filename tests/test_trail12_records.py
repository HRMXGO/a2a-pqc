"""Trail #12 review fixes: the orjson SCA exception and the build state must be on record.

I1: the plan's SCA gate fails on unresolved vulnerabilities and forbids *silent*
suppression, so the four orjson advisories must be an explicit, dated, documented
exception, and the documented scan must name exactly those IDs (any other finding
still fails the scan).
I2: the build state must record Trails #8-#12 and must not present ef9b6f4 (before
the dlt simplejson switch) as the last green application SHA.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"
BUILD_STATE = REPO_ROOT / "plans" / "codex" / "a2a_market_build_state_20261215_121457.md"
ADVISORY_IDS = ("PYSEC-2026-4403", "PYSEC-2026-4404", "PYSEC-2026-4405", "PYSEC-2026-4406")
TRAIL_URL = "https://entire.com/et/a2a-pqc/-/trails/{n}"


def _section(text: str, heading: str) -> str:
    assert heading in text, heading
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def _pip_audit_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if re.match(r"\s*python -m pip_audit\b", line)]


def test_documented_pip_audit_names_exactly_the_accepted_advisories() -> None:
    readme = README.read_text(encoding="utf-8")
    lines = _pip_audit_lines(readme)
    assert lines, "README must document the pip-audit command"
    for line in lines:
        ignored = re.findall(r"--ignore-vuln (\S+)", line)
        assert sorted(ignored) == sorted(ADVISORY_IDS), line


def test_readme_records_the_sca_exception() -> None:
    section = _section(README.read_text(encoding="utf-8"), "## Dependency advisories")
    assert "SCA exception" in section
    assert "2026-12-15" in section
    assert "Fix all 14 now (Recommended)" in section
    assert "no upstream fix" in section.lower()
    assert "DLT_USE_JSON=simplejson" in section
    assert "not exposed" in section
    for advisory in ADVISORY_IDS:
        assert f"--ignore-vuln {advisory}" in section


def test_readme_verify_snippet_asserts_the_positive_backend() -> None:
    # M1: "expect 0" alone also prints 0 when the probe crashes before import cognee.
    section = _section(README.read_text(encoding="utf-8"), "## Dependency advisories")
    assert "grep -c 'dlt.common.json._simplejson'" in section


def test_readme_does_not_claim_cognee_requires_exact_dlt() -> None:
    # M4: cognee 1.6.13 allows dlt>=1.9.0,<1.31; 1.30.0 is only what the resolver picked.
    readme = README.read_text(encoding="utf-8")
    assert "requires `dlt==1.30.0`" not in readme
    section = _section(readme, "## Dependency advisories")
    rescan = section.split("**Rescan trigger:**", 1)[1]
    assert "dlt" in rescan


def test_build_state_records_trails_8_to_12() -> None:
    state = BUILD_STATE.read_text(encoding="utf-8")
    for n in range(8, 13):
        assert TRAIL_URL.format(n=n) in state, n
    assert "cc12135" in state


def test_build_state_last_green_sha_is_not_the_pre_switch_sha() -> None:
    state = BUILD_STATE.read_text(encoding="utf-8")
    line = next(ln for ln in state.splitlines() if "Last green application SHA" in ln)
    head = line.split("superseded", 1)[0]
    assert "cc12135" in head and "ef9b6f4" not in head, line
    assert "`ef9b6f4`" in line and "superseded" in line


def test_build_state_sca_gate_records_the_accepted_exception() -> None:
    state = BUILD_STATE.read_text(encoding="utf-8")
    row = next(ln for ln in state.splitlines() if ln.startswith("| Security / implementer"))
    assert "SCA exception" in row and "2026-12-15" in row
    assert "DLT_USE_JSON=simplejson" in row
    for advisory in ADVISORY_IDS:
        assert advisory in row
    assert "Coordinator risk acceptance on transitive" not in row
