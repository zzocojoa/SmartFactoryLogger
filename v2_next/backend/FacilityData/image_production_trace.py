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

    def __init__(self, root: Path, producer_id: str, *, after_sequence: int = 0, track_outputs: bool = False):
        super().__init__(root, producer_id, after_sequence=after_sequence)
        self._image_outputs = (ImageOutputPublisher(self._trace, self._append_lock, self._wake, self.scope_id)
                               if track_outputs else None)
        self._required_outputs = self._image_outputs
        self._output_evidence_complete = False if track_outputs else None
        self._image_owner = object()
        self._identity_detail_missing_count = 0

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
