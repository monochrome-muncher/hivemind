# The Python client package requires Python 3.11 or later

Amends [ADR 0162](0162-python-and-npm-client-packages.md) decision 7.

Status: Accepted. Decided by the owner on 2026-12-07.

## Context

ADR 0162 supported Python 3.10 and later. Python 3.10 had its final security release, 3.10.22, on 2026-10-01, and is now past its end of life. The package's dependencies have already moved on. `httpx2` 2.15 and later, and `langchain-core` 1.8 and later, require Python 3.11. A 3.10 install therefore stays on `httpx2` 2.14 and `langchain-core` 1.7, which get no further fixes, and nothing tells the user. The 3.10 support also cost a dependency (`exceptiongroup`) and a version branch in `client.py`.

## Decision

`hivemind-memory` on PyPI requires Python 3.11 or later. CI runs the Python unit tests and live tests on 3.11, the oldest supported version, and runs the unit tests again on the newest. The `exceptiongroup` backport and its import branch go away. Node support is unchanged.

## Consequences

- An existing 3.10 install keeps the last release that supported it (2.36.x). pip and uv will not offer it anything newer.
- When a Python version reaches its end of life, the floor moves up in the next release, in a new ADR that amends this one.
