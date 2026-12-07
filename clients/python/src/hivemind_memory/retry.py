"""Which failed tool calls the client tries again, and how long it waits first (ADR 0180)."""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass

DEFAULT_RETRIES = 2
READ_TOOLS = ("hive_search", "hive_get", "hive_list", "hive_pinned", "hive_whoami")

_FIRST_WAIT = 1.0
_LONGEST_WAIT = 10.0
_JITTER = 0.25
_GATEWAY_STATUSES = frozenset({502, 503, 504})

sleep = asyncio.sleep


@dataclass(frozen=True)
class HttpFailure:
    """A non-2xx answer: its status, the ``error`` of its JSON body and its ``Retry-After``."""

    status: int
    error: str | None = None
    retry_after: float | None = None


def checked_retries(retries: int) -> int:
    if retries < 0:
        raise ValueError(f"retries must be 0 or more, not {retries}")
    return retries


def worth_retrying(tool: str, *, code: str | None = None, http: HttpFailure | None = None) -> bool:
    """Whether a call that refused with ``code``, or failed with ``http``, may run again.

    A write runs again only when the server says it stored nothing: ``fleet_busy`` rolled the
    write back, and a 503 ``store_unavailable`` came from the key check, before any tool ran.
    """
    if code == "fleet_busy":
        return True
    if http is not None and http.status == 503 and http.error == "store_unavailable":
        return True
    if tool not in READ_TOOLS:
        return False
    return code == "store_unavailable" or (http is not None and http.status in _GATEWAY_STATUSES)


def wait_before(retry: int, http: HttpFailure | None = None) -> float:
    """Seconds before retry number ``retry`` (from 1): at least the server's hint, else 1 s doubling."""
    if http is not None and http.retry_after is not None:
        wait = http.retry_after * random.uniform(1, 1 + _JITTER)
    else:
        wait = _FIRST_WAIT * 2 ** (retry - 1) * random.uniform(1 - _JITTER, 1 + _JITTER)
    return min(wait, _LONGEST_WAIT)
