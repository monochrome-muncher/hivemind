"""What the ``on_call`` hook hears about each tool call (ADR 0181)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

Outcome = Literal["ok", "refused", "error"]


@dataclass(frozen=True)
class ToolCall:
    """One tool call, all its retries included.

    ``outcome`` is ``ok`` for a reply, ``refused`` for an error envelope (``code`` is its code)
    and ``error`` for a raised exception (``code`` is its ``HivemindError`` code, if any).
    """

    name: str
    seconds: float
    outcome: Outcome
    code: str | None
    attempts: int


OnCall = Callable[[ToolCall], None]


_log = logging.getLogger("hivemind_memory")


def report(on_call: OnCall | None, call: ToolCall) -> None:
    """Tell the hook; a failing hook never fails the call, it is only logged."""
    if on_call is None:
        return
    try:
        on_call(call)
    except Exception:
        _log.warning("the on_call hook failed", exc_info=True)
