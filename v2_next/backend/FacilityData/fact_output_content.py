"""R04 canonical temperature-row identity without an aggregate JSON copy."""
from __future__ import annotations

import hashlib
from typing import Iterable, Mapping, Sequence

from backend.FacilityData.persistence_payload import _image_json_string_chunks, image_snapshot_encoding_workspace


FACT_OUTPUT_CONTENT_CONTRACT = 'SPOT_OBSERVATION_FACT_ROW_CONTENT_V1'
_FACT_OUTPUT_CHUNK_CHARACTERS = 2048


def _fact_digest_scratch(chunk_characters: int, width: int) -> int:
    """Reuse the conservative JSON encoder overlap for one escaped fragment.

    This includes the encoder's temporary text allocation, not only the final
    source/escaped/UTF-8 objects visible in the generator's Python frame.
    """
    fragment = 6 * chunk_characters + 2
    return image_snapshot_encoding_workspace(fragment, fragment, width)


FACT_OUTPUT_DIGEST_SCRATCH_BYTES = _fact_digest_scratch(_FACT_OUTPUT_CHUNK_CHARACTERS, 4)


def fact_output_payload_digest(columns: Sequence[str], row: Mapping[str, str]) -> bytes:
    """Hash compact/sorted JSON of contract, column order and final strings.

    The caller owns FACT_OUTPUT_DIGEST_SCRATCH_BYTES inside its existing CSV
    workspace. Strings use the existing bounded encoder. No result registry,
    full encoded row, mutable data-owner state or file operation is retained.
    Python object headers remain separate from the payload-space calculation.
    """
    digest = hashlib.sha256()

    def string(value: str) -> None:
        for chunk in _image_json_string_chunks(value, chunk_characters=_FACT_OUTPUT_CHUNK_CHARACTERS):
            digest.update(chunk)
            # Release this fragment before requesting another from the encoder.
            del chunk

    def array(values: Iterable[str]) -> None:
        digest.update(b'[')
        for index, value in enumerate(values):
            if index:
                digest.update(b',')
            string(value)
        digest.update(b']')

    digest.update(b'{"columns":')
    array(columns)
    digest.update(b',"contract_version":')
    string(FACT_OUTPUT_CONTENT_CONTRACT)
    digest.update(b',"values":')
    array(row.get(column, '') for column in columns)
    digest.update(b'}')
    return digest.digest()
