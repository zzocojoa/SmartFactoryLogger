"""Original required-output capabilities using the run's one trace writer.

Only compact identities/digests survive data release. A segment receipt is
valid in this publisher's namespace; multiple outputs may share its token.
The existing publisher thread performs I/O and calls acknowledge().
"""
from __future__ import annotations

from collections import deque
from pathlib import Path
import threading
from typing import Any

from backend.FacilityData.persistence_outcomes import CURRENT_OUTPUT_STATES, CURRENT_STATE_CONTRACT
from backend.FacilityData.persistence_trace import (
    PersistenceTraceWriter, TRACE_PENDING_SEGMENT_LIMIT, TRACE_SEGMENT_RECORD_LIMIT,
)


class TemperatureOutputIntent:
    """One-shot scalar capability; copies cannot create another admission."""
    __slots__ = ('_publisher', 'key', 'binding', '_claimed', '_source', '_state',
                 '_record', '_published', '_acknowledged', '_recovery')

    def __init__(self, publisher: TemperatureOutputPublisher, key: str,
                 binding: tuple[str, int, str]) -> None:
        self._publisher, self.key, self.binding = publisher, key, binding
        self._claimed = self._published = self._acknowledged = False
        self._source: TemperatureOutputSource | None = None
        self._state: str | None = None
        self._record: dict[str, Any] | None = None
        self._recovery = False

    def __copy__(self):
        return self

    def __deepcopy__(self, _memo):
        return self

    def claim(self, key: str, binding: tuple[str, int, str]) -> None:
        with self._publisher._lock:
            if self._claimed or key != self.key or binding != self.binding:
                raise ValueError('Output intent does not match its original admission')
            self._claimed = True

    def open_source(self) -> TemperatureOutputSource:
        return self._publisher.open_source(self.binding)

    def spool_context(self, source_digest: bytes) -> dict[str, Any]:
        return {'contract': 'TEMPERATURE_OUTPUT_SPOOL_V1', 'scope_id': self._publisher.scope_id,
                'owner_instance_id': self.binding[0], 'config_generation': self.binding[1],
                'fact_path': self.binding[2], 'observation_key': self.key,
                'source_payload_hash': source_digest.hex()}


class TemperatureOutputSource:
    """A real native file owner's lifetime and six mutually exclusive counts."""
    def __init__(self, publisher: TemperatureOutputPublisher, binding: tuple[str, int, str]) -> None:
        self._publisher, self.binding = publisher, binding
        self._closed = False
        self._expected = self._evidence_pending = 0
        self._counts = dict.fromkeys(CURRENT_OUTPUT_STATES, 0)

    def __copy__(self):
        return self

    def __deepcopy__(self, _memo):
        return self

    def validate(self, intent: TemperatureOutputIntent) -> None:
        with self._publisher._lock:
            if (intent._publisher is not self._publisher or intent.binding != self.binding
                    or not intent._claimed or intent._source is not None
                    or self._publisher._sealed or self._publisher._failed):
                raise ValueError('Output source cannot adopt another owner or repeated capability')

    def accept(self, intent: TemperatureOutputIntent) -> None:
        with self._publisher._lock:
            self.validate(intent)
            intent._source, intent._state = self, 'PENDING'
            self._counts['PENDING'] += 1
            self._expected += 1
            self._publisher._expected += 1

    def finish_data(self, intent: TemperatureOutputIntent, state: str, source_digest: bytes | None,
                    output_digest: bytes | None, file_identity: tuple[int, int, int, int] | None) -> None:
        target = {'DATA_WRITTEN': 'DATA_WRITTEN_EVIDENCE_PENDING',
                  'ALREADY_COMMITTED': 'DATA_WRITTEN_EVIDENCE_PENDING',
                  'RECOVERY_PENDING': 'RECOVERY_PENDING', 'UNCERTAIN': 'UNCERTAIN'}.get(state, 'FAILED')
        if target == 'DATA_WRITTEN_EVIDENCE_PENDING' and (not source_digest or not output_digest or file_identity is None):
            target = 'UNCERTAIN'
        with self._publisher._lock:
            previous = intent._state
            allowed = previous in ('RECOVERY_PENDING', 'UNCERTAIN') if intent._recovery else previous == 'PENDING'
            if intent._source is not self or not allowed or intent._record is not None:
                raise ValueError('Data result lost its original pending output')
            assert previous is not None
            if self._counts[previous] <= 0:
                raise ValueError('Recovery cannot borrow another current-state count')
            self._counts[previous] -= 1
            self._counts[target] += 1
            intent._state = target
            intent._record = {
                'kind': 'temperature_output_result', 'scope_id': self._publisher.scope_id,
                'observation_key': intent.key, 'owner_instance_id': self.binding[0],
                'config_generation': self.binding[1], 'fact_path': self.binding[2],
                'sink_id': 'temperature_fact', 'data_result': state, 'state': target,
                'recovery': intent._recovery,
                'source_payload_hash': source_digest.hex() if source_digest is not None else None,
                'output_payload_hash': output_digest.hex() if output_digest is not None else None,
                'file_identity': list(file_identity) if file_identity is not None else None,
            }

    def recovery_intent(self, metadata: dict[str, Any]) -> tuple[TemperatureOutputIntent, bytes]:
        with self._publisher._lock:
            if (metadata.get('contract') != 'TEMPERATURE_OUTPUT_SPOOL_V1'
                    or metadata.get('scope_id') != self._publisher.scope_id
                    or (metadata.get('owner_instance_id'), metadata.get('config_generation'),
                        metadata.get('fact_path')) != self.binding
                    or metadata.get('state') not in ('RECOVERY_PENDING', 'UNCERTAIN')
                    or not isinstance(metadata.get('config_generation'), int)
                    or isinstance(metadata.get('config_generation'), bool)
                    or not isinstance(metadata.get('observation_key'), str)
                    or not isinstance(metadata.get('source_payload_hash'), str)):
                raise ValueError('Spool output belongs to another original owner/run')
            digest = bytes.fromhex(metadata['source_payload_hash'])
            if (len(digest) != 32 or len(metadata['source_payload_hash']) != 64
                    or digest.hex() != metadata['source_payload_hash']):
                raise ValueError('Spool source hash is not the original SHA256')
            intent = TemperatureOutputIntent(self._publisher, metadata['observation_key'], self.binding)
            intent._claimed = intent._recovery = True
            intent._source, intent._state = self, metadata['state']
            return intent, digest

    def publish(self, intent: TemperatureOutputIntent) -> bool:
        return self._publisher.publish(intent)

    def close(self) -> None:
        with self._publisher._lock:
            if not self._closed:
                self._closed = True
                self._publisher._open_sources -= 1
        self._publisher._wake.set()

    def snapshot(self) -> dict[str, Any]:
        with self._publisher._lock:
            counts = dict(self._counts)
            expected, pending = self._expected, self._evidence_pending
        trace = self._publisher._trace.snapshot()
        return {'current_state_contract': CURRENT_STATE_CONTRACT,
                'expected_output_count': expected,
                'current_state_counts': {'temperature_fact': counts},
                'current_state_counts_reconciled': sum(counts.values()) == expected,
                'pending_evidence_count': pending,
                'historical_trace_failure_count': trace['failure_count'],
                'outputs_resolved': counts['COMMITTED'] == expected and not pending,
                'outputs_drained': counts['COMMITTED'] == expected and not pending and not trace['failure_count']}


class TemperatureOutputPublisher:
    """Bounded acknowledgement metadata; trace bytes use the original budget."""
    def __init__(self, trace: PersistenceTraceWriter, append_lock: threading.Lock,
                 wake: threading.Event, scope_id: str) -> None:
        self._trace, self._append_lock, self._wake, self.scope_id = trace, append_lock, wake, scope_id
        self._lock = threading.RLock()
        self._acks: deque[tuple[int, TemperatureOutputIntent]] = deque()
        self._open_sources = self._expected = self._reported = self._committed = 0
        self._sealed = self._failed = False

    def intent(self, key: str, owner: str, generation: int, path: Path) -> TemperatureOutputIntent:
        return TemperatureOutputIntent(self, key, (owner, generation, str(path)))

    def open_source(self, binding: tuple[str, int, str]) -> TemperatureOutputSource:
        with self._lock:
            if self._sealed or self._failed:
                raise RuntimeError('Output publisher is already terminal')
            source = TemperatureOutputSource(self, binding)
            self._open_sources += 1
            return source

    def publish(self, intent: TemperatureOutputIntent) -> bool:
        with self._append_lock, self._lock:
            if intent._publisher is not self or intent._source is None:
                raise ValueError('Publication must own the matching data result')
            if intent._published:
                return True
            if intent._record is None:
                raise ValueError('Publication must own the matching data result')
            if self._sealed or self._failed or len(self._acks) >= TRACE_PENDING_SEGMENT_LIMIT * TRACE_SEGMENT_RECORD_LIMIT:
                return False
            token = self._trace.append(intent._record)
            if token is None:
                self._wake.set()
                return False
            intent._published = True
            intent._source._evidence_pending += 1
            if not intent._recovery:
                self._reported += 1
            self._acks.append((token, intent))
        self._wake.set()
        return True

    def acknowledge(self) -> None:
        committed = self._trace.snapshot()['committed_segment_seq']
        with self._lock:
            while self._acks and self._acks[0][0] <= committed:
                _, intent = self._acks.popleft()
                source = intent._source
                if source is None or intent._acknowledged:
                    raise RuntimeError('Output evidence capability was consumed twice')
                if intent._state == 'DATA_WRITTEN_EVIDENCE_PENDING':
                    source._counts[intent._state] -= 1
                    source._counts['COMMITTED'] += 1
                    intent._state = 'COMMITTED'
                    self._committed += 1
                source._evidence_pending -= 1
                intent._acknowledged = True
                intent._record = None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {'expected_output_count': self._expected, 'reported_output_count': self._reported,
                    'committed_output_count': self._committed, 'open_output_source_count': self._open_sources,
                    'pending_output_evidence_count': len(self._acks), 'output_publisher_failed': self._failed,
                    'output_sources_settled': not self._open_sources and not self._acks,
                    'all_outputs_committed': self._expected == self._reported == self._committed and not self._failed}

    def seal(self) -> None:
        with self._lock:
            self._sealed = True

    def fail(self) -> None:
        with self._lock:
            self._failed = True
