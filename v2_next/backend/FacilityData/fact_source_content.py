"""Canonical R04 source identity for the exact immutable decoded queue event."""
from __future__ import annotations

import hashlib
from typing import Any

from backend.FacilityData.fact_output_content import (
    FACT_OUTPUT_DIGEST_SCRATCH_BYTES,
    _FACT_OUTPUT_CHUNK_CHARACTERS,
)
from backend.FacilityData.persistence_payload import iter_canonical_json_payload


FACT_SOURCE_DIGEST_SCRATCH_BYTES = FACT_OUTPUT_DIGEST_SCRATCH_BYTES


def fact_source_payload_digest(decoded_snapshot: Any) -> bytes:
    """Hash all decoded event fields, without retry/output bookkeeping.

    The caller passes the immutable JSON decoded from its admitted envelope
    and owns FACT_SOURCE_DIGEST_SCRATCH_BYTES. This preserves the old queue's
    scalar-key, duplicate-key and tuple normalization instead of changing its
    accepted input encoding. Object/container headers remain separate from
    the payload scratch budget. No file I/O or persistent registry is used.
    """
    digest = hashlib.sha256()
    for chunk in iter_canonical_json_payload(decoded_snapshot, chunk_characters=_FACT_OUTPUT_CHUNK_CHARACTERS):
        digest.update(chunk)
        del chunk
    return digest.digest()
