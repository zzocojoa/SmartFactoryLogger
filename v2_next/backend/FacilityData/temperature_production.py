"""Independent production boundaries and exactly-once admission dispositions.

This component does no I/O and does not decide that data or trace files are
complete. Its caller owns tickets until asynchronous outcomes resolve, and a
trace publisher may acknowledge a claimed range only after verifying its own
matching publication. No segment-sequence namespace is shared here.
"""
from __future__ import annotations

import threading
from typing import Any, get_args

from backend.FacilityData.persistence_trace import AdmissionRejectionLedger, AdmissionRejectionRange
from backend.FacilityData.spot_observation_queue import FactAdmissionStatus


_ADMISSION_STATUSES = frozenset(get_args(FactAdmissionStatus))


class ProductionAdmissionTicket:
    """An opaque capability: ordinary copies preserve its one-shot identity."""
    __slots__ = ('_owner', '_sequence', '_config_generation', '_resolved')

    def __init__(self, owner: object, sequence: int, config_generation: int) -> None:
        self._owner = owner
        self._sequence = sequence
        self._config_generation = config_generation
        self._resolved = False

    @property
    def sequence(self) -> int:
        return self._sequence

    @property
    def config_generation(self) -> int:
        return self._config_generation

    def __copy__(self) -> ProductionAdmissionTicket:
        return self

    def __deepcopy__(self, _memo: dict[int, Any]) -> ProductionAdmissionTicket:
        return self


class ProductionAdmissionLedger:
    """One independently numbered producer, with unordered terminal callbacks.

    A ticket contains scalar identity only and does not retain this ledger.
    The caller must preserve its ledger and outstanding tickets through shutdown;
    abandoning a ticket leaves an unresolved count, never a fabricated outcome.
    Reasons are existing machine codes, not raw sensor data or exception text.
    """

    def __init__(self, producer_instance_id: str, *, after_sequence: int = 0) -> None:
        if not isinstance(producer_instance_id, str) or not producer_instance_id.strip():
            raise ValueError('A producer identity is required')
        self._validate_counter(after_sequence)
        self._producer_instance_id = producer_instance_id
        self._after_sequence = after_sequence
        self._last_sequence = after_sequence
        self._pending = 0
        self._closed = False
        self._owner = object()
        self._lock = threading.Lock()
        self._ledger = AdmissionRejectionLedger(after_sequence=after_sequence)

    @staticmethod
    def _validate_counter(value: int) -> None:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError('A nonnegative integer is required')

    def begin(self, sequence: int, config_generation: int) -> ProductionAdmissionTicket:
        self._validate_counter(sequence)
        self._validate_counter(config_generation)
        with self._lock:
            if self._closed or sequence != self._last_sequence + 1:
                raise ValueError('Production is closed or its next sequence does not match')
            ticket = ProductionAdmissionTicket(self._owner, sequence, config_generation)
            self._last_sequence = sequence
            self._pending += 1
            # Production is independent of terminal callback order. The legacy
            # ledger normally learns its boundary from serial CSV admissions.
            self._ledger.close(self._last_sequence)
            return ticket

    def resolve(self, ticket: ProductionAdmissionTicket, status: str, reason: str | None) -> None:
        if not isinstance(status, str) or status not in _ADMISSION_STATUSES:
            raise ValueError('Unknown admission outcome')
        if reason is not None and not isinstance(reason, str):
            raise ValueError('Admission reasons must be machine-code text or None')
        with self._lock:
            if (not isinstance(ticket, ProductionAdmissionTicket)
                    or ticket._owner is not self._owner or ticket._resolved):
                raise ValueError('Only an unresolved ticket from this producer may resolve')
            self._ledger.record(ticket.sequence, status, reason, ticket.config_generation)
            # record assigns last_sequence for its existing ordered CSV caller.
            # Restore the independent boundary before any wrapper API can read
            # or claim ranges; do not expose a smaller late callback sequence.
            self._ledger.close(self._last_sequence)
            ticket._resolved = True
            self._pending -= 1

    def freeze(self) -> None:
        """Stop new production without discarding unresolved callbacks."""
        with self._lock:
            self._closed = True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            state = self._ledger.snapshot()
            return {**state, 'producer_instance_id': self._producer_instance_id,
                    'production_after_seq': self._after_sequence,
                    'first_producer_seq': self._after_sequence + 1 if self._last_sequence > self._after_sequence else None,
                    'production_closed': self._closed,
                    'pending_disposition_count': self._pending,
                    'all_dispositions_resolved': self._closed and self._pending == 0}

    def claim_range(self) -> AdmissionRejectionRange | None:
        with self._lock:
            return self._ledger.claim_range()

    def claim_matching_range(self, status: str, reason: str) -> AdmissionRejectionRange | None:
        with self._lock:
            return self._ledger.claim_matching_range(status, reason)

    def has_incompatible_ranges(self, status: str, reason: str) -> bool:
        with self._lock:
            return self._ledger.has_incompatible_ranges(status, reason)

    def has_staged_ranges(self) -> bool:
        with self._lock:
            return self._ledger.has_staged_ranges()

    def stage_range(self, claimed: AdmissionRejectionRange, segment_sequence: int) -> None:
        with self._lock:
            self._ledger.stage_range(claimed, segment_sequence)

    def acknowledge_committed(self, segment_sequence: int) -> None:
        with self._lock:
            self._ledger.acknowledge_committed(segment_sequence)

    def acknowledge_range(self, claimed: AdmissionRejectionRange) -> None:
        """Caller must first verify publication of this exact immutable range."""
        with self._lock:
            self._ledger.acknowledge_range(claimed)

    def rejection_ranges(self) -> tuple[AdmissionRejectionRange, ...]:
        with self._lock:
            return self._ledger.rejection_ranges()
