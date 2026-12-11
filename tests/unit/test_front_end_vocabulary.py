"""The admin panel's and the portal's JavaScript keep their own copies of the domain
vocabularies. Each module is imported under Node, as it ships, and its list is held
against the Python enum it mirrors, so a new value cannot be forgotten on the UI side."""

from __future__ import annotations

import json
import shutil
import subprocess
from enum import Enum
from pathlib import Path

import pytest

from hivemind.admin.app import STATIC_DIR as ADMIN_STATIC
from hivemind.domain.access import SCOPE_FLEET, SCOPE_ORG, SCOPE_SELF, AgentStatus, TrustLevel
from hivemind.domain.audit import ActorKind, AuditAction
from hivemind.domain.entry import EntryState, Kind
from hivemind.domain.feedback import Verdict
from hivemind.domain.fleet_phase import PhaseName
from hivemind.domain.offboarding import OffboardAction
from tests.node import run_module_json

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# An array prints as it is; an object prints as its keys (the values may be functions).
_PRINT_EXPORT = """
const value = (await import(process.argv[1]))[process.argv[2]]
console.log(JSON.stringify(Array.isArray(value) ? value : Object.keys(value)))
"""


def _export(module: Path, name: str) -> object:
    out = subprocess.run(
        ["node", "--input-type=module", "-e", _PRINT_EXPORT, module.as_uri(), name],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return json.loads(out.stdout)


def _admin(module: str, name: str) -> object:
    return _export(ADMIN_STATIC / module, name)


def _values(enum: type[Enum]) -> list[object]:
    return [member.value for member in enum]


def test_the_audit_actions_are_the_audit_action_enum() -> None:
    audit_actions = _admin("audit.js", "AUDIT_ACTIONS")
    assert isinstance(audit_actions, list)
    assert len(audit_actions) == len(set(audit_actions))
    assert set(audit_actions) == set(_values(AuditAction))


def test_every_actor_kind_has_a_badge() -> None:
    assert set(_admin("audit.js", "ACTOR_BADGES")) == set(_values(ActorKind))


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("audit.js", "ENTRY_ROW_ACTIONS"),
        ("audit.js", "FLEET_PHASE_ACTIONS"),
        ("audit.js", "FLEET_ROW_ACTIONS"),
        ("since.js", "COUNTED_ELSEWHERE"),
    ],
)
def test_the_audit_action_groups_name_real_actions(module: str, name: str) -> None:
    group = _admin(module, name)
    assert isinstance(group, list)
    assert set(group) <= set(_values(AuditAction))


def test_the_trust_levels_are_the_trust_level_enum() -> None:
    expected = [{"value": level.value, "name": level.label} for level in TrustLevel]
    levels = _admin("ui.js", "LEVELS")
    assert isinstance(levels, list)
    assert [{"value": x["value"], "name": x["name"]} for x in levels] == expected


def test_the_kinds_are_the_kind_enum() -> None:
    assert _admin("ui.js", "KINDS") == _values(Kind)


def test_the_scopes_are_the_scope_constants() -> None:
    assert _admin("ui.js", "SCOPES") == [SCOPE_SELF, SCOPE_FLEET, SCOPE_ORG]


def test_the_verdicts_are_the_verdict_enum() -> None:
    overview = _admin("overview.js", "VERDICTS")
    assert isinstance(overview, list)
    assert _admin("ui.js", "VERDICTS") == _values(Verdict)
    assert [row["key"] for row in overview] == _values(Verdict)


def test_the_fleet_chart_verdicts_are_the_verdict_enum() -> None:
    verdicts = _admin("fleetchart.js", "VERDICTS")
    assert isinstance(verdicts, list)
    assert [key for key, _label in verdicts] == _values(Verdict)


def test_the_merge_page_lists_the_entry_states() -> None:
    assert _admin("merge.js", "ENTRY_STATES") == _values(EntryState)


def test_the_memory_filter_lists_the_entry_states_then_all() -> None:
    states = [value for value, _label in _admin("memfilters.js", "STATES")]  # type: ignore[attr-defined]
    assert set(states) == {*_values(EntryState), "all"}
    assert len(states) == len(set(states))


def test_the_fleet_page_lists_the_phases() -> None:
    phases = [phase["value"] for phase in _admin("fleets.js", "PHASES")]  # type: ignore[attr-defined]
    assert phases == _values(PhaseName)


def test_the_offboard_dialog_words_every_plan_action() -> None:
    actions = _admin("offboard.js", "ACTION_TEXT")
    assert isinstance(actions, list)
    assert set(actions) == set(_values(OffboardAction))


def test_the_status_badges_are_styled_for_every_agent_status_and_entry_state() -> None:
    css = (ADMIN_STATIC / "admin.css").read_text()
    for value in (*_values(AgentStatus), *_values(EntryState)):
        assert f".badge-{value}" in css, value


def test_every_fleet_chart_series_is_styled_in_the_shared_stylesheet() -> None:
    """Both the portal and the admin panel draw fleetchart.js, so its colours live in admin.css."""
    css = (ADMIN_STATIC / "admin.css").read_text()
    script = """
    const { MAX_SERIES } = await import(process.argv[1])
    console.log(JSON.stringify(MAX_SERIES))
    """
    max_series = run_module_json(script, (ADMIN_STATIC / "fleetchart.js").as_uri())
    assert isinstance(max_series, int)
    for slot in (*map(str, range(1, max_series + 1)), "other"):
        assert f".bar-seg.series-{slot} " in css, slot
        assert f".bar-fill.series-fill-{slot} " in css, slot
