"""Measure the topic tags in the keyword index on Postgres (ADR 0172, ROADMAP §4.2(a)).

Since migration 0037 the keyword index holds an entry's topic tags (every tag but the
status tags) at weight C, under the summary (A) and the body (B). This compares, on a
scratch Postgres pool, the keyword index **without** tags (what 0036 and older
built) and **with** them. The vectors and every other part of the pipeline are the
same in both runs, and tags are never embedded (SPEC §7), so the only thing that
differs is the keyword stream. "Without" seeds the entries with no tags, which gives
the old index exactly: tags feed nothing else in search.

Two sets of fixtures:

* ``corpus``: the sixteen domains of ``tests/eval/corpus`` (each alone as one fleet's
  pool, and all together) and the golden and age-varied corpora, as they are. Some
  carry tags, some not, so this is the regression check;
* ``vocabulary``: ``tag_vocabulary.py``, a small slice written for the question: entries
  whose topic tag names a system their text only describes, queries using the tag word,
  distractors, queries where the text should still win, and status-tagged entries.

For each fixture it reports, for the full hybrid search through ``SearchService`` and for the
keyword stream alone, hit@5, MRR and nDCG@10 without and with tags, and the change. On the
vocabulary slice it also counts the status probes ("open question", "anomaly", ...) whose
status-tagged entry the keyword stream returned: it must be none.

Run it against the deployment's embedder (the ``HIVEMIND_EMBEDDING_*`` settings) and a
scratch database named by ``HIVEMIND_DATABASE_URL``. It TRUNCATEs that database like
``make test`` does (``tests/db_guard.py`` refuses a database that looks real), and migrates
it at the embedder's dimension, rebuilding the schema when the dimension differs:
``make measure-tags``.

* ``EVAL_EMBED_CACHE=dir`` keeps vectors on disk so a killed run resumes and a re-run
  embeds nothing;
* ``EVAL_TAGS_SETS=corpus`` or ``vocabulary`` runs one set (both by default);
* ``EVAL_TAGS_EMBEDDER=hash`` swaps in the hash embedder (smoke run: the machinery
  works, the numbers mean nothing);
* ``EVAL_TAGS_JSON=path`` also writes the rows as JSON.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from hivemind.config import SearchConfig
from hivemind.domain.entry import EntryDraft, EntryFilters, Kind
from hivemind.memstore import MemoryStore
from hivemind.ports import Embedder, Store
from hivemind.retrieval.eval import hit_at_k, ndcg_at_k, reciprocal_rank
from hivemind.services.search import SearchService
from hivemind.services.write import WriteService
from tests.eval.tag_vocabulary import STATUS_PROBES, StatusProbe
from tests.eval.tag_vocabulary import fixtures as vocabulary_fixtures
from tests.eval.threshold import Entry, Fixture
from tests.fakes import make_clock

HIT_K = 5
NDCG_K = 10
NO_TAGS = "no tags"
TOPIC_TAGS = "topic tags"
VARIANTS = (NO_TAGS, TOPIC_TAGS)
HYBRID = "hybrid"
KEYWORD = "keyword"
STREAMS = (HYBRID, KEYWORD)
SETS_ENV = "EVAL_TAGS_SETS"
JSON_ENV = "EVAL_TAGS_JSON"
CACHE_ENV = "EVAL_EMBED_CACHE"
EMBEDDER_ENV = "EVAL_TAGS_EMBEDDER"

StoreFactory = Callable[[], AbstractAsyncContextManager[Store]]


@dataclass(frozen=True, slots=True)
class Row:
    """One variant over one fixture, for one stream."""

    fixture: str
    stream: str
    variant: str
    queries: int
    hit_at_5: float
    mrr: float
    ndcg_at_10: float


@dataclass(frozen=True, slots=True)
class Leaks:
    """Status probes whose status-tagged entry the keyword stream returned."""

    variant: str
    probes: int
    leaked: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Measurement:
    rows: list[Row]
    leaks: list[Leaks]


@asynccontextmanager
async def memory_store() -> AsyncIterator[Store]:
    """An empty ``MemoryStore``: the unit test's stand-in for the scratch pool."""
    yield MemoryStore(make_clock())


def scratch_pool(dsn: str, dim: int) -> StoreFactory:
    """Empty ``PgStore`` on the scratch database ``dsn``, migrated at ``dim``.

    Refuses a database that does not look disposable (``tests/db_guard.py``); a pool
    migrated at another dimension is dropped and migrated again.
    """
    from tests.db_guard import check_test_database

    check_test_database(dsn, allow_any=os.environ.get("HM_TEST_ALLOW_ANY_DB") == "1")
    prepared = False

    @asynccontextmanager
    async def empty_store() -> AsyncIterator[Store]:
        import asyncpg

        from hivemind.store import PgStore
        from hivemind.store.migrate import current_embedding_dim, migrate
        from tests.pg import reset_tables

        nonlocal prepared
        if not prepared:
            existing = await current_embedding_dim(dsn)
            if existing is not None and existing != dim:
                conn = await asyncpg.connect(dsn)
                try:
                    await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
                finally:
                    await conn.close()
            await migrate(dsn, dim)
            prepared = True
        await reset_tables(dsn)
        store = PgStore(dsn)
        try:
            yield store
        finally:
            await store.close()

    return empty_store


def entries_for(variant: str, entries: Sequence[Entry]) -> list[Entry]:
    """The fixture's entries as the variant indexes them: without tags, none."""
    if variant == TOPIC_TAGS:
        return list(entries)
    return [(kind, summary, (), body) for kind, summary, _tags, body in entries]


async def _seed(store: Store, embedder: Embedder, entries: Sequence[Entry]) -> list[str]:
    writer = WriteService(store, embedder)
    ids = []
    for kind, summary, tags, body in entries:
        draft = EntryDraft(
            kind=Kind(kind),
            summary=summary,
            tags=tuple(tags),
            body=body,
            author="eval",
            agent="eval",
        )
        ids.append((await writer.write(draft)).id)
    return ids


@dataclass(slots=True)
class _Scores:
    hit: float = 0.0
    rr: float = 0.0
    ndcg: float = 0.0

    def add(self, ranked: Sequence[str], relevant: dict[str, int]) -> None:
        self.hit += hit_at_k(ranked, relevant, HIT_K)
        self.rr += reciprocal_rank(ranked, relevant)
        self.ndcg += ndcg_at_k(ranked, relevant, NDCG_K)


async def measure(
    embedder: Embedder,
    fixture: Fixture,
    make_store: StoreFactory,
    probes: Sequence[StatusProbe] = (),
    *,
    base: SearchConfig | None = None,
) -> Measurement:
    """``fixture`` seeded once per variant into an empty store, then every answerable query
    through the hybrid search and the keyword stream, then the status probes."""
    config = replace(base or SearchConfig(), default_limit=NDCG_K)
    rows: list[Row] = []
    leaks: list[Leaks] = []
    for variant in VARIANTS:
        async with make_store() as store:
            ids = await _seed(store, embedder, entries_for(variant, fixture.entries))
            service = SearchService(store, embedder, config)
            scores = {HYBRID: _Scores(), KEYWORD: _Scores()}
            for query, relevant_indices in fixture.answerable:
                relevant = {ids[i]: 1 for i in relevant_indices}
                hybrid = [h.entry_id for h in await service.search(query, limit=NDCG_K)]
                scores[HYBRID].add(hybrid, relevant)
                keyword = await store.search_keyword(query, EntryFilters(), NDCG_K)
                scores[KEYWORD].add(keyword, relevant)
            n = len(fixture.answerable)
            for stream, s in scores.items():
                rows.append(Row(fixture.name, stream, variant, n, s.hit / n, s.rr / n, s.ndcg / n))
            if probes:
                leaked = []
                for probe in probes:
                    found = await store.search_keyword(probe.query, EntryFilters(), NDCG_K)
                    if ids[probe.entry] in found:
                        leaked.append(probe.query)
                leaks.append(Leaks(variant, len(probes), tuple(leaked)))
    return Measurement(rows, leaks)


def corpus_fixtures() -> list[Fixture]:
    """The existing eval corpora as they are: the sixteen domains and the golden set."""
    from tests.eval.threshold import extended_scenarios

    return extended_scenarios()


def _change(row: Row, base: Row) -> str:
    return (
        f"{row.hit_at_5 - base.hit_at_5:+.3f} / {row.mrr - base.mrr:+.3f} / "
        f"{row.ndcg_at_10 - base.ndcg_at_10:+.3f}"
    )


def report(rows: Sequence[Row], leaks: Sequence[Leaks] = (), model: str | None = None) -> str:
    """Markdown: a line per fixture and stream with both variants and the change."""
    lines = []
    if model:
        lines += [f"Model: `{model}`. Cells are hit@{HIT_K} / MRR / nDCG@{NDCG_K}.", ""]
    lines += [
        f"| fixture | stream | queries | {NO_TAGS} | {TOPIC_TAGS} | change |",
        "|---|---|---|---|---|---|",
    ]
    by_key = {(r.fixture, r.stream, r.variant): r for r in rows}
    for row in rows:
        if row.variant != NO_TAGS:
            continue
        with_tags = by_key.get((row.fixture, row.stream, TOPIC_TAGS))
        if with_tags is None:
            continue
        lines.append(
            f"| {row.fixture} | {row.stream} | {row.queries} | {_cell(row)} "
            f"| {_cell(with_tags)} | {_change(with_tags, row)} |"
        )
    for leak in leaks:
        found = ", ".join(f"`{q}`" for q in leak.leaked) or "none"
        lines += ["", f"Status probes returned by the keyword stream ({leak.variant}): {found}"]
        lines[-1] += f" (of {leak.probes} probes)."
    return "\n".join(lines)


def _cell(row: Row) -> str:
    return f"{row.hit_at_5:.3f} / {row.mrr:.3f} / {row.ndcg_at_10:.3f}"


def to_json(rows: Sequence[Row], leaks: Sequence[Leaks], model: str | None = None) -> str:
    payload = {
        "model": model,
        "rows": [asdict(r) for r in rows],
        "status_probe_leaks": [asdict(x) for x in leaks],
    }
    return json.dumps(payload, indent=2)


def selected_sets(raw: str | None) -> list[str]:
    """``EVAL_TAGS_SETS`` as a list of set names (both by default)."""
    names = [n.strip() for n in (raw or "corpus,vocabulary").split(",") if n.strip()]
    unknown = sorted(set(names) - {"corpus", "vocabulary"})
    if unknown:
        raise ValueError(f"{SETS_ENV} takes corpus and/or vocabulary, not {', '.join(unknown)}")
    return names


def _build_embedder() -> Embedder:
    from hivemind.config import load_settings

    settings = load_settings()
    if os.environ.get(EMBEDDER_ENV) == "hash":
        from tests.fakes import FakeEmbedder

        return FakeEmbedder(settings.embedding_dim)
    from hivemind.embeddings import build_embedder

    inner = build_embedder(settings)
    if cache_dir := os.environ.get(CACHE_ENV):
        from tests.eval.embed_cache import DiskCachingEmbedder

        return DiskCachingEmbedder(inner, cache_dir)
    from tests.eval.threshold import CachingEmbedder

    return CachingEmbedder(inner)


async def _main() -> None:
    from hivemind.config import endpoint_label, load_settings
    from hivemind.embeddings import EmbeddingError

    settings = load_settings()
    sets = selected_sets(os.environ.get(SETS_ENV))
    embedder = _build_embedder()
    make_store = scratch_pool(settings.database_url, embedder.dimension)
    rows: list[Row] = []
    leaks: list[Leaks] = []
    try:
        for name in sets:
            if name == "vocabulary":
                for i, fixture in enumerate(vocabulary_fixtures()):
                    pooled = i == 0  # the pooled fixture carries every status probe
                    m = await measure(
                        embedder, fixture, make_store, STATUS_PROBES if pooled else ()
                    )
                    rows += m.rows
                    leaks += m.leaks
            else:
                for fixture in corpus_fixtures():
                    rows += (await measure(embedder, fixture, make_store)).rows
    except EmbeddingError as exc:
        where = endpoint_label(settings.embedding_endpoint)
        raise SystemExit(f"embedder at {where} unavailable ({exc})") from None
    print(report(rows, leaks, embedder.model_name))
    if path := os.environ.get(JSON_ENV):
        Path(path).write_text(to_json(rows, leaks, embedder.model_name) + "\n")


if __name__ == "__main__":
    asyncio.run(_main())
