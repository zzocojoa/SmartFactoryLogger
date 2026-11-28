"""R04 image envelope/row identities using the existing bounded JSON stream."""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from backend.FacilityData.fact_source_content import FACT_SOURCE_DIGEST_SCRATCH_BYTES, fact_source_payload_digest


IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES = FACT_SOURCE_DIGEST_SCRATCH_BYTES
IMAGE_SOURCE_CONTENT_CONTRACT = 'SPOT_IMAGE_CAPTURE_ENVELOPE_V1'
IMAGE_FACT_CONTENT_CONTRACT = 'SPOT_IMAGE_FACT_ROW_CONTENT_V1'


def image_output_decode_requirement(text_bytes: int) -> int:
    """One unfinished output's shared decode/hash demand, not an RSS bound.

    The native decoder currently permits retained strings up to its full
    2*text_bytes peak. Keep the complete bounded hash scratch above that peak;
    do not assume the stronger retained<=text_bytes bound. Even no-snapshot
    captures require this scratch. Admission will take the largest unfinished
    demand once in the existing single-worker pool, not once per queued body.
    Native admission/borrowing integration is still a separate requirement.
    """
    if not isinstance(text_bytes, int) or isinstance(text_bytes, bool) or text_bytes < 0:
        raise ValueError('Image text bytes must be a nonnegative integer')
    return 2 * text_bytes + IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES


def image_source_payload_digest(*, capture_id: str, captured_at: float, image_digest: bytes,
                                source_url: str, source: str, image_age_ms: float | None,
                                link_checked_at: float | None, observation_snapshot: Any) -> bytes:
    """Hash the original envelope, representing original JPEG bytes by SHA256.

    The native caller owns IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES. The snapshot is
    referenced, never copied; retry counters, reservations, paths and later
    writer state are not original payload fields. Binding has its own receipt.
    """
    if not isinstance(image_digest, bytes) or len(image_digest) != 32:
        raise ValueError('Original image SHA256 is required')
    return fact_source_payload_digest({
        'contract_version': IMAGE_SOURCE_CONTENT_CONTRACT, 'capture_id': capture_id,
        'captured_at': captured_at, 'image_sha256': image_digest.hex(),
        'source_url': source_url, 'source': source, 'image_age_ms': image_age_ms,
        'link_checked_at': link_checked_at, 'observation_snapshot': observation_snapshot,
    })


def image_fact_payload_digest(columns: Sequence[str], fact: Mapping[str, str]) -> bytes:
    """Hash the contract, exact column order and final row strings.

    Caller owns IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES. Two fixed-column lists only
    retain existing string references; no aggregate row text/bytes are built.
    Container/object headers remain separate from the payload scratch bound.
    """
    return fact_source_payload_digest({'contract_version': IMAGE_FACT_CONTENT_CONTRACT,
        'columns': list(columns), 'values': [fact.get(column, '') for column in columns]})
