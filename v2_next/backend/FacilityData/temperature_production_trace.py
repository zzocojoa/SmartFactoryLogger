"""One bounded evidence publisher for an independently numbered temperature run.

Production is noted before HTTP; a data admission needs a retained producer
record and its selected owner's immutable binding. Only the publisher performs
file I/O. Its completion proves admission evidence, never successful data storage.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import threading
import time
from typing import Any, Mapping, Protocol
from uuid import uuid4

from backend.FacilityData.persistence_identity import temperature_persistence_identity
from backend.FacilityData.persistence_pressure import StoragePressureSample
from backend.FacilityData.persistence_trace import (
    AdmissionRejectionRange, create_persistence_trace_writer,
    TRACE_FLUSH_INTERVAL_SEC, TRACE_SEGMENT_RECORD_LIMIT,
)
from backend.FacilityData.spot_observation_queue import FactAdmissionBinding, FactAdmissionResult
from backend.FacilityData.temperature_production import ProductionAdmissionLedger, ProductionAdmissionTicket
from backend.FacilityData.temperature_output_evidence import TemperatureOutputIntent, TemperatureOutputPublisher


class _RequiredOutputPublisher(Protocol):
    def snapshot(self) -> dict[str, Any]: ...
    def acknowledge(self) -> None: ...
    def seal(self) -> None: ...
    def fail(self) -> None: ...


@dataclass(frozen=True)
class TemperatureAdmissionPlan:
    ticket: ProductionAdmissionTicket
    binding: FactAdmissionBinding | None
    result: FactAdmissionResult | None
    output_intent: TemperatureOutputIntent | None = None


class TemperatureProductionRecorder:
    # Image evidence reuses the same bounded publication/claim/close protocol;
    # acquisition and binding semantics remain in its separate subclass.
    _stream_name = 'temperature'
    _required_sink_count = 1

    def __init__(self, root: Path, producer_id: str, *, after_sequence: int = 0, track_outputs: bool = False):
        self._ledger = ProductionAdmissionLedger(producer_id, after_sequence=after_sequence)
        self.producer_id = producer_id
        self.scope_id = uuid4().hex
        self.trace_root = root / '.sfl_trace' / self._stream_name / self.scope_id
        # This generation identifies the fixed run trace anchor, not the data
        # destination generation captured separately for each production ID.
        self._trace = create_persistence_trace_writer(self.trace_root, producer_id, stream=self._stream_name,
                                                     config_generation=0, application_scope=True)
        self.trace_root = self._trace.root
        self._state_lock = threading.Lock()
        self._append_lock = threading.Lock()
        self._wake = threading.Event()
        self._finished = threading.Event()
        self._after_sequence = after_sequence
        self._last_produced = after_sequence
        self._raw_closed = False
        self._started = False
        self._writer_failed = False
        self._evidence_complete = False
        self._terminal_evidence_committed = False
        self._thread: threading.Thread | None = None
        self._start_token: int | None = None
        self._stop_token: int | None = None
        self._summary_token: int | None = None
        self._claimed: AdmissionRejectionRange | None = None
        self._claim_token: int | None = None
        self._outputs = (TemperatureOutputPublisher(self._trace, self._append_lock, self._wake, self.scope_id)
                         if track_outputs else None)
        # Temperature's typed capability factory remains separate. Shared
        # publication/close only needs this small interface; an image recorder
        # selects its own two-sink publisher before starting the same thread.
        self._required_outputs: _RequiredOutputPublisher | None = self._outputs
        self._output_evidence_complete: bool | None = False if track_outputs else None

    def start(self) -> bool:
        with self._state_lock:
            if self._started:
                return not self._writer_failed
            self._started = True
            self._thread = threading.Thread(target=self._run, name=f'SPOT-{self._stream_name.title()}Trace', daemon=True)
            thread = self._thread
        try:
            # A small bounded append, not a file open. Register before starting
            # the thread so startup failure cannot orphan a second publisher.
            with self._append_lock:
                self._start_token = self._trace.append(self._start_record())
            thread.start()
        except Exception:
            with self._state_lock:
                self._writer_failed = True
            self._finished.set()
            return False
        return True

    def note_produced(self, sequence: int) -> None:
        ProductionAdmissionLedger._validate_counter(sequence)
        with self._state_lock:
            if self._raw_closed or sequence != self._last_produced + 1:
                raise ValueError('Production is closed or its next sequence does not match')
            self._last_produced = sequence
        self._wake.set()

    def prepare(self, sequence: int, binding: FactAdmissionBinding | None,
                identity: Mapping[str, Any], *, forced_result: FactAdmissionResult | None = None
                ) -> TemperatureAdmissionPlan:
        key = f'{self.producer_id}:{sequence}'
        if forced_result is not None and (forced_result.accepted or forced_result.observation_key != key):
            raise ValueError('A forced result must reject this exact production ID')
        generation = binding.config_generation if binding is not None else None
        if generation is not None and (isinstance(generation, bool) or generation <= 0):
            raise ValueError('An assigned owner generation must be positive')
        settings_identity = temperature_persistence_identity(identity) if binding is not None else None
        with self._state_lock:
            if sequence > self._last_produced:
                raise ValueError('A disposition cannot invent production')
            ticket = self._ledger.begin(sequence, generation or 0)
            if self._raw_closed and sequence == self._last_produced:
                self._ledger.freeze()
            writer_failed = self._writer_failed or not self._started
        result = forced_result
        if result is None and binding is None:
            result = FactAdmissionResult('DISABLED', 'capture_disabled', key)
        if result is None:
            with self._append_lock:
                state = self._trace.snapshot()
                if writer_failed or self._start_token is None:
                    result = FactAdmissionResult('REJECTED_UNAVAILABLE', 'temperature_trace_writer_unavailable', key)
                elif state['manual_recovery_required'] or state['current_storage_availability'] == 'blocked':
                    result = FactAdmissionResult('REJECTED_UNAVAILABLE', 'temperature_trace_unavailable', key)
                elif binding is None or not binding.owner_instance_id or generation is None or binding.destination_path is None:
                    result = FactAdmissionResult('REJECTED_UNAVAILABLE', 'temperature_binding_unavailable', key)
                else:
                    token = self._trace.append({
                        'kind': 'temperature_production', 'scope_id': self.scope_id,
                        'producer_seq': sequence, 'observation_key': key,
                        'owner_instance_id': binding.owner_instance_id,
                        'config_generation': generation, 'fact_path': str(binding.destination_path),
                        'required_sinks': ['temperature_fact'],
                        **({'temperature_settings_identity': settings_identity} if settings_identity is not None else {}),
                        **{name: identity.get(name) for name in (
                            'spot_observation_seq', 'spot_raw_payload_hash', 'spot_config_fingerprint_sha256')},
                    })
                    if token is None:
                        result = FactAdmissionResult('REJECTED_LIMIT', 'temperature_trace_capacity', key)
        output_intent = None
        if result is None and self._outputs is not None:
            assert binding is not None and binding.owner_instance_id is not None
            assert generation is not None and binding.destination_path is not None
            output_intent = self._outputs.intent(key, binding.owner_instance_id, generation, binding.destination_path)
        plan = TemperatureAdmissionPlan(ticket, binding, result, output_intent)
        if result is not None:
            self.resolve(plan, result)
        self._wake.set()
        return plan

    def resolve(self, plan: TemperatureAdmissionPlan, result: FactAdmissionResult) -> None:
        if result.observation_key != f'{self.producer_id}:{plan.ticket.sequence}':
            raise ValueError('Admission callback belongs to another production ID')
        self._ledger.resolve(plan.ticket, result.status, result.reason)
        self._wake.set()

    def resolve_unbound(self, sequence: int, *, cancelled: bool) -> None:
        """Do not revoke a binding or a callback already owned by admission."""
        with self._state_lock:
            last_bound = self._ledger.snapshot()['last_producer_seq']
        if sequence <= last_bound:
            return
        result = FactAdmissionResult(
            'DISABLED' if cancelled else 'INVALID',
            'poll_cancelled_before_observation' if cancelled else 'poll_exited_before_binding',
            f'{self.producer_id}:{sequence}')
        self.prepare(sequence, None, {}, forced_result=result)

    def freeze(self) -> None:
        with self._state_lock:
            self._raw_closed = True
            if self._ledger.snapshot()['last_producer_seq'] == self._last_produced:
                self._ledger.freeze()
        self._wake.set()

    def close(self, timeout_sec: float) -> bool:
        self.freeze()
        thread = self._thread
        if thread is not None and thread.ident is not None and thread is not threading.current_thread():
            thread.join(max(0.0, timeout_sec))
        state = self.snapshot()
        return (state['evidence_complete'] and state['released']
                and (self._required_outputs is None or (state['output_evidence_complete'] and not state['trace']['failure_count'])))

    def snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            state = self._ledger.snapshot()
            unbound = self._last_produced - state['last_producer_seq']
            state.update(produced_count=self._last_produced-self._after_sequence,
                         first_producer_seq=self._after_sequence+1 if self._last_produced > self._after_sequence else None,
                         last_producer_seq=self._last_produced, pending_binding_count=unbound,
                         production_closed=self._raw_closed, writer_failed=self._writer_failed,
                         evidence_complete=self._evidence_complete,
                         terminal_evidence_committed=self._terminal_evidence_committed,
                         scope_id=self.scope_id, trace_root=str(self.trace_root))
        trace = self._trace.snapshot()
        if self._required_outputs is not None:
            state.update(self._required_outputs.snapshot())
        state['output_tracking_enabled'] = self._required_outputs is not None
        state['output_evidence_complete'] = self._output_evidence_complete
        state['unaccounted_count'] = state['produced_count'] - state['accounted_count']
        state['details_incomplete'] |= unbound != 0
        state['writer_alive'] = self._thread is not None and self._thread.is_alive()
        state['released'] = (self._finished.is_set() and not state['writer_alive']
                             and not unbound and not state['pending_disposition_count']
                             and not state['pending_outcome_count'] and not trace['pending_bytes']
                             and not trace['unresolved_access_handle_count']
                             and (self._required_outputs is None or state['output_sources_settled']))
        state['trace'] = trace
        state['trace_generation_scope'] = f'{self._stream_name}_run_trace_anchor'
        state['data_integrity_status'] = 'NOT_EVALUATED'
        return state

    def storage_pressure_sample(self) -> StoragePressureSample:
        return replace(self._trace.storage_pressure_sample(
            enabled=not self.snapshot()['released'],
            writer_alive=self._thread is not None and self._thread.is_alive()), sink_id=f'{self._stream_name}_trace')

    def _start_record(self) -> dict[str, Any]:
        return {'kind': f'{self._stream_name}_producer_start', 'scope_id': self.scope_id,
                'after_producer_seq': self._after_sequence}

    def _acknowledge(self) -> None:
        if self._required_outputs is not None:
            self._required_outputs.acknowledge()
        if (self._claim_token is not None
                and self._trace.snapshot()['committed_segment_seq'] >= self._claim_token):
            assert self._claimed is not None
            self._ledger.acknowledge_range(self._claimed)
            self._claim_token = None
            self._claimed = None

    def _append_disposition_range(self, item: AdmissionRejectionRange) -> int | None:
        with self._append_lock:
            return self._trace.append({
                'kind': f'{self._stream_name}_disposition_range', 'scope_id': self.scope_id,
                'first_producer_seq': item.first_sequence, 'last_producer_seq': item.last_sequence,
                'status': item.status, 'reason': item.reason,
                'config_generation': item.config_generation or None,
            })

    def _turn(self) -> bool:
        for _ in range(TRACE_SEGMENT_RECORD_LIMIT):
            self._acknowledge()
            if self._start_token is None:
                with self._append_lock:
                    self._start_token = self._trace.append(self._start_record())
                if self._start_token is None:
                    self._trace.flush(force=True)
                    return False
            if self._claimed is None:
                self._claimed = self._ledger.claim_range()
            if self._claimed is not None:
                if self._claim_token is None:
                    self._claim_token = self._append_disposition_range(self._claimed)
                # Flush existing capacity even when append failed. The same
                # claim stays owned until this writer commits its exact token.
                self._trace.flush(force=True)
                if self._claim_token is None:
                    return False
                self._acknowledge()
                if self._claimed is not None:
                    return False
                continue
            state = self.snapshot()
            closing = (state['production_closed'] and not state['pending_binding_count']
                       and state['all_dispositions_resolved'] and not state['pending_outcome_count']
                       and (self._required_outputs is None or state['output_sources_settled']))
            self._trace.flush(force=closing)
            if closing and not self._trace.snapshot()['pending_segments']:
                with self._append_lock:
                    if self._stop_token is None:
                        self._stop_token = self._trace.append({
                            'kind': f'{self._stream_name}_producer_stop', 'scope_id': self.scope_id,
                            'final_producer_seq': state['last_producer_seq']})
                    if self._stop_token is not None and self._summary_token is None:
                        summary_state = {key: value for key, value in state.items()
                            if key not in {'trace', 'writer_alive', 'released', 'evidence_complete',
                                           'terminal_evidence_committed'}}
                        if self._required_outputs is not None:
                            # The output records are already durable here.
                            # Do not persist the runtime's pre-terminal false
                            # flag. Historical failures still block clean stop.
                            summary_state['output_evidence_complete'] = (state['all_outputs_committed']
                                and state['expected_output_count'] == self._required_sink_count * state['accepted_count']
                                and not self._trace.snapshot()['incomplete'])
                        self._summary_token = self._trace.append({
                            'kind': f'{self._stream_name}_producer_summary', 'scope_id': self.scope_id,
                            **summary_state,
                        })
                self._trace.flush(force=True)
                trace = self._trace.snapshot()
                if self._summary_token is not None and trace['committed_segment_seq'] >= self._summary_token:
                    if not self._trace.seal():
                        if self._required_outputs is not None:
                            self._required_outputs.fail()
                        with self._state_lock:
                            self._writer_failed = True
                        return True
                    with self._state_lock:
                        self._terminal_evidence_committed = True
                        self._evidence_complete = not state['details_incomplete'] and not trace['incomplete']
                        if self._required_outputs is not None:
                            outputs = self._required_outputs.snapshot()
                            self._output_evidence_complete = (outputs['all_outputs_committed']
                                and outputs['expected_output_count'] == self._required_sink_count * state['accepted_count']
                                and not trace['incomplete'])
                            self._required_outputs.seal()
                    return True
            self._trace.probe_storage()
            return False
        return False

    def _run(self) -> None:
        try:
            while True:
                # Producers publish state before set(). Clearing before work
                # makes a concurrent notification survive until the next wait.
                self._wake.clear()
                if self._turn():
                    return
                state = self._trace.snapshot()
                now = time.monotonic()
                due = [state[key] for key in ('next_retry_monotonic', 'next_flush_monotonic', 'next_probe_monotonic')
                       if state[key] is not None and state[key] > now]
                delay = min([TRACE_FLUSH_INTERVAL_SEC, *(value-now for value in due)])
                self._wake.wait(delay)
        except Exception:
            if self._required_outputs is not None:
                self._required_outputs.fail()
            with self._state_lock:
                self._writer_failed = True
        finally:
            released = False
            try:
                released = self._trace.release_resources()
            finally:
                if not released:
                    with self._state_lock:
                        self._writer_failed = True
                        self._evidence_complete = False
                        if self._required_outputs is not None:
                            self._output_evidence_complete = False
                self._finished.set()
