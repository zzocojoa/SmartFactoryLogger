"""Bounded original image-acquisition identities, bindings and dispositions.

Unlike temperature poll IDs, omitted image UUIDs cannot be reconstructed from
ordinal ranges. Every acquisition therefore needs its own retained identity,
even when storage is disabled. The shared publisher owns no second image copy.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Any

from backend.FacilityData.image_output_evidence import ImageOutputIntent, ImageOutputPublisher
from backend.FacilityData.persistence_identity import image_persistence_identity_digest
from backend.FacilityData.persistence_trace import TRACE_PENDING_SEGMENT_LIMIT, TRACE_SEGMENT_RECORD_LIMIT
from backend.FacilityData.temperature_production import ProductionAdmissionLedger, ProductionAdmissionTicket
from backend.FacilityData.temperature_production_trace import TemperatureProductionRecorder


@dataclass(frozen=True)
class ImageAdmissionBinding:
    config_generation: int
    destinations: tuple[tuple[str, str], ...]


class ImageAcquisitionPlan:
    """Opaque scalar-only capability; ordinary copies keep its one-shot identity."""
    __slots__ = ('_owner', '_ticket', '_capture_id', '_identity_retained', '_binding', '_output_intent')

    def __init__(self, owner: object, ticket: ProductionAdmissionTicket,
                 capture_id: str, identity_retained: bool) -> None:
        self._owner = owner
        self._ticket = ticket
        self._capture_id = capture_id
        self._identity_retained = identity_retained
        self._binding: ImageAdmissionBinding | None = None
        self._output_intent: ImageOutputIntent | None = None

    @property
    def capture_id(self) -> str:
        return self._capture_id

    @property
    def identity_retained(self) -> bool:
        return self._identity_retained

    @property
    def output_intent(self) -> ImageOutputIntent | None:
        return self._output_intent

    def __copy__(self) -> ImageAcquisitionPlan:
        return self

    def __deepcopy__(self, _memo: dict[int, Any]) -> ImageAcquisitionPlan:
        return self


class ImageProductionRecorder(TemperatureProductionRecorder):
    """Reuse publication only; callers use acquire/bind/settle, never prepare.

    A binding records the actual admission generation and both destinations.
    Its writer is created lazily by the existing image worker; no physical
    writer ID is invented or borrowed from a newer global worker here.
    """
    _stream_name = 'image'
    _required_sink_count = 2
    _interval_exclusion = ('DISABLED', 'policy_skipped_interval')

    def __init__(self, root: Path, producer_id: str, *, after_sequence: int = 0, track_outputs: bool = False):
        super().__init__(root, producer_id, after_sequence=after_sequence)
        self._image_outputs = (ImageOutputPublisher(self._trace, self._append_lock, self._wake, self.scope_id)
                               if track_outputs else None)
        self._required_outputs = self._image_outputs
        self._output_evidence_complete = False if track_outputs else None
        self._image_owner = object()
        self._identity_detail_missing_count = 0

    def _acknowledge(self) -> None:
        super()._acknowledge()
        self._ledger.acknowledge_committed(self._trace.snapshot()['committed_segment_seq'])

    def _interval_exclusions_need_force(self) -> bool:
        if self._required_outputs is None:
            return True
        state = self.snapshot()
        trace = state['trace']
        # An accepted output that is still being prepared has no receipt to
        # confirm yet. Keep the normal deadline until a receipt is published,
        # a caller requests commit, or recovery/failed output requires urgency.
        in_progress = sum(counts['PENDING'] + counts['DATA_WRITTEN_EVIDENCE_PENDING']
                          for counts in state['current_state_counts'].values())
        outputs_need_force = not state['all_outputs_committed'] and (
            state['output_publisher_failed'] or not state['current_state_counts_reconciled']
            or not 0 < in_progress == state['expected_output_count'] - state['committed_output_count']
        )
        return (
            self._claimed is not None or self._start_token is None
            or self._start_token > trace['committed_segment_seq']
            or state['production_closed'] or state['pending_binding_count']
            # An unresolved acquisition does not yet require an output or a
            # rejection receipt. Its settlement wakes this owner again.
            or state['writer_failed']
            or outputs_need_force or state['pending_output_evidence_count']
            or trace['failure_count'] or trace['manual_recovery_required']
            or trace['current_storage_availability'] != 'available'
            or self._ledger.has_incompatible_ranges(*self._interval_exclusion)
        )

    def _drain_staged_dispositions(self) -> bool:
        for _ in range(TRACE_PENDING_SEGMENT_LIMIT):
            if not self._ledger.has_staged_ranges():
                return True
            if not self._trace.flush(force=True):
                return False
            self._acknowledge()
        return not self._ledger.has_staged_ranges()

    def _turn(self) -> bool:
        # Interval exclusions without outstanding outputs can share the normal
        # flush deadline. Each range keeps its exact segment token until durable.
        self._acknowledge()
        if self._image_outputs is not None and self._image_outputs.commit_requested():
            # Rollover/closeout may need the previous receipt immediately.
            # Only this trace owner performs the force flush, retaining its
            # usual retry, readback and durable acknowledgement contract.
            self._trace.flush(force=True)
            self._acknowledge()
        for _ in range(TRACE_SEGMENT_RECORD_LIMIT):
            if self._interval_exclusions_need_force():
                return super()._turn() if self._drain_staged_dispositions() else False
            claim = self._ledger.claim_matching_range(*self._interval_exclusion)
            if claim is None:
                break
            token = self._append_disposition_range(claim)
            if token is None:
                # Retain the same immutable claim for the immediate retry path.
                self._claimed = claim
                return super()._turn() if self._drain_staged_dispositions() else False
            self._ledger.stage_range(claim, token)
        if self._interval_exclusions_need_force():
            return super()._turn() if self._drain_staged_dispositions() else False
        if self._ledger.has_staged_ranges():
            self._trace.flush()
            self._acknowledge()
            return False
        return super()._turn()

    def acquire(self, sequence: int, capture_id: str, *, captured_at: float,
                image_bytes_count: int) -> ImageAcquisitionPlan:
        ProductionAdmissionLedger._validate_counter(sequence)
        ProductionAdmissionLedger._validate_counter(image_bytes_count)
        if (not isinstance(capture_id, str)
                or re.fullmatch(r'spotimg_\d{8}T\d{12}Z_[a-f0-9]{32}', capture_id) is None
                or not math.isfinite(captured_at)):
            raise ValueError('Original acquisition identity and finite capture time are required')
        with self._state_lock:
            if self._raw_closed or sequence != self._last_produced + 1:
                raise ValueError('Production is closed or its next sequence does not match')
            self._last_produced = sequence
            # Zero is the trace anchor, not an assigned data generation. Actual
            # data generations are kept in the immutable binding record.
            ticket = self._ledger.begin(sequence, 0)
            token = None
            if self._started and not self._writer_failed:
                with self._append_lock:
                    token = self._trace.append({
                        'kind': 'image_acquisition', 'scope_id': self.scope_id,
                        'producer_seq': sequence, 'capture_id': capture_id,
                        'captured_at': captured_at, 'image_bytes_count': image_bytes_count,
                    })
            if token is None:
                self._identity_detail_missing_count += 1
            plan = ImageAcquisitionPlan(self._image_owner, ticket, capture_id, token is not None)
        self._wake.set()
        return plan

    def _validate_plan_locked(self, plan: ImageAcquisitionPlan) -> None:
        if (not isinstance(plan, ImageAcquisitionPlan) or plan._owner is not self._image_owner
                or plan._ticket._resolved):
            raise ValueError('Only an unresolved original acquisition may change')

    def bind(self, plan: ImageAcquisitionPlan, config_generation: int,
             destinations: tuple[tuple[str, str], ...], *,
             settings_identity: dict[str, Any] | None = None) -> tuple[str, str] | None:
        ProductionAdmissionLedger._validate_counter(config_generation)
        if (config_generation == 0 or len(destinations) != 2
                or {item[0] for item in destinations} != {'image_fact', 'image_jpeg'}
                or any(not isinstance(key, str) or not key for _, key in destinations)):
            raise ValueError('An assigned generation and both original destinations are required')
        if settings_identity is not None and (image_persistence_identity_digest(settings_identity) is None
                or settings_identity['capture_id'] != plan.capture_id
                or settings_identity['config_generation'] != config_generation):
            raise ValueError('Image settings do not belong to the original acquisition')
        binding = ImageAdmissionBinding(config_generation, tuple((sink, key) for sink, key in destinations))
        with self._state_lock:
            self._validate_plan_locked(plan)
            if plan._binding is not None:
                raise ValueError('An acquisition binding cannot be replaced')
            if self._writer_failed or not self._started or self._start_token is None:
                return 'REJECTED_UNAVAILABLE', 'image_trace_writer_unavailable'
            if not plan.identity_retained:
                return 'REJECTED_LIMIT', 'image_acquisition_trace_capacity'
            with self._append_lock:
                state = self._trace.snapshot()
                if state['manual_recovery_required'] or state['current_storage_availability'] == 'blocked':
                    return 'REJECTED_UNAVAILABLE', 'image_trace_unavailable'
                token = self._trace.append({
                    'kind': 'image_admission_binding', 'scope_id': self.scope_id,
                    'producer_seq': plan._ticket.sequence, 'capture_id': plan.capture_id,
                    'config_generation': binding.config_generation,
                    'destinations': binding.destinations, 'required_sinks': ['image_fact', 'image_jpeg'],
                    **({'image_settings_identity': settings_identity} if settings_identity is not None else {}),
                })
                if token is None:
                    return 'REJECTED_LIMIT', 'image_binding_trace_capacity'
            plan._binding = binding
            if self._image_outputs is not None:
                plan._output_intent = self._image_outputs.intent(
                    plan.capture_id, binding.config_generation, binding.destinations)
        self._wake.set()
        return None

    def settle(self, plan: ImageAcquisitionPlan, status: str, reason: str | None,
               *, capture_id: str | None = None) -> None:
        with self._state_lock:
            self._validate_plan_locked(plan)
            if capture_id is not None and capture_id != plan.capture_id:
                raise ValueError('A terminal result belongs to another acquisition ID')
            if status == 'ACCEPTED' and (not plan.identity_retained or plan._binding is None):
                raise ValueError('Data acceptance needs retained identity and original binding')
            self._ledger.resolve(plan._ticket, status, reason)
        self._wake.set()

    def snapshot(self) -> dict[str, Any]:
        state = super().snapshot()
        with self._state_lock:
            state['identity_detail_missing_count'] = self._identity_detail_missing_count
        state['details_incomplete'] |= state['identity_detail_missing_count'] != 0
        state['range_generation_scope'] = 'image_acquisition_trace_anchor'
        return state
