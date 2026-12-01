"""A small "tag vocabulary" slice for ``make measure-tags`` (ADR 0172).

Three short domains of the kind of work an agent fleet files. Each entry's topic
tag names a system or term that its text refers to only indirectly (tag
``pgbouncer``, text "the connection pooler"), so a search that uses the tag word
can find it only through the tag. The slice is written not to flatter the change:

* some queries name a system the text names too (``karpenter expireAfter``,
  ``iceberg table format``), where the text match must still win;
* distractors share words with the target (a client-side pool beside the
  connection pooler, a cold storage "vault" beside the secrets manager);
* status-tagged entries (``open-question``, ``anomaly``, ``unverified``,
  ``dead-end``, ``security-finding``, ``alternative``) carry a topic tag too, and
  ``STATUS_PROBES`` are queries made of the status words: the keyword stream must
  not return the entry because of its status tag.

Entries and queries are hand-written, a few dozen of each; the numbers are a
sanity check on the direction, not a benchmark.
"""

from __future__ import annotations

from dataclasses import dataclass

from tests.eval.domains import Domain
from tests.eval.threshold import Fixture

PLATFORM = Domain(
    "tags: platform",
    (
        (
            "fact",
            "The connection pooler in front of the primary allows 200 client connections and "
            "20 server connections per database",
            ("pgbouncer", "postgres"),
            "Sized in the March capacity review. Raising the server side past 20 starved the "
            "primary of backends during failover tests.",
        ),
        (
            "fact",
            "The connection pooler runs in transaction mode, so session-level prepared "
            "statements and advisory locks break",
            ("pgbouncer", "postgres"),
            None,
        ),
        (
            "fact",
            "The client-side connection pool of the checkout service is capped at 20 "
            "connections per pod",
            ("hikaricp", "checkout"),
            None,
        ),
        (
            "insight",
            "Pool exhaustion alerts on the checkout service fire when waiting threads stay "
            "above 5 for two minutes",
            ("hikaricp", "alerting"),
            None,
        ),
        (
            "fact",
            "Karpenter NodePool for general workloads sets expireAfter to 336h so nodes pick "
            "up patched AMIs",
            ("kubernetes", "nodes"),
            None,
        ),
        (
            "insight",
            "The node autoscaler drained capacity twice in one week when interruption notices "
            "arrived together",
            ("karpenter", "spot-instances"),
            "Both times the replacement nodes took eight minutes to become ready.",
        ),
        (
            "decision",
            "Production deploys go out through the progressive delivery controller with a "
            "10 percent canary for 15 minutes",
            ("argo-rollouts", "deploys"),
            None,
        ),
        (
            "insight",
            "Latency on the internal API doubled after the mesh upgrade, cause not found yet",
            ("open-question", "istio"),
            None,
        ),
        (
            "fact",
            "Retry storms have been seen on the order queue during broker restarts",
            ("anomaly", "rabbitmq"),
            "Seen three times since January, always within a minute of a rolling restart.",
        ),
        (
            "fact",
            "The edge proxy terminates ingress traffic with a 60 second idle timeout",
            ("envoy", "ingress"),
            None,
        ),
    ),
    (
        ("pgbouncer pool size", (0,)),
        ("pgbouncer prepared statements", (1,)),
        ("karpenter expireAfter", (4,)),
        ("argo rollouts canary", (6,)),
        ("rabbitmq retry storms", (8,)),
    ),
    ("gpu scheduling for training jobs", "windows node pools"),
)

DATA = Domain(
    "tags: data",
    (
        (
            "fact",
            "The orchestrator retries a failed task three times with a ten minute delay "
            "before paging",
            ("airflow", "scheduling"),
            None,
        ),
        (
            "fact",
            "Backfills run with max_active_runs of 2 so they do not starve the nightly loads",
            ("airflow", "backfills"),
            None,
        ),
        (
            "fact",
            "The columnar warehouse bills by bytes scanned, so dashboards must filter on the "
            "partition date",
            ("bigquery", "cost"),
            None,
        ),
        (
            "insight",
            "Wide joins on the events table spilled to disk until the clustering key matched "
            "the join key",
            ("snowflake", "performance"),
            None,
        ),
        (
            "fact",
            "Change data capture from the orders database lags by up to 40 seconds at peak",
            ("debezium", "orders"),
            None,
        ),
        (
            "decision",
            "Table format for the lake is Iceberg, because every query engine we run reads it",
            ("iceberg", "lakehouse"),
            None,
        ),
        (
            "insight",
            "Schema drift from the mobile app broke the ingestion job twice in March",
            ("unverified", "ingestion"),
            None,
        ),
        (
            "fact",
            "Online features are served from a key-value cache with a 5 ms p99",
            ("feast", "ml-features"),
            None,
        ),
        (
            "insight",
            "Rewriting the staging layer in raw SQL instead of macros was abandoned after "
            "two weeks",
            ("dead-end", "dbt"),
            None,
        ),
    ),
    (
        ("airflow retry policy", (0,)),
        ("bigquery partition cost", (2,)),
        ("debezium lag", (4,)),
        ("iceberg table format", (5,)),
        ("feast online features", (7,)),
    ),
    ("streaming joins with flink", "column level lineage"),
)

SECURITY = Domain(
    "tags: security",
    (
        (
            "fact",
            "Service credentials are issued by the secrets manager with a 24 hour lease and "
            "rotated by the sidecar",
            ("vault", "secrets"),
            None,
        ),
        (
            "fact",
            "Backups are kept in a cold storage vault for seven years",
            ("backups", "retention"),
            None,
        ),
        (
            "fact",
            "Container images are scanned at build time and blocked from production on any "
            "critical finding",
            ("trivy", "supply-chain"),
            None,
        ),
        (
            "insight",
            "The web application firewall blocked a legitimate partner callback because of a "
            "body size rule",
            ("waf", "partners"),
            None,
        ),
        (
            "fact",
            "Dependency updates are opened by a bot weekly and merged after the test suite passes",
            ("dependabot", "dependencies"),
            None,
        ),
        (
            "decision",
            "Penetration tests of the payment flow are scheduled twice a year by an outside firm",
            ("pentest", "payments"),
            None,
        ),
        (
            "fact",
            "The admin endpoint accepts a path traversal in the export parameter",
            ("security-finding", "admin-api"),
            None,
        ),
        (
            "insight",
            "Mutual TLS between services could replace the token check at the gateway",
            ("alternative", "mtls"),
            None,
        ),
    ),
    (
        ("vault lease rotation", (0,)),
        ("trivy critical findings", (2,)),
        ("waf false positive partner", (3,)),
        ("dependabot", (4,)),
        ("pentest schedule", (5,)),
        ("mtls gateway", (7,)),
    ),
    ("hardware security module for signing", "phishing simulation results"),
)

DOMAINS: tuple[Domain, ...] = (PLATFORM, DATA, SECURITY)
POOLED_NAME = "tag vocabulary, all three together"


@dataclass(frozen=True, slots=True)
class StatusProbe:
    """A query made of a status word and the entry (index in the pooled fixture) that
    carries that status tag and no such word in its text: the keyword stream must not
    return it."""

    query: str
    entry: int


def _offset(domain: Domain) -> int:
    return sum(len(d.entries) for d in DOMAINS[: DOMAINS.index(domain)])


STATUS_PROBES: tuple[StatusProbe, ...] = (
    StatusProbe("open question", _offset(PLATFORM) + 7),
    StatusProbe("anomaly", _offset(PLATFORM) + 8),
    StatusProbe("unverified", _offset(DATA) + 6),
    StatusProbe("dead end", _offset(DATA) + 8),
    StatusProbe("security finding", _offset(SECURITY) + 6),
    StatusProbe("alternative", _offset(SECURITY) + 7),
)


def _domain_fixture(domain: Domain) -> Fixture:
    return Fixture(domain.name, domain.entries, domain.answerable, domain.unanswered)


def _pooled_fixture() -> Fixture:
    entries = tuple(entry for d in DOMAINS for entry in d.entries)
    answerable = tuple(
        (query, tuple(_offset(d) + i for i in relevant))
        for d in DOMAINS
        for query, relevant in d.answerable
    )
    return Fixture(POOLED_NAME, entries, answerable, ())


def fixtures() -> list[Fixture]:
    """The three domains pooled first, then each alone."""
    return [_pooled_fixture(), *(_domain_fixture(d) for d in DOMAINS)]
