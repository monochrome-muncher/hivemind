"""One key format for every key, from the API and the ``hivemind-keys`` CLI alike."""

from __future__ import annotations

import re

from hivemind.store.credential_sql import new_raw_key

# ``hm_`` and 32 random bytes as unpadded URL-safe base64.
KEY_FORMAT = re.compile(r"hm_[A-Za-z0-9_-]{43}")


def test_a_new_key_is_hm_and_32_bytes_of_url_safe_base64() -> None:
    assert KEY_FORMAT.fullmatch(new_raw_key())


def test_every_new_key_differs() -> None:
    assert len({new_raw_key() for _ in range(100)}) == 100
