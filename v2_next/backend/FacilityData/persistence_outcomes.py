"""Pure current-state accounting; no writer, file access or retained event map."""
from __future__ import annotations

from typing import Iterable, Literal


CURRENT_STATE_CONTRACT = 'REQUIRED_SINK_CURRENT_STATES_V1'
PendingOutputState = Literal['DATA_WRITTEN_EVIDENCE_PENDING', 'RECOVERY_PENDING', 'UNCERTAIN', 'PENDING']
CURRENT_OUTPUT_STATES = ('COMMITTED', 'DATA_WRITTEN_EVIDENCE_PENDING', 'RECOVERY_PENDING',
                         'UNCERTAIN', 'PENDING', 'FAILED')


def pending_output_state(*, uncertain: bool, data_written: bool, recovery_pending: bool) -> PendingOutputState:
    """An outstanding output never invents data/evidence commitment.

    Uncertainty overrides an earlier data receipt. Confirmed data awaiting its
    matching evidence is separate from retrying the data destination.
    """
    if uncertain:
        return 'UNCERTAIN'
    if data_written:
        return 'DATA_WRITTEN_EVIDENCE_PENDING'
    if recovery_pending:
        return 'RECOVERY_PENDING'
    return 'PENDING'


def build_sink_state_counts(committed: int, failed: int,
                            pending: Iterable[PendingOutputState]) -> dict[str, int]:
    """Fold each original pending output once; attempts are not additional items."""
    counts = dict.fromkeys(CURRENT_OUTPUT_STATES, 0)
    counts['COMMITTED'], counts['FAILED'] = committed, failed
    for state in pending:
        counts[state] += 1
    return counts
