"""Runs the Talk to 💡House turn-taking tests (tests/js/voice_loop.test.mjs) under Node.

They load market/static/voice.js unchanged, with mocked SpeechRecognition, speechSynthesis and
timers. Offline; skipped only when Node.js is not installed.
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404: runs the local node binary on a test file in this repo
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SUITE = ROOT / "tests" / "js" / "voice_loop.test.mjs"


def test_voice_turn_taking_state_machine_under_node() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    result = subprocess.run(  # nosec B603: fixed argv, no shell
        [node, "--test", "--test-reporter=tap", str(SUITE)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    assert "# fail 0" in result.stdout and "# pass 16" in result.stdout
