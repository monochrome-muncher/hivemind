"""The agent portal runner (``hivemind-portal``, ADR 0095).

Pins the portal's allowlist (agent-key reads and its own routes, nothing
of the data plane's writes or the admin surface), which admin panel files
it serves, the security headers, the static bundle's rules, and a sign-in
end to end through the proxy into an in-process ``hivemind-api``.
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from hivemind.admin.app import STATIC_DIR as ADMIN_STATIC_DIR
from hivemind.api.deps import create_app
from hivemind.api.main import create_app_for_config
from hivemind.config import Settings
from hivemind.domain.access import TrustLevel
from hivemind.domain.audit import AuditFilters
from hivemind.domain.entry import EntryDraft, Kind
from hivemind.memstore import MemoryStore
from hivemind.portal.app import SHARED_MODULES, STATIC_DIR, create_portal_app, is_allowed
from hivemind.ports import Credential
from tests.fakes import (
    FakeAuthenticator,
    agent_credential,
    make_clock,
    make_embedder,
    make_search_config,
)

AGENT = {"X-API-Key": "hm_agent_carol"}
ADMIN = {"X-API-Key": "hm_admin"}


def _api():
    hivemind = create_app_for_config(
        Settings(),
        store=MemoryStore(make_clock()),
        embedder=make_embedder(),
        authenticator=FakeAuthenticator(
            agent_credentials={
                "hm_agent_carol": Credential(
                    user_id="carol",
                    agent_name="carol",
                    access_controlled=True,
                    trust_level=TrustLevel.CONTRIBUTOR,
                )
            }
        ),
        search_config=make_search_config(),
    )
    return hivemind, create_app(hivemind)


def _portal(transport: httpx.AsyncBaseTransport) -> httpx.AsyncClient:
    app = create_portal_app("http://hivemind-api.test", transport=transport)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://portal.test")


# -- the allowlist -----------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "health"),
        ("GET", "whoami"),
        ("GET", "entries/abc123"),
        ("GET", "pins"),
        ("GET", "portal/entries"),
        ("POST", "portal/search"),
        ("GET", "portal/feedback"),
        ("GET", "portal/fleet-feedback"),
        ("GET", "portal/flagged"),
        ("GET", "portal/fleet-flagged"),
        ("POST", "portal/entries/abc123/withdraw"),
        ("POST", "portal/entries/abc123/dismiss-flags"),
        ("PUT", "portal/entries/abc123/pin"),
        ("DELETE", "portal/entries/abc123/pin"),
        ("POST", "portal/cleanup"),
        ("GET", "portal/cleanups"),
        ("POST", "portal/cleanups/abc123/undo"),
        ("POST", "portal/key/lock"),
        ("GET", "portal/history"),
        ("GET", "portal/relied-on"),
        ("GET", "portal/fleet-activity"),
        ("GET", "portal/near-copies"),
        ("GET", "portal/tags"),
        ("POST", "portal/register"),
    ],
)
def test_the_portal_routes_are_forwarded(method: str, path: str) -> None:
    assert is_allowed(method, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        # The data plane's writes and its counted search.
        ("POST", "entries"),
        ("POST", "search"),
        ("GET", "entries"),
        ("POST", "entries/get"),
        ("POST", "entries/x/withdraw"),
        ("POST", "entries/x/feedback"),
        ("POST", "feedback"),
        ("PUT", "entries/x/pin"),
        ("DELETE", "entries/x/pin"),
        ("POST", "agents"),
        # The key request takes one method and no more path; the admin's routes are not its own.
        ("GET", "portal/register"),
        ("PUT", "portal/register"),
        ("DELETE", "portal/register"),
        ("POST", "portal/register/x"),
        ("POST", "portal/registers"),
        ("POST", "admin/agents/x/reject"),
        # The admin surface and the counters.
        ("GET", "metrics"),
        ("GET", "admin/entries"),
        ("GET", "admin/feedback"),
        ("POST", "admin/entries/x/withdraw"),
        ("POST", "admin/entries/x/redact"),
        ("POST", "admin/entries/x/restore"),  # restoring is the admin's (ADR 0124)
        ("POST", "admin/entries/x/dismiss-flags"),  # so is dismissing flags (ADR 0193)
        ("GET", "admin/agents"),
        # Right path, wrong method, or one segment too many.
        ("GET", "portal/search"),
        ("POST", "portal/entries"),
        ("POST", "portal/feedback"),
        ("POST", "portal/flagged"),
        ("GET", "portal/flagged/x"),
        ("GET", "admin/flagged"),
        ("GET", "portal/entries/x/withdraw"),
        ("GET", "portal/entries/x"),
        ("GET", "portal/cleanup"),
        ("POST", "portal/cleanups"),
        ("GET", "portal/cleanups/x/undo"),
        ("POST", "portal/cleanups/x/y/undo"),
        ("POST", "admin/agents/x/cleanup"),
        ("GET", "admin/agent-cleanups"),
        ("POST", "admin/agent-cleanups/x/undo"),
        ("POST", "portal/history"),
        ("GET", "portal/history/x"),
        ("POST", "portal/relied-on"),
        ("GET", "portal/relied-on/x"),
        ("POST", "portal/fleet-activity"),
        ("POST", "portal/near-copies"),
        ("GET", "portal/near-copies/x"),
        ("GET", "admin/near-copies"),
        ("GET", "portal/fleet-activity/x"),
        ("POST", "portal/tags"),
        ("GET", "portal/tags/x"),
        ("GET", "admin/tags"),
        ("GET", "admin/audit-log"),
        ("GET", "portal/key/lock"),
        ("DELETE", "portal/key/lock"),
        ("POST", "portal/key/lock/x"),
        ("POST", "portal/key"),
        ("GET", "entries/x/extra"),
        ("GET", "entries/"),
        ("GET", "pins/x"),
        ("POST", "pins"),
        ("PUT", "pins/x"),
        ("POST", "portal/entries/x/pin"),
        ("GET", "portal/entries/x/pin"),
        ("PUT", "portal/entries/x/pin/y"),
    ],
)
def test_everything_else_is_refused(method: str, path: str) -> None:
    assert not is_allowed(method, path)


# -- end to end through the proxy ---------------------------------------------------


async def test_an_agent_key_reads_and_withdraws_through_the_portal() -> None:
    hivemind, api_app = _api()
    summary = "kaniko needs a cache"
    entry = await hivemind.store.create_entry(
        EntryDraft(kind=Kind.FACT, summary=summary, author="carol", agent="a", scope="self"),
        await make_embedder().embed_text(summary),
    )
    entry_id = entry.id
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        whoami = await portal.get("/v1/whoami", headers=AGENT)
        listed = await portal.get("/v1/portal/entries", params={"author": "carol"}, headers=AGENT)
        hits = await portal.post("/v1/portal/search", json={"query": "kaniko"}, headers=AGENT)
        detail = await portal.get(f"/v1/entries/{entry_id}?history=true", headers=AGENT)
        admin = await portal.get("/v1/portal/entries", headers=ADMIN)
        gone = await portal.post(
            f"/v1/portal/entries/{entry_id}/withdraw", json={"reason": "moved"}, headers=AGENT
        )
    assert whoami.json()["key_kind"] == "agent"
    assert [e["id"] for e in listed.json()] == [entry_id]
    assert [h["entry_id"] for h in hits.json()] == [entry_id]
    assert detail.json()["history"] == {"successors": [], "superseded": []}
    assert admin.status_code == 403  # the admin key belongs in the admin panel
    assert gone.json()["state"] == "withdrawn"
    assert await hivemind.store.search_counts() == []
    assert gone.headers["cache-control"] == "no-store"


async def test_an_id_the_key_cannot_read_looks_like_a_missing_one_through_the_portal() -> None:
    """The portal's search box reads a memory id with ``GET /v1/entries/{id}``
    (the drawer's read): another agent's private note answers exactly like
    an id that names nothing, so the portal never shows that it exists."""
    hivemind, api_app = _api()
    summary = "dave keeps this to himself"
    hidden = await hivemind.store.create_entry(
        EntryDraft(kind=Kind.FACT, summary=summary, author="dave", agent="dave", scope="self"),
        await make_embedder().embed_text(summary),
    )
    mine = await hivemind.store.create_entry(
        EntryDraft(kind=Kind.FACT, summary="carol's note", author="carol", agent="c", scope="self"),
        await make_embedder().embed_text("carol's note"),
    )
    elsewhere = await hivemind.store.create_entry(
        EntryDraft(
            kind=Kind.FACT,
            summary="ops only",
            author="dave",
            agent="dave",
            scope="fleet",
            fleet_id="ops",
        ),
        await make_embedder().embed_text("ops only"),
    )
    missing_id = "00000000-0000-4000-8000-000000000000"
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        readable = await portal.get(f"/v1/entries/{mine.id}", headers=AGENT)
        unreadable = await portal.get(f"/v1/entries/{hidden.id}", headers=AGENT)
        other_fleet = await portal.get(f"/v1/entries/{elsewhere.id}", headers=AGENT)
        missing = await portal.get(f"/v1/entries/{missing_id}", headers=AGENT)
    assert readable.status_code == 200 and readable.json()["id"] == mine.id
    assert other_fleet.status_code == 404
    assert other_fleet.json()["error"]["message"].replace(elsewhere.id, "ID") == missing.json()[
        "error"
    ]["message"].replace(missing_id, "ID")

    def headers(r: httpx.Response) -> dict[str, str]:
        return {k: v for k, v in r.headers.items() if k != "date"}

    assert headers(unreadable) == headers(missing)
    assert unreadable.status_code == missing.status_code == 404
    assert unreadable.json()["error"]["code"] == missing.json()["error"]["code"]
    assert unreadable.json()["error"]["message"].replace(hidden.id, "ID") == missing.json()[
        "error"
    ]["message"].replace(missing_id, "ID")
    assert summary not in unreadable.text


def test_the_portal_search_reads_an_id_through_the_key_bounded_read() -> None:
    """An id in the portal's search box goes to ``GET entries/{id}``, which
    the key's visibility bounds, never to an admin route."""
    script = (STATIC_DIR / "views.js").read_text()
    assert "entryIdIn(f.q)" in script
    assert 'api("GET", `entries/${encodeURIComponent(id)}`)' in script
    assert "admin/" not in script


# -- pin and unpin (ADR 0116) ------------------------------------------------------


def _fleet_api():
    store = MemoryStore(make_clock())
    hivemind = create_app_for_config(
        Settings(),
        store=store,
        embedder=make_embedder(),
        authenticator=FakeAuthenticator(
            agent_credentials={
                "hm_agent_dev": agent_credential("dev", "ops"),
                "hm_agent_lead": agent_credential("lead", "ops", TrustLevel.PRIVILEGED),
                "hm_agent_lurk": agent_credential("lurk", "ops", TrustLevel.LURKER),
                "hm_agent_away": agent_credential("away", "other"),
                "hm_agent_heir": Credential(
                    user_id="heir",
                    agent_id="heir",
                    agent_name="heir",
                    access_controlled=True,
                    trust_level=TrustLevel.CONTRIBUTOR,
                    home_fleet_id="ops",
                    inherits_from=("old",),
                ),
            }
        ),
        search_config=make_search_config(),
    )
    return store, create_app(hivemind)


async def _fleet_entry(store: MemoryStore, summary: str, scope: str = "fleet") -> str:
    entry = await store.create_entry(
        EntryDraft(
            kind=Kind.FACT,
            summary=summary,
            author="dev",
            agent="dev",
            scope=scope,
            fleet_id="ops" if scope == "fleet" else None,
        ),
        await make_embedder().embed_text(summary),
    )
    return entry.id


def _key(name: str) -> dict[str, str]:
    return {"X-API-Key": f"hm_agent_{name}"}


async def test_an_agent_pins_and_unpins_through_the_portal_and_it_is_audited() -> None:
    store, api_app = _fleet_api()
    entry_id = await _fleet_entry(store, "deploys go through the runner pool")
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        pinned = await portal.put(f"/v1/portal/entries/{entry_id}/pin", headers=_key("dev"))
        shown = await portal.get("/v1/pins", headers=_key("lead"))
        # A privileged agent may unpin someone else's pin.
        unpinned = await portal.delete(f"/v1/portal/entries/{entry_id}/pin", headers=_key("lead"))
        again = await portal.delete(f"/v1/portal/entries/{entry_id}/pin", headers=_key("lead"))
    assert pinned.status_code == 200
    assert [p["id"] for p in shown.json()["pins"]] == [entry_id]
    assert unpinned.json() == {"entry_id": entry_id, "removed": True}
    assert again.json()["removed"] is False
    rows = list(reversed(await store.list_audit(AuditFilters(), 50)))
    assert [(r.action.value, r.actor_kind.value, r.actor) for r in rows] == [
        ("entry.pin", "agent_key", "dev"),
        ("entry.unpin", "agent_key", "lead"),
    ]
    assert rows[0].detail["via"] == rows[1].detail["via"] == "portal"


async def test_portal_pins_keep_the_pin_rules_and_the_agent_key_gate() -> None:
    store, api_app = _fleet_api()
    entry_id = await _fleet_entry(store, "a fleet rule")
    private_id = await _fleet_entry(store, "a private note", scope="self")
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        url = f"/v1/portal/entries/{entry_id}/pin"
        lurker = await portal.put(url, headers=_key("lurk"))
        away = await portal.put(url, headers=_key("away"))
        admin = await portal.put(url, headers=ADMIN)
        org = await portal.put(url, headers={"X-API-Key": "hm_org"})
        admin_unpin = await portal.delete(url, headers=ADMIN)
        not_fleet = await portal.put(f"/v1/portal/entries/{private_id}/pin", headers=_key("dev"))
        unknown = await portal.put("/v1/portal/entries/nope/pin", headers=_key("dev"))
        direct = await portal.put(f"/v1/entries/{entry_id}/pin", headers=_key("dev"))
    assert lurker.status_code == 403
    assert away.status_code == 404  # another fleet's entry is not visible to it
    assert admin.status_code == admin_unpin.status_code == org.status_code == 403
    assert not_fleet.status_code == 422  # only fleet entries can be pinned
    assert unknown.status_code == 404
    assert direct.status_code == 404  # the data plane's pin stays off the portal proxy
    assert await store.list_audit(AuditFilters(), 50) == []


async def test_the_portal_pin_cap_is_three_per_agent_with_a_plain_message() -> None:
    store, api_app = _fleet_api()
    ids = [await _fleet_entry(store, f"rule number {n}") for n in range(4)]
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        for entry_id in ids[:3]:
            ok = await portal.put(f"/v1/portal/entries/{entry_id}/pin", headers=_key("dev"))
            assert ok.status_code == 200
        over = await portal.put(f"/v1/portal/entries/{ids[3]}/pin", headers=_key("dev"))
    assert over.status_code == 422
    assert "unpin one first" in over.json()["error"]["message"]


def test_the_sign_in_screen_offers_the_key_request_and_the_form_posts_to_the_register_route() -> (
    None
):
    index = (STATIC_DIR / "index.html").read_text()
    assert 'id="request-key"' in index and "Request an agent key" in index
    portal = (STATIC_DIR / "portal.js").read_text()
    assert '$("request-key").addEventListener("click", openKeyRequest)' in portal
    request = (STATIC_DIR / "request.js").read_text()
    assert 'api("POST", "portal/register"' in request
    assert "maxlength: String(NOTE_LIMIT)" in request and "NOTE_LIMIT = 500" in request
    assert "setKey" not in request  # the request never touches the key session


# -- the key request needs no key ---------------------------------------------------


async def test_a_key_request_goes_through_the_portal_without_a_key() -> None:
    hivemind, api_app = _api()
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        sent = await portal.post(
            "/v1/portal/register",
            json={"name": "billing-bot", "owner_alias": "Dana", "note": "payments team"},
        )
        entries = await portal.get("/v1/portal/entries")
    assert sent.status_code == 201, sent.text
    assert sent.json() == {"name": "billing-bot", "status": "pending", "already_registered": False}
    assert sent.headers["cache-control"] == "no-store"
    assert entries.status_code == 401  # every other portal call still needs a key
    agent = await hivemind.store.get_agent("billing-bot")
    assert agent is not None and agent.note == "payments team"


async def test_a_key_request_over_the_portal_carries_no_key_back() -> None:
    _, api_app = _api()
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        first = await portal.post("/v1/portal/register", json={"name": "a1", "owner_alias": "Dana"})
        again = await portal.post("/v1/portal/register", json={"name": "a1", "owner_alias": "Dana"})
    assert again.status_code == 200
    for answer in (first, again):
        assert set(answer.json()) == {"name", "status", "already_registered"}


# -- the static bundle --------------------------------------------------------------


async def test_the_portal_serves_its_page_and_only_the_shared_admin_files() -> None:
    _, api_app = _api()
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        page = await portal.get("/")
        own = await portal.get("/static/portal.js")
        shared = {name: await portal.get(f"/static/{name}") for name in SHARED_MODULES}
        admin_only = [
            await portal.get(f"/static/{name}")
            for name in ("admin.js", "core.js", "agents.js", "index.html", "memories.js")
        ]
        health = await portal.get("/healthz")
    assert page.status_code == own.status_code == health.status_code == 200
    assert "agent portal" in page.text
    for name, resp in shared.items():
        assert resp.status_code == 200, name
        assert resp.content == (ADMIN_STATIC_DIR / name).read_bytes(), name
    # index.html at /static/ is the portal's own page, never the admin panel's.
    assert [r.status_code for r in admin_only[:3]] == [404, 404, 404]
    assert admin_only[3].content == (STATIC_DIR / "index.html").read_bytes()
    assert admin_only[4].status_code == 404


def test_the_portal_and_admin_files_do_not_collide() -> None:
    """A portal file named like a shared one would be shadowed by it."""
    own = {p.name for p in STATIC_DIR.iterdir()}
    assert own.isdisjoint(SHARED_MODULES)
    for name in SHARED_MODULES:
        assert (ADMIN_STATIC_DIR / name).is_file(), name


def _scripts() -> list[Path]:
    """The portal's scripts plus the shared ones it serves."""
    own = sorted(STATIC_DIR.glob("*.js"))
    assert own, "no portal script found"
    return own + [ADMIN_STATIC_DIR / n for n in SHARED_MODULES if n.endswith(".js")]


def test_the_portal_scripts_never_build_links_from_data() -> None:
    for script in sorted(STATIC_DIR.glob("*.js")):
        js = script.read_text()
        assert ".href =" not in js and 'setAttribute("href"' not in js, script.name
        for href in re.findall(r"\b(?:href|Href):\s*([^,}]+)", js):
            assert re.search(r"\bviewHref\(", href) or re.match(r"""\s*(?:["'`]#|null)""", href), (
                script.name,
                href,
            )
        assert "root.replaceChildren(" not in js, script.name


def test_the_scripts_load_only_modules_the_portal_serves() -> None:
    served = {p.name for p in _scripts()}
    for script in _scripts():
        for target in re.findall(r"""from\s+["']([^"']+)["']""", script.read_text()):
            assert target.startswith("./"), (script.name, target)
            assert target[2:] in served, (script.name, target)


def test_the_portal_keeps_its_key_in_its_own_slot() -> None:
    session = (STATIC_DIR / "session.js").read_text()
    assert 'KEY_STORAGE = "hivemind.portalKey"' in session
    assert "hivemind.adminKey" not in "".join(p.read_text() for p in STATIC_DIR.glob("*.js"))


async def test_a_lurker_cannot_unpin_through_the_portal() -> None:
    store, api_app = _fleet_api()
    entry_id = await _fleet_entry(store, "a pinned rule")
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        await portal.put(f"/v1/portal/entries/{entry_id}/pin", headers=_key("dev"))
        refused = await portal.delete(f"/v1/portal/entries/{entry_id}/pin", headers=_key("lurk"))
        still = await portal.get("/v1/pins", headers=_key("dev"))
    assert refused.status_code == 403
    assert [p["id"] for p in still.json()["pins"]] == [entry_id]


async def test_the_portal_fleet_cap_is_ten() -> None:
    store, api_app = _fleet_api()
    ids = [await _fleet_entry(store, f"fleet rule {n}") for n in range(11)]
    for n, entry_id in enumerate(ids[:10]):
        await store.pin_entry("ops", entry_id, f"member-{n}", 10, [], None, ())
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        over = await portal.put(f"/v1/portal/entries/{ids[10]}/pin", headers=_key("dev"))
    assert over.status_code == 422
    assert "10 pinned entries" in over.json()["error"]["message"]


async def test_inherited_pins_count_toward_the_portal_cap_of_three() -> None:
    store, api_app = _fleet_api()
    ids = [await _fleet_entry(store, f"rule {n}") for n in range(4)]
    for entry_id in ids[:2]:  # pinned by an agent retired in the heir's favour
        await store.pin_entry("ops", entry_id, "old", 10, [], 3, ())
    async with _portal(httpx.ASGITransport(app=api_app)) as portal:
        third = await portal.put(f"/v1/portal/entries/{ids[2]}/pin", headers=_key("heir"))
        fourth = await portal.put(f"/v1/portal/entries/{ids[3]}/pin", headers=_key("heir"))
    assert third.status_code == 200
    assert fourth.status_code == 422
    assert "unpin one first" in fourth.json()["error"]["message"]


async def test_a_data_plane_pin_is_audited_without_via() -> None:
    store, api_app = _fleet_api()
    entry_id = await _fleet_entry(store, "a rule")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api_app), base_url="http://api.test"
    ) as api:
        assert (
            await api.put(f"/v1/entries/{entry_id}/pin", headers=_key("dev"))
        ).status_code == 200
    (row,) = await store.list_audit(AuditFilters(), 50)
    assert "via" not in row.detail


def test_the_portal_never_hands_the_drawer_a_restore_action() -> None:
    """The drawer is shared (ADR 0091); only the admin side passes ``restoreEntry``, so the portal
    shows no Restore button (ADR 0124)."""
    for page in STATIC_DIR.glob("*.js"):
        assert "restoreEntry" not in page.read_text(encoding="utf-8"), page.name


def test_the_portal_offers_keep_it_only_for_what_the_key_may_withdraw() -> None:
    """The portal hands the drawer ``dismissFlags`` (ADR 0197) behind the same predicate as
    Withdraw, and calls the portal route, never the admin one."""
    portal = (STATIC_DIR / "portal.js").read_text(encoding="utf-8")
    assert "canDismissFlags: canCare" in portal and "canWithdraw: canCare" in portal
    assert "`portal/entries/${encodeURIComponent(id)}/dismiss-flags`" in portal
    assert "admin/entries" not in portal


def test_the_portal_memory_and_search_pages_take_the_shared_filters() -> None:
    views = (STATIC_DIR / "views.js").read_text()
    assert views.count("memoryFilterFields(") == 2 and views.count("filterFields(") >= 2
    assert (
        'memoryFilterFields((k) => params.get(k) || "", "all")' in views
    )  # Its memories: every state
    assert "Include inactive" not in views and "Active only" not in views
    assert "memfilters.js" in SHARED_MODULES
    assert "since.js" in SHARED_MODULES


def test_the_home_fleet_filters_and_counts_its_unverified_memories() -> None:
    """ADR 0156: the fleet memories take the "Unverified only" filter, and the
    count beside it is one capped list read, never the admin-only metrics."""
    views = (STATIC_DIR / "views.js").read_text()
    assert 'id: "f-unverified"' in views
    assert 'fleetMemories({ unverified: "true", limit: PORTAL_LIMIT })' in views
    assert "metrics" not in views


def test_every_portal_drawer_marks_the_fleet_lists_stale() -> None:
    """ADR 0204: a change made in any drawer makes both fleet lists read past the server cache,
    so only views.js's own ``openEntry`` opens the drawer there."""
    views = (STATIC_DIR / "views.js").read_text()
    assert views.count("openDrawerEntry(") == 1 and "openEntry as openDrawerEntry" in views
    assert views.count("...fleetListQuery()") == 2
    assert "cacheBypass" not in views


def test_the_home_fleet_keeps_the_last_visit_per_agent_and_marks_what_is_new() -> None:
    views = (STATIC_DIR / "views.js").read_text()
    assert "hivemind.portal.lastSeen.${me.name}" in views
    assert views.count("visit.commit()") == 1
    assert "isNew:" in views and "since.js" in views
    assert not re.search(r"\buser\b", (ADMIN_STATIC_DIR / "since.js").read_text(), re.I)


def test_the_portal_shows_fleet_ratings_in_the_nav_only_to_a_privileged_agent() -> None:
    """ADR 0200: the nav link starts hidden and ``paintWho`` reveals it at level 3; the page reads
    the fleet route and reuses the shared feedback table; the server decides."""
    index = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert re.search(r'id="nav-fleet-ratings"[^>]* hidden>.*Fleet ratings</a>', index)
    portal = (STATIC_DIR / "portal.js").read_text(encoding="utf-8")
    assert '$("nav-fleet-ratings").hidden = me.trust_level < 3' in portal
    assert '"fleet-ratings": viewFleetRatings' in portal
    views = (STATIC_DIR / "views.js").read_text(encoding="utf-8")
    assert '"portal/fleet-feedback"' in views and "feedbackTable(" in views
