"""Run an ES module snippet under Node, for the tests of the static front-end modules."""

from __future__ import annotations

import json
import subprocess
from typing import Any


def run_module_json(script: str, *argv: str) -> Any:
    """Run ``script`` as an ES module (``argv`` from ``process.argv[1]``) and parse its stdout as JSON."""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script, *argv],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)
