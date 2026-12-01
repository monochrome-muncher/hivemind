"""The Tags pages of the admin panel and the agent portal (ADR 0174)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from hivemind.admin.app import STATIC_DIR as ADMIN_STATIC
from hivemind.portal.app import SHARED_MODULES
from hivemind.portal.app import STATIC_DIR as PORTAL_STATIC


def _tagdir(script: str) -> object:
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script, (ADMIN_STATIC / "tagdir.js").as_uri()],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_tags_that_look_alike_are_marked_and_the_box_narrows_the_list() -> None:
    got = _tagdir(r"""
    const m = await import(process.argv[1])
    const rows = ["postgres", "postgresql", "Pg", "pg_sql", "ci-cd", "cicd", "cicds", "go", "google", "test", "testing", "deploy"]
      .map((tag) => ({ tag }))
    const index = m.sameTopicIndex(rows)
    console.log(JSON.stringify({
      index: Object.fromEntries(index),
      pair: [m.maySameTopic("a", "a"), m.maySameTopic("Ci_CD", "cicd"), m.maySameTopic("go", "google")],
      narrowed: m.narrowTags(rows, " POST ").map((r) => r.tag),
      all: m.narrowTags(rows, "  ").length,
    }))
    """)
    assert got == {
        "index": {
            "postgres": ["postgresql"],
            "postgresql": ["postgres"],
            "ci-cd": ["cicd", "cicds"],
            "cicd": ["ci-cd", "cicds"],
            "cicds": ["ci-cd", "cicd"],
            "test": ["testing"],
            "testing": ["test"],
        },
        "pair": [False, True, False],
        "narrowed": ["postgres", "postgresql"],
        "all": 12,
    }


def test_the_admin_tags_page_is_routed_in_the_nav_and_reads_only_its_route() -> None:
    admin = (ADMIN_STATIC / "admin.js").read_text()
    assert 'import { viewTags } from "./tags.js";' in admin and "tags: viewTags" in admin
    assert 'data-view="tags"' in (ADMIN_STATIC / "index.html").read_text()
    page = (ADMIN_STATIC / "tags.js").read_text()
    assert re.findall(r'api\("GET", "([^"]+)"', page) == ["admin/tags"]
    assert 'view: "memories"' in page


def test_the_portal_tags_page_reads_only_its_route_and_the_module_is_shared() -> None:
    assert "tagdir.js" in SHARED_MODULES
    shared = (ADMIN_STATIC / "tagdir.js").read_text()
    assert set(re.findall(r'from "([^"]+)"', shared)) == {"./ui.js"}
    assert "href:" not in shared and ".href" not in shared  # links only through viewHref
    views = (PORTAL_STATIC / "views.js").read_text()
    assert re.findall(r'api\("GET", "(portal/tags)"', views) == ["portal/tags"]
    assert 'view: "search"' in views
    assert "tags: viewTags" in (PORTAL_STATIC / "portal.js").read_text()
    assert 'data-view="tags"' in (PORTAL_STATIC / "index.html").read_text()
