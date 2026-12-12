"""The admin panel's static ES modules, as they ship (ADR 0029, ADR 0091).

Pins the rules over every module (sibling imports only, no HTML sink,
links only from the in-panel hash helpers) and runs the pure modules
under Node.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from hivemind.admin.app import STATIC_DIR
from tests.node import run_module_json


def _scripts() -> list[Path]:
    scripts = sorted(STATIC_DIR.glob("*.js"))
    assert scripts, "no panel script found"
    return scripts


def test_the_scripts_load_only_sibling_modules() -> None:
    names = {p.name for p in _scripts()}
    for script in _scripts():
        for target in re.findall(r"""from\s+["']([^"']+)["']""", script.read_text()):
            assert target.startswith("./"), (script.name, target)
            assert target[2:] in names, (script.name, target)


def test_the_scripts_never_build_a_link_from_entry_data() -> None:
    """Entry text is data (ADR 0043): a link is an in-panel hash and nothing else."""
    for script in _scripts():
        js = script.read_text()
        if script.name == "csv.js":
            # The one exception: the download link points at a Blob URL the
            # module itself made from the CSV text, never at entry data.
            assert "const url = URL.createObjectURL(new Blob(" in js
            js = js.replace("a.href = url;", "", 1)
        assert ".href =" not in js and 'setAttribute("href"' not in js, script.name
        for href in re.findall(r"\bhref:\s*([^,}]+)", js):
            assert re.search(
                r"\b(?:memories|feedback|agent|owner|fleet|view)Href\(", href
            ) or re.match(r"""\s*(?:["'`]#|href\b|null)""", href), (script.name, href)
    # The href helpers build in-panel hash routes and nothing else.
    ui = (STATIC_DIR / "ui.js").read_text()
    assert "return `#/${view}" in ui
    for helper in ("memoriesHref", "feedbackHref", "agentHref", "ownerHref", "fleetHref"):
        assert re.search(rf"export const {helper} = \([^)]*\) => viewHref\(", ui), helper


def test_the_fleet_page_is_routed_and_reads_only_allowlisted_fleet_routes() -> None:
    admin = (STATIC_DIR / "admin.js").read_text()
    assert 'import { viewFleet } from "./fleet.js";' in admin
    assert "fleet: viewFleet" in admin
    assert 'fleet: "fleets"' in admin  # the Fleets nav item stays lit
    page = (STATIC_DIR / "fleet.js").read_text()
    routes = set(
        re.findall(r'api\("GET", ["`](admin/[a-z-]+(?:/\$\{[^}]+\}/(?:pins|activity))?)', page)
    )
    assert routes == {
        "admin/entries",
        "admin/flagged",
        "admin/audit-log",
        "admin/fleets",
        "admin/fleet-merges",
        "admin/fleets/${encodeURIComponent(id)}/pins",
        "admin/fleets/${encodeURIComponent(id)}/activity",
    }
    for name in ("agent.js", "owner.js", "agents.js", "stats.js"):
        assert "fleetHref(" in (STATIC_DIR / name).read_text(), name


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_fleet_page_picks_its_members_and_merges() -> None:
    script = r"""
    const { recordsForFleet, membersOf } = await import(process.argv[1])
    const merges = [
      { id: "1", source_fleet_id: "a", target_fleet_id: "b" },
      { id: "2", source_fleet_id: "c", target_fleet_id: "a" },
      { id: "3", source_fleet_id: "c", target_fleet_id: "b" },
    ]
    const agents = [{ name: "zed", home_fleet_id: "a" }, { name: "amy", home_fleet_id: "a" }, { name: "bob", home_fleet_id: "b" }]
    console.log(JSON.stringify({
      merges: recordsForFleet(merges, "a").map((m) => m.id), members: membersOf(agents, "a").map((a) => a.name),
    }))
    """
    got = run_module_json(script, (STATIC_DIR / "fleetdata.js").as_uri())
    assert got["merges"] == ["1", "2"]
    assert got["members"] == ["amy", "zed"]


def _since(script: str) -> object:
    return run_module_json(script, (STATIC_DIR / "since.js").as_uri())


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_since_keeps_the_visit_and_falls_back_when_storage_is_blocked() -> None:
    """since.js run as it ships: the last visit is read once, a refresh keeps it, a blocked store falls back."""
    got = _since(r"""
    const m = await import(process.argv[1])
    const store = () => { const d = {}; return { getItem: (k) => (k in d ? d[k] : null), setItem: (k, v) => { d[k] = String(v) } } }
    const blocked = { getItem() { throw new Error("no") }, setItem() { throw new Error("no") } }
    const t1 = new Date("2026-11-10T10:00:00Z"), t2 = new Date("2026-11-11T12:00:00Z"), t3 = new Date("2026-11-12T09:00:00Z")
    const local = store(), session = store()
    const first = m.beginVisit("k", { now: t1, local, session })
    const unloaded = m.beginVisit("k", { now: t1, local, session }) // nothing stored until commit
    first.commit()
    const refresh = m.beginVisit("k", { now: t2, local, session }) // same tab: keeps the first visit's since
    m.resetVisits()
    const newTab = m.beginVisit("k", { now: t3, local, session: store() }) // new tab: the stored last visit
    m.resetVisits()
    const noStore = m.beginVisit("k", { now: t2, local: blocked, session: blocked })
    noStore.commit()
    const again = m.beginVisit("k", { now: t3, local: blocked, session: blocked })
    console.log(JSON.stringify({
      first: [first.since, first.fallback], unloaded: unloaded.fallback, refresh: [refresh.since, refresh.fallback],
      newTab: [newTab.since, newTab.fallback], noStore: noStore.fallback, again: again.since,
      junk: m.resolveSince("nonsense", t1), future: m.resolveSince("2030-01-01T00:00:00Z", t1).fallback,
    }))
    """)
    assert isinstance(got, dict)
    assert got["first"] == ["2026-11-03T10:00:00.000Z", True]
    assert got["unloaded"] is True
    assert got["refresh"] == ["2026-11-03T10:00:00.000Z", True]
    assert got["newTab"] == ["2026-11-10T10:00:00.000Z", False]
    assert got["noStore"] is True
    assert got["again"] == "2026-11-04T12:00:00.000Z"  # in-memory visit, seven days before t2
    assert got["junk"] == {"since": "2026-11-03T10:00:00.000Z", "fallback": True}
    assert got["future"] is True


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_since_counts_and_words_the_line() -> None:
    got = _since(r"""
    const m = await import(process.argv[1])
    const since = "2026-11-11T14:02:00.000Z"
    const agents = [
      { name: "a", created_at: "2026-11-11T15:00:00Z", key_locked_at: null },
      { name: "b", created_at: "2026-11-01T15:00:00Z", key_locked_at: "2026-11-12T00:00:00Z" },
      { name: "c", created_at: "2026-11-12T15:00:00Z", key_locked_at: null },
    ]
    const entries = Array.from({ length: 100 }, (_, i) => ({ id: String(i) }))
    const flagged = [{ first_flag_at: "2026-11-01T00:00:00Z" }, { first_flag_at: "2026-11-12T00:00:00Z" }]
    const audit = [
      ...Array.from({ length: 4 }, () => ({ action: "entry.withdraw" })),
      { action: "agent.activate" }, { action: "agent.register" }, { action: "agent_key.lock" },
      ...Array.from({ length: 9 }, () => ({ action: "fleet.rename" })),
      // An agent's own pin or cleanup is not an admin action.
      { action: "entry.pin", actor_kind: "agent_key" }, { action: "agent.cleanup", actor_kind: "agent_key" },
    ]
    const parts = m.adminParts({ since, agents, entries, flagged, audit })
    const failed = m.adminParts({ since, agents, entries: null, flagged: undefined, audit: null })
    const none = m.adminParts({ since, agents: [], entries: [], flagged: [], audit: [] })
    const visit = { since, fallback: false }
    console.log(JSON.stringify({
      parts: parts.map((p) => p.text), failed: failed.map((p) => p.text), none,
      head: m.sinceHead(visit, parts, "UTC"), nothing: m.sinceHead(visit, none, "UTC"),
      fallback: m.sinceHead({ since, fallback: true }, parts), label: m.sinceLabel(since, "UTC"),
      one: m.adminParts({ since, entries: [{}] }).map((p) => p.text),
      pins: m.portalParts({ since, memories: 3, pins: [{ pinned_at: "2026-11-12T00:00:00Z" }, { pinned_at: "2026-01-01T00:00:00Z" }] }).map((p) => p.text),
      full: m.portalParts({ since, memories: 100, memoriesFull: true }).map((p) => p.text),
    }))
    """)
    assert isinstance(got, dict)
    assert got["parts"] == [
        "100+ new memories", "2 new agents", "1 key locked", "1 new flag", "4 withdrawals", "9 other admin actions",
    ]  # fmt: skip
    assert got["failed"] == ["2 new agents", "1 key locked"]
    assert got["none"] == []
    assert got["head"] == "Since Wed 11 Nov, 14:02: "
    assert got["nothing"] == "Nothing new since Wed 11 Nov, 14:02."
    assert got["fallback"] == "In the last 7 days: "
    assert got["label"] == "Wed 11 Nov, 14:02"
    assert got["one"] == ["1 new memory"]
    assert got["pins"] == ["3 new memories", "1 new pin"]
    assert got["full"] == ["100+ new memories"]


def test_the_overview_reads_each_part_on_its_own_and_stores_the_visit_once_loaded() -> None:
    js = (STATIC_DIR / "overview.js").read_text()
    assert "hivemind.admin.lastSeen" in js
    assert js.count("visit.commit()") == 1 and js.index("visit.commit()") > js.index("fill(root")
    assert js.count("optional(") >= 4  # entries, flagged and audit reads each optional


def test_the_shared_modules_import_nothing_admin_specific() -> None:
    """ADR 0091: these can be served to another front end as they are."""
    shared = {
        "ui.js",
        "client.js",
        "lists.js",
        "drawer.js",
        "cleanupblocks.js",
        "charts.js",
        "csv.js",
        "explain.js",
        "memfilters.js",
        "since.js",
        "pager.js",
        "nearcopyrows.js",
    }
    for name in shared:
        js = (STATIC_DIR / name).read_text()
        imports = {t[2:] for t in re.findall(r"""from\s+["']([^"']+)["']""", js)}
        assert imports <= shared, (name, imports - shared)
        assert "admin/" not in js and "hivemind.adminKey" not in js, name


def test_views_fill_their_root_without_printing_null() -> None:
    """``replaceChildren(a, null)`` prints "null"; views use ui.js ``fill``."""
    for script in _scripts():
        assert "root.replaceChildren(" not in script.read_text(), script.name


def test_a_pager_that_may_be_null_goes_through_fill() -> None:
    """``pager`` returns null when the list fits on one page; ``fill`` drops it."""
    for script in _scripts():
        for call in script.read_text().split(".replaceChildren(")[1:]:
            assert "pager(" not in call.split(";\n", 1)[0], script.name


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_csv_export_quotes_cells_defuses_formulas_and_pages_to_the_end() -> None:
    """The CSV module (csv.js) run as it ships: RFC 4180 quoting, no
    spreadsheet formula from agent text, every page fetched up to the cap."""
    script = r"""
    const csv = await import(process.argv[1])
    const columns = [csv.column("summary"), csv.column("tags"), csv.column("n"), csv.column("none")]
    const text = csv.toCsv(columns, [
      { summary: 'say "hi", then\nleave', tags: ["a", "b"], n: -3 },
      { summary: "=HYPERLINK(1)", tags: ["@x"], n: 0 },
      { summary: "+1", tags: [], n: 1.5 },
      { summary: " =1+1", tags: ["\uFF1Dx"], n: true },
    ])
    const pages = (total) => async ({ limit, offset }) =>
      Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, i) => offset + i)
    const exact = await csv.fetchAll(pages(250))
    const capped = await csv.fetchAll(pages(500), { max: 200 })
    const full = await csv.fetchAll(pages(200))
    const stopped = await csv.fetchAll(pages(500), { cancelled: () => true })
    const signedOut = await csv.fetchAll(async () => undefined)
    const exactMax = await csv.fetchAll(pages(200), { max: 200 })
    // A row written mid-export shifts the second page back by one.
    const shifted = async ({ limit, offset }) =>
      offset >= 200 ? [] : Array.from({ length: limit }, (_, i) => offset - (offset ? 1 : 0) + i)
    const deduped = await csv.fetchAll(shifted, { key: (r) => r })
    console.log(JSON.stringify({
      text,
      exact: [exact.rows.length, exact.truncated, exact.rows[249]],
      capped: [capped.rows.length, capped.truncated],
      full: [full.rows.length, full.truncated],
      stopped, signedOut,
      exactMax: [exactMax.rows.length, exactMax.truncated],
      deduped: [deduped.rows.length, new Set(deduped.rows).size],
      name: csv.csvName("agent-a/b c", new Date("2026-10-18T12:00:00Z")),
    }))
    """
    result = run_module_json(script, (STATIC_DIR / "csv.js").as_uri())
    assert result["text"] == (
        "summary,tags,n,none\r\n"
        '"say ""hi"", then\nleave",a; b,-3,\r\n'
        "'=HYPERLINK(1),'@x,0,\r\n"
        "'+1,,1.5,\r\n"
        "' =1+1,'\uff1dx,true,\r\n"
    )
    assert result["exact"] == [250, False, 249]
    assert result["capped"] == [200, True]
    assert result["full"] == [200, False]  # a full last page costs one empty read
    assert result["exactMax"] == [200, False]  # exactly the cap: a probe says nothing is cut
    assert result["deduped"] == [199, 199]
    assert result["stopped"] is None and result["signedOut"] is None
    assert result["name"] == "hivemind-agent-a_b_c-2026-10-18.csv"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_needs_you_row_lists_only_what_is_above_zero_locked_keys_first() -> None:
    """ADR 0121: needs.js run as it ships, on the data the Overview loaded."""
    script = r"""
    const { needsYouItems } = await import(process.argv[1])
    const agent = (o) => ({ status: "active", key_locked: false, idle: false, idle_after_days: 14, ...o })
    const quiet = needsYouItems([agent({}), agent({ status: "revoked", key_locked: true })], { health: { flagged_backlog_14d: 0 } })
    const noMetrics = needsYouItems([], null)
    const busy = needsYouItems([
      agent({ idle: true }), agent({ key_locked: true }), agent({ status: "pending" }), agent({ status: "pending" }),
    ], { health: { flagged_backlog_14d: 3 } })
    console.log(JSON.stringify({ quiet, noMetrics, busy: busy.map((i) => [i.id, i.count, i.href, Boolean(i.urgent), i.hint]) }))
    """
    got = run_module_json(script, (STATIC_DIR / "needs.js").as_uri())
    assert got["quiet"] == [] and got["noMetrics"] == []
    assert got["busy"] == [
        ["locked", 1, "#/agents?activity=locked", True, "A leak was reported"],
        ["pending", 2, "#/agents?status=pending", False, "Waiting for activation"],
        ["idle", 1, "#/agents?activity=idle", False, "No request for 14+ days"],
        ["flags", 3, "#/health?flags=old", False, "Flagged over 14 days ago, still active"],
    ]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_vital_signs_bands_turn_to_watch_at_the_thresholds() -> None:
    """ADR 0142: vitals.js run as it ships, on a calm hive and then on a troubled one."""
    script = r"""
    const { vitalSigns, VITAL_THRESHOLDS } = await import(process.argv[1])
    const day = 86400
    const share = (count, total) => ({ count, total, share: total ? count / total : null })
    const rival = (count, days) => ({ count, median_age_seconds: count ? days * day : null })
    const breathing = (writes, verdicts) => ({ writes, verdicts, supersessions: 0, withdrawals: 0 })
    const calm = () => ({
      entries: { active: 10 },
      health: {
        echo_rate: share(1, 10), topic_dispersion: [{ tag: "db", change: 0.05 }],
        rival_lifetime: { alternative: rival(2, 60), conflict: rival(0), contested: rival(1, 30) },
        grounding_share: share(4, 10), flagged_backlog_14d: 0,
        by_fleet: { b: { active_entries: 3, unverified: 5, breathing_7d: breathing(1, 0) }, a: { active_entries: 0, breathing_7d: breathing(0, 0) } },
      },
    })
    const states = (m) => [m.collapsing, m.scattering, m.breathing].map((b) => b.state)
    const troubled = calm()
    troubled.health.echo_rate = share(3, 10)
    troubled.health.topic_dispersion = [{ tag: "db", change: 0.06 }]
    troubled.health.rival_lifetime = { alternative: rival(1, 61), conflict: rival(1, 31), contested: rival(1, 31) }
    troubled.health.grounding_share = share(3, 10)
    troubled.health.flagged_backlog_14d = 1
    troubled.health.by_fleet.b.breathing_7d = breathing(0, 0)
    const noAlternatives = calm()
    noAlternatives.health.rival_lifetime.alternative = rival(0)
    const emptyPool = calm()
    emptyPool.entries.active = 0
    emptyPool.health.rival_lifetime.alternative = rival(0)
    const unknown = calm()
    unknown.health.echo_rate = share(0, 0)
    unknown.health.grounding_share = share(0, 0)
    const stricter = vitalSigns(calm(), { ...VITAL_THRESHOLDS, echoRate: 0.05 })
    console.log(JSON.stringify({
      calm: states(vitalSigns(calm())),
      troubled: states(vitalSigns(troubled)),
      troubledSignals: [vitalSigns(troubled).collapsing, vitalSigns(troubled).scattering].map((b) => b.signals.map((s) => s.state)),
      noAlternatives: vitalSigns(noAlternatives).collapsing.signals[2].state,
      emptyPool: vitalSigns(emptyPool).collapsing.signals[2].state,
      unknown: [vitalSigns(unknown).collapsing.signals[0], vitalSigns(unknown).collapsing.signals[3]],
      stricter: stricter.collapsing.signals[0].state,
      fleets: vitalSigns(calm()).breathing.fleets.map((f) => [f.name, f.state, f.unverified]),
    }))
    """
    got = run_module_json(script, (STATIC_DIR / "vitals.js").as_uri())
    # Exactly at a threshold is still steady; the quiet fleet is the one with entries and no breath.
    assert got["calm"] == ["Steady", "Steady", "Steady"]
    assert got["troubled"] == ["Watch", "Watch", "Watch"]
    assert got["troubledSignals"] == [["Watch"] * 2 + ["Steady"] + ["Watch"], ["Watch"] * 4]
    assert got["noAlternatives"] == "Watch" and got["emptyPool"] == "Steady"
    assert [s["value"] for s in got["unknown"]] == ["\u2014", "\u2014"]
    assert [s["state"] for s in got["unknown"]] == ["Steady", "Steady"]
    assert got["stricter"] == "Watch"
    # The unverified count is shown, never a reason to Watch.
    assert got["fleets"] == [["a", "Steady", 0], ["b", "Steady", 5]]


def test_the_health_page_shows_the_vital_signs_above_the_fleet_health_card() -> None:
    health = (STATIC_DIR / "health.js").read_text()
    assert health.index("vitalSignsCard(metrics)") < health.index("healthCard(metrics.health)")


def test_the_echo_rate_row_links_to_the_near_copy_list_on_the_health_page() -> None:
    health = (STATIC_DIR / "health.js").read_text()
    assert "echo_rate" in health and 'viewHref("health", { near: 1 })' in health
    assert "...nearCopies.els" in health
    near = (STATIC_DIR / "nearcopies.js").read_text()
    assert "nearCopyTable(" in near
    assert re.findall(r'api\("([A-Z]+)", "(admin/[a-z-]+)"', near) == [("GET", "admin/near-copies")]
    assert "openEntry(id" in near  # both memories open in the drawer; withdrawing stays there


def test_the_health_lists_keep_each_others_hash_filters() -> None:
    health = (STATIC_DIR / "health.js").read_text()
    assert (
        health.count("setHashParams(") == 3
    )  # the helper, the flagged list and the near-copy list
    assert 'viewHref("health", { flags: applied.flags' not in health


def test_the_agents_page_and_health_page_read_the_filters_the_needs_row_links_to() -> None:
    agents = (STATIC_DIR / "agents.js").read_text()
    assert 'params.get("status")' in agents and 'params.get("activity")' in agents
    health = (STATIC_DIR / "health.js").read_text()
    # The tile counts what the Health row counts, and its link is that row's filter.
    assert "flagged_backlog_14d" in health and "older_than_days: 14" in health
    assert "flagged_backlog_14d" in (STATIC_DIR / "needs.js").read_text()
    assert "needsYou(state.agents, metrics)" in (STATIC_DIR / "overview.js").read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_memory_id_in_the_search_box_reads_that_memory() -> None:
    """ui.js run as it ships: only a whole memory id (any case, spaces
    around it) counts as an id, and a 404 from the read is no rows, never
    an error, so a missing id and an unreadable one look the same."""
    script = r"""
    const ui = await import(process.argv[1])
    const id = "3f2b9c1e-8a4d-4e6f-9b0a-1c2d3e4f5a6b"
    const ids = [id, ` ${id.toUpperCase()} `, id.slice(0, 8), `${id} kaniko`, "kaniko", "", null]
      .map((t) => ui.entryIdIn(t))
    const notFound = Object.assign(new Error("unknown entry"), { status: 404 })
    const boom = Object.assign(new Error("down"), { status: 503 })
    const found = await ui.entryById(async () => ({ id }))
    const missing = await ui.entryById(async () => { throw notFound })
    const signedOut = await ui.entryById(async () => undefined)
    let other = null
    try { await ui.entryById(async () => { throw boom }) } catch (err) { other = err.status }
    console.log(JSON.stringify({ ids, found, missing, signedOut: signedOut === undefined, other }))
    """
    got = run_module_json(script, (STATIC_DIR / "ui.js").as_uri())
    entry_id = "3f2b9c1e-8a4d-4e6f-9b0a-1c2d3e4f5a6b"
    assert got["ids"] == [entry_id, entry_id, None, None, None, None, None]
    assert got["found"] == [{"id": entry_id}]
    assert got["missing"] == []
    assert got["signedOut"] is True
    assert got["other"] == 503


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_shared_text_and_confirm_helpers_behave_as_the_dialogs_expect() -> None:
    """ui.js run as it ships: the plural with its thousands separators, the datetime-local
    value, and the typed confirmation that trims what was typed and throws the dialog's text."""
    script = r"""
    globalThis.Node = class { setAttribute() {} append() {} }
    globalThis.document = { createElement: () => new Node() }
    const ui = await import(process.argv[1])
    const confirm = ui.typedConfirm({ id: "x", expected: "bob" })
    const attempt = (typed, c = confirm) => {
      c.input.value = typed
      try { c.check(); return "ok" } catch (err) { return err.message }
    }
    const spaced = ui.typedConfirm({ id: "y", expected: " bob ", message: "Say it." })
    console.log(JSON.stringify({
      plurals: [ui.plural(1, "memory", "memories"), ui.plural(2, "pin"), ui.plural(1234, "agent")],
      local: ui.localInputValue(new Date(2026, 0, 5, 7, 3)),
      typed: [attempt("bob"), attempt("  bob "), attempt("rob")],
      spaced: [attempt("bob", spaced), attempt("rob", spaced)],
    }))
    """
    got = run_module_json(script, (STATIC_DIR / "ui.js").as_uri())
    assert got["plurals"] == ["1 memory", "2 pins", f"{1234:,} agents"]
    assert got["local"] == "2026-01-05T07:03"
    assert got["typed"] == ["ok", "ok", "Type \u201cbob\u201d to confirm."]
    assert got["spaced"] == ["ok", "Say it."]


def test_the_memory_browser_reads_an_id_through_the_admin_entry_read() -> None:
    """An id in the search box goes to ``GET admin/entries/{id}``, the
    drawer's own read, not to the search."""
    script = (STATIC_DIR / "memories.js").read_text()
    assert "entryIdIn(f.q)" in script
    assert 'api("GET", `admin/entries/${encodeURIComponent(id)}`)' in script


def test_the_drawer_offers_keep_it_only_when_the_app_passes_dismiss_flags() -> None:
    """The admin panel hands the drawer ``dismissFlags`` (the shared drawer shows the button only
    for an active memory with stale or wrong verdicts and only with that callback, ADR 0193)."""
    drawer = (STATIC_DIR / "drawer.js").read_text()
    assert 'e.state === "active" && fb.stale + fb.wrong > 0 && config.dismissFlags' in drawer
    assert "Keep this memory and dismiss its flags?" in drawer
    admin = (STATIC_DIR / "admin.js").read_text()
    assert 'api("POST", `admin/entries/${encodeURIComponent(id)}/dismiss-flags`' in admin


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_search_as_an_agent_says_why_each_hidden_memory_is_hidden() -> None:
    """ADR 0136: asagent.js run as it ships: the banner, the reason for each
    kind of hidden hit, and only the admin's hits the agent did not get."""
    script = r"""
    const { asAgentBanner, hiddenReason, hiddenFrom, ownedAuthors } = await import(process.argv[1])
    const fleets = { f1: "blue", f2: "red" }
    const name = (id) => fleets[id]
    const amy = { name: "amy", trust_level: 2, home_fleet_id: "f1" }
    const hit = (o) => ({ id: "e", author: "bob", scope: "fleet", fleet_id: "f1", state: "active", ...o })
    const reasons = [
      hit({ scope: "self" }),
      hit({ scope: "fleet", fleet_id: "f2" }),
      hit({ scope: "fleet", fleet_id: "f2", author: "amy" }),
      hit({ state: "withdrawn" }),
      hit({}),
    ].map((h) => hiddenReason(amy, h, { fleetName: name }))
    const privileged = hiddenReason({ ...amy, trust_level: 3 }, hit({ fleet_id: "f2" }), { fleetName: name })
    const untrusted = hiddenReason({ ...amy, trust_level: 0 }, hit({}), { fleetName: name })
    const rows = hiddenFrom(amy, [hit({ id: "a" }), hit({ id: "b", scope: "self" })], [hit({ id: "a" })], { fleetName: name })
    const chain = [{ retired_agent: "old", successor: "heir" }, { retired_agent: "older", successor: "old" }]
    const owned = ownedAuthors("heir", chain)
    const heir = { name: "heir", trust_level: 2, home_fleet_id: "f1" }
    const inherited = [
      hiddenReason(heir, hit({ scope: "self", author: "older" }), { fleetName: name, owned }),
      hiddenReason(heir, hit({ scope: "self", author: "older" }), { fleetName: name }),
      hiddenReason(heir, hit({ fleet_id: "f2", author: "old" }), { fleetName: name, owned }),
    ]
    const inactive = hiddenReason(amy, hit({ state: "withdrawn" }), { fleetName: name, includeInactive: true })
    console.log(JSON.stringify({
      owned: [...owned].sort(), inherited, inactive, banner: asAgentBanner(amy, name), reasons, privileged, untrusted,
      rows: rows.map((r) => [r.hit.id, r.reason]),
    }))
    """
    got = run_module_json(script, (STATIC_DIR / "asagent.js").as_uri())
    assert got["banner"] == "Results as amy sees them (contributor, home fleet blue)"
    assert got["reasons"] == [
        "a private note of bob",
        "in fleet red, not its home fleet",
        "ranked below the cut-off or filtered",
        "withdrawn, so out of an ordinary search",
        "ranked below the cut-off or filtered",
    ]
    assert got["owned"] == ["heir", "old", "older"]
    assert got["inherited"] == [
        "ranked below the cut-off or filtered",
        "a private note of older",
        "ranked below the cut-off or filtered",
    ]
    assert got["inactive"] == "ranked below the cut-off or filtered"
    assert got["privileged"] == "ranked below the cut-off or filtered"
    assert got["untrusted"] == "untrusted agents read no memories"
    assert got["rows"] == [["b", "a private note of bob"]]


EXPLAIN = {
    "mode": "hybrid",
    "keyword_rank": 1,
    "vector_rank": 3,
    "fused": 0.03125,
    "recency": {"hint": "default", "age_days": 40.2, "half_life_days": 30.0, "decay": 0.3948,
                "floor": 0.8, "floor_applied": True, "factor": 0.8},
    "feedback": {"helpful": 2, "stale": 0, "wrong": 0, "flags_halved": False, "quality": 1.05},
    "social": {"cap": 1.2, "cap_applied": False, "factor": 1.05},
    "importance": {"value": 3, "factor": 1.0},
    "score": 0.02756,
}  # fmt: skip


def _explain_lines(*explains: dict) -> list[list[str]]:  # type: ignore[type-arg]
    script = r"""
    const { explainLines } = await import(process.argv[1])
    console.log(JSON.stringify(JSON.parse(process.argv[2]).map(explainLines)))
    """
    return run_module_json(script, (STATIC_DIR / "explain.js").as_uri(), json.dumps(explains))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_ranking_explanation_reads_in_plain_words() -> None:
    """ADR 0137: explain.js run as it ships: one plain line per part of the score."""
    (lines,) = _explain_lines(EXPLAIN)
    assert lines == [
        "Keyword: rank 1",
        "Vector: rank 3",
        "Fused (RRF): 0.03125",
        "Recency x0.8 (memory date 40 days ago; the 0.8 floor applied)",
        "Feedback x1.05 (2 helpful)",
        "Importance x1 (importance 3)",
        "Score 0.02756",
    ]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_ranking_explanation_names_each_special_case() -> None:
    keyword_only = {**EXPLAIN, "mode": "keyword_only", "vector_rank": None}
    ignored = {
        **EXPLAIN,
        "recency": {
            **EXPLAIN["recency"],
            "hint": "ignore_age",
            "half_life_days": None,
            "floor": None,
            "floor_applied": False,
            "factor": 1.0,
        },
    }
    capped = {
        **EXPLAIN,
        "keyword_rank": None,
        "social": {"cap": 1.2, "cap_applied": True, "factor": 1.2},
        "feedback": {"helpful": 9, "stale": 1, "wrong": 0, "flags_halved": True, "quality": 1.4},
    }
    preferred = {
        **EXPLAIN,
        "recency": {
            **EXPLAIN["recency"],
            "hint": "prefer_recent",
            "floor_applied": False,
            "factor": 0.3948,
        },
    }
    plain = {
        **EXPLAIN,
        "feedback": {**EXPLAIN["feedback"], "helpful": 0, "quality": 1.0},
        "social": {"cap": 1.2, "cap_applied": False, "factor": 1.0},
    }
    got = _explain_lines(keyword_only, ignored, capped, preferred, plain)  # fmt: skip
    assert got[0][1] == "Vector: unavailable, this answer is keyword-only"
    assert got[1][3] == "Recency x1 (this search ignores age)"
    assert got[2][0] == "Keyword: not in the keyword results"
    assert "Feedback x1.4 (9 helpful, 1 stale, flags at half weight)" in got[2]
    assert "Social cap x1.2 (the feedback factor was held at the cap)" in got[2]
    assert got[3][3] == "Recency x0.3948 (memory date 40 days ago; hint prefer_recent)"
    assert got[4][4] == "Feedback x1 (no feedback)"
    assert not any(line.startswith("Social cap") for line in got[0] + got[3] + got[4])


def test_the_memory_browser_asks_for_the_explanation_and_draws_it_as_text() -> None:
    script = (STATIC_DIR / "memories.js").read_text()
    assert "body.explain = true" in script
    assert "Explain ranking" in script
    assert "innerHTML" not in script


def test_csv_exports_leave_the_explanation_out() -> None:
    """The CSV has no column for it, so an export never asks the search for it."""
    lists = (STATIC_DIR / "lists.js").read_text()
    assert "fetchPage({ ...page, exporting: true })" in lists
    portal_views = (STATIC_DIR.parent.parent / "portal" / "static" / "views.js").read_text()
    assert "if (f.explain && !exporting) body.explain = true;" in portal_views
    assert (
        'fetchItems({ ...(applied || filters()), explain: "" }'
        in (STATIC_DIR / "memories.js").read_text()
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_memory_filters_become_api_fields_with_whole_day_ranges() -> None:
    """memfilters.js run as it ships: the form values, the old hash keys and the day bounds."""
    script = r"""
    const m = await import(process.argv[1])
    const hash = (o) => (k) => o[k] || ""
    const none = { state: "active", tags: "", entity: "", created_from: "", created_to: "", occurred_from: "", occurred_to: "" }
    console.log(JSON.stringify({
      plain: m.filterFields(none),
      all: m.filterFields({ ...none, state: "all" }),
      full: m.filterFields({
        state: "withdrawn", tags: " a, b ,,", entity: "Redis", created_from: "2026-11-01", created_to: "2026-11-01",
        occurred_from: "2026-10-01", occurred_to: "2026-10-31",
      }),
      names: [m.parseNames("x,  y ,"), m.addName("a, b", "B"), m.addName("a", "c")],
      states: [
        m.stateFromHash(hash({ state: "superseded" }), "active"), m.stateFromHash(hash({ all: "1" }), "active"),
        m.stateFromHash(hash({ active: "1" }), "all"), m.stateFromHash(hash({}), "all"), m.stateFromHash(hash({ state: "bogus" }), "active"),
      ],
    }))
    """
    got = run_module_json(script, (STATIC_DIR / "memfilters.js").as_uri())
    assert got["plain"] == {"state": "active"}
    assert got["all"] == {"include_inactive": True}
    assert got["full"] == {
        "state": "withdrawn",
        "tags": ["a", "b"],
        "entities": ["Redis"],
        "created_from": "2026-11-01T00:00:00Z",
        "created_to": "2026-11-01T23:59:59.999999Z",
        "occurred_from": "2026-10-01T00:00:00Z",
        "occurred_to": "2026-10-31T23:59:59.999999Z",
    }
    assert got["names"] == [["x", "y"], "a, b", "a, c"]
    assert got["states"] == ["superseded", "all", "active", "all", "active"]


def test_filter_chips_are_buttons_that_do_not_open_the_row() -> None:
    ui = (STATIC_DIR / "ui.js").read_text()
    assert "stopPropagation()" in ui and 'type: "button", class: "chip chip-button"' in ui
    lists = (STATIC_DIR / "lists.js").read_text()
    assert "onTag ? chipButton(" in lists and "event.target === row" in lists
    drawer = (STATIC_DIR / "drawer.js").read_text()
    assert "chipActions.onTag" in drawer and "chipActions.onEntity" in drawer
    memories = (STATIC_DIR / "memories.js").read_text()
    assert "memoryFilterFields(get" in memories and "filterFields(f)" in memories
    assert "Include inactive" not in memories


def test_the_module_map_in_admin_js_names_every_admin_module() -> None:
    header = (STATIC_DIR / "admin.js").read_text().split("\nimport", 1)[0]
    unnamed = [p.name for p in STATIC_DIR.glob("*.js") if f"//   {p.name}" not in header]
    assert unnamed == [], "add these to the module map at the top of admin.js"


def test_agent_rows_offer_edit_and_a_more_menu_in_place_of_every_button() -> None:
    agents = (STATIC_DIR / "agents.js").read_text()
    for gone in ("ownerDialog", "renameDialog", '"Edit owner"', 'text: "Rename"'):
        assert gone not in agents, gone
    assert 'menu("More", inMenu)' in agents
    menu = (STATIC_DIR / "menu.js").read_text()
    for needed in ('popover: "auto"', '"aria-haspopup"', '"aria-expanded"', 'role: "menuitem"'):
        assert needed in menu, needed


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_bar_chart_axis_ticks_whole_counts_and_labels_days_without_crowding() -> None:
    script = r"""
    const { niceScale, xLabelDays } = await import(process.argv[1])
    console.log(JSON.stringify({
      empty: niceScale(0), small: niceScale(3), mid: niceScale(31), big: niceScale(1234),
      month: xLabelDays(30, 440), week: xLabelDays(7, 640), one: xLabelDays(1, 440), none: xLabelDays(0, 440),
    }))
    """
    got = run_module_json(script, (STATIC_DIR / "charts.js").as_uri())
    assert got["empty"] == {"top": 1, "ticks": [0, 1]}
    assert got["small"] == {"top": 3, "ticks": [0, 1, 2, 3]}
    assert got["mid"] == {"top": 40, "ticks": [0, 10, 20, 30, 40]}
    assert got["big"] == {"top": 1500, "ticks": [0, 500, 1000, 1500]}
    assert got["month"][-1] == 29 and len(got["month"]) <= 440 // 64 + 1
    gaps = [b - a for a, b in zip(got["month"], got["month"][1:], strict=False)]
    assert min(gaps) >= max(gaps[:-1])  # the last label never crowds the one before it
    assert got["week"] == [0, 1, 2, 3, 4, 5, 6]
    assert got["none"] == []
    assert got["one"] == [0]


def test_a_pending_agent_is_rejected_through_the_reject_route_and_shows_its_note() -> None:
    agents = (STATIC_DIR / "agents.js").read_text()
    reject_dialog = agents.split("function rejectDialog", 1)[1].split("\nfunction ", 1)[0]
    revoke_dialog = agents.split("function revokeDialog", 1)[1].split("\nfunction ", 1)[0]
    assert "/reject`" in reject_dialog and "/revoke`" not in reject_dialog
    assert "/revoke`" in revoke_dialog and "/reject`" not in revoke_dialog
    assert "the name becomes free" in agents
    activate_dialog = agents.split("function activateDialog", 1)[1].split("\n}\n", 1)[0]
    assert "created_at: agent.created_at" in activate_dialog
    assert "created_at: agent.created_at" in reject_dialog
    assert 'err.code !== "request_replaced"' in agents
    assert "stays reserved — it cannot be registered again" not in agents
    assert "agent.note" in agents.split("export function pendingQueue", 1)[1]
    assert "agent.note" in (STATIC_DIR / "agent.js").read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_pager_windows_a_list_and_shows_its_range_only_when_there_is_more_than_a_page() -> None:
    script = r"""
    class Element {
      constructor(tag) { this.tag = tag; this.kids = []; this.attrs = {}; this.listeners = {} }
      setAttribute(k, v) { this.attrs[k] = v }
      addEventListener(type, fn) { this.listeners[type] = fn }
      append(...kids) { this.kids.push(...kids) }
      set textContent(v) { this.text = v }
      set className(v) { this.cls = v }
    }
    globalThis.Node = Element
    globalThis.document = { createElement: (tag) => new Element(tag), createTextNode: (t) => t }
    const { pageWindow, pager, PAGE_SIZE } = await import(process.argv[1])
    const flat = (el) => (el.kids || []).flatMap((k) => (typeof k === "string" ? [k] : [k.text, ...flat(k)])).filter(Boolean)
    const asked = []
    const line = (total, page) => {
      const bar = pager(total, pageWindow(total, page), (n) => asked.push(n))
      return bar && { text: bar.kids[0].text, buttons: bar.kids.slice(1).map((b) => [b.text, "disabled" in b.attrs]) }
    }
    const next = pager(312, pageWindow(312, 0), (n) => asked.push(n)).kids[2]
    next.listeners.click()
    console.log(JSON.stringify({
      size: PAGE_SIZE,
      empty: pageWindow(0, 0), one: pageWindow(50, 0), two: pageWindow(51, 1), clamped: pageWindow(312, 99), negative: pageWindow(312, -3),
      none: line(0, 0), fits: line(50, 0), first: line(312, 0), middle: line(312, 3), last: line(312, 6), asked,
    }))
    """
    got = run_module_json(script, (STATIC_DIR / "pager.js").as_uri())
    assert got["size"] == 50
    assert got["empty"] == {"page": 0, "start": 0, "end": 0, "last": 0}
    assert got["one"] == {"page": 0, "start": 0, "end": 50, "last": 0}
    assert got["two"] == {"page": 1, "start": 50, "end": 51, "last": 1}
    assert got["clamped"] == {"page": 6, "start": 300, "end": 312, "last": 6}
    assert got["negative"]["page"] == 0
    assert got["none"] is None and got["fits"] is None
    assert got["first"]["text"] == "1\u201350 of 312"
    assert got["first"]["buttons"] == [["Previous", True], ["Next", False]]
    assert got["middle"]["text"] == "151\u2013200 of 312"
    assert got["middle"]["buttons"] == [["Previous", False], ["Next", False]]
    assert got["last"]["text"] == "301\u2013312 of 312"
    assert got["last"]["buttons"] == [["Previous", False], ["Next", True]]
    assert got["asked"] == [1]


def test_the_waiting_queue_rejects_in_bulk_over_every_page_of_what_the_filter_matches() -> None:
    agents = (STATIC_DIR / "agents.js").read_text()
    queue = agents.split("export function pendingQueue", 1)[1].split("\n// --- agents ---", 1)[0]
    assert 'api("POST", "admin/agents/reject"' in agents
    assert "BULK_REJECT_MAX = 100" in agents and "requests.slice(i, i + BULK_REJECT_MAX)" in agents
    matcher = agents.split("const matchesRequest", 1)[1].split("\n", 1)[0]
    assert "agent.name" in matcher and "agent.owner_alias" in matcher and "agent.note" in matcher
    # The header checkbox acts on everything the filter matches, not on the page, and says so.
    assert "for (const agent of matching)" in queue
    assert "`Select all ${fmtNum(matching.length)} matching`" in queue
    assert "pageWindow(matching.length, page)" in queue
    assert "Reject selected (" in queue
    # A large rejection is typed out; the selection survives a refresh but never names a gone agent.
    assert "typedConfirm(" in agents and "TYPED_CONFIRM_FROM" in agents
    assert (
        "pendingSince.get(name) !== createdAt" in queue and "queueSelection.delete(name)" in queue
    )
    assert "queueSelection.set(agent.name, agent.created_at)" in queue
    # What is sent is the request the admin picked, not just its name (ADR 0202).
    assert "({ name, created_at: createdAt })" in agents and "{ names:" not in agents
    assert 's.code === "replaced"' in agents
    # Signing out forgets the picks and a signed-out rejection says nothing more.
    assert "clearQueueSelection()" in (STATIC_DIR / "admin.js").read_text()
    assert "if (outcome.signedOut) return;" in agents
    # The agents page pages as the queue does.
    page = agents.split("export async function viewAgents", 1)[1]
    assert "pageWindow(shown.length, page)" in page and "shown.slice(span.start, span.end)" in page
