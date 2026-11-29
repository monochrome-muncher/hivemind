"""The toolchain versions pinned in CI, the image and the cloud session hook agree.

A version bump touches every copy; this fails on the one that was missed.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
PUBLISH_CLIENTS_WORKFLOW = ROOT / ".github" / "workflows" / "publish-clients.yml"
DOCKERFILE = ROOT / "Dockerfile"
SESSION_HOOK = ROOT / ".claude" / "hooks" / "session-start.sh"


def _workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def _shell_variable(path: Path, name: str) -> str:
    match = re.search(rf'^{name}="([^"]+)"$', path.read_text(), re.MULTILINE)
    assert match, f"{path.name} no longer sets {name}"
    return match.group(1)


def _service_images(workflow: dict) -> list[str]:
    return [
        job["services"]["postgres"]["image"]
        for job in workflow["jobs"].values()
        if "postgres" in job.get("services", {})
    ]


def test_uv_is_pinned_to_one_version() -> None:
    uv = _workflow(TESTS_WORKFLOW)["env"]["UV_VERSION"]
    assert _workflow(PUBLISH_CLIENTS_WORKFLOW)["env"]["UV_VERSION"] == uv
    assert f"uv=={uv}" in DOCKERFILE.read_text()
    assert _shell_variable(SESSION_HOOK, "UV_VERSION") == uv


def test_python_is_pinned_to_one_version() -> None:
    env = _workflow(TESTS_WORKFLOW)["env"]
    assert env["UV_PYTHON"] == env["PYTHON_VERSION"]
    assert _shell_variable(SESSION_HOOK, "PYTHON_VERSION") == env["PYTHON_VERSION"]


def test_pgvector_is_pinned_to_one_version() -> None:
    images = _service_images(_workflow(TESTS_WORKFLOW))
    assert len(images) == 2 and len(set(images)) == 1, images
    pgvector = _shell_variable(SESSION_HOOK, "PGVECTOR_VERSION")
    pg_major = _shell_variable(SESSION_HOOK, "PG_MAJOR")
    assert images[0].startswith(f"pgvector/pgvector:{pgvector}-pg{pg_major}@sha256:")
