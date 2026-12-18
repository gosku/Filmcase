from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

# OFR (Open Fuji Recipe) schema version this module reads and writes.
# See https://github.com/gosku/open-fuji-recipe. Bumped only on a breaking
# change; documents with any other value are rejected on import.
OFR_SCHEMA_VERSION = 1


def compute_ofr_hash(*, ofr_settings: Mapping[str, object]) -> str:
    """
    Return the OFR ``hash`` for a recipe's settings: the SHA-256 of the
    canonical settings payload, as a lowercase hex string.

    *ofr_settings* must contain the settings fields only, with every envelope
    field (``v``, ``hash``, ``name``, ``sensors``, ``sources``) already
    excluded, so the digest identifies the dial values alone and is stable
    across apps, names, sources and sensor annotations.

    Canonical form (per the OFR spec): keys sorted alphabetically, serialized
    to compact JSON with no whitespace, UTF-8 encoded, SHA-256 hashed.
    """
    canonical = json.dumps(ofr_settings, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
