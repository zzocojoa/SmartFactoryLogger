"""Compact two-sink image outcomes on the original bounded trace writer.

No JPEG/snapshot bodies or per-ID history map are retained. A native attempt
owns its untransferred result; the existing trace publisher owns transferred
receipts. Each sink's revision prevents an old successful ACK from committing
a newer uncertain result. Native driver/lifecycle integration is separate.
"""
from __future__ import annotations

from collections import deque
import threading
import time
from typing import Any, Callable

from backend.FacilityData.persistence_outcomes import CURRENT_OUTPUT_STATES, CURRENT_STATE_CONTRACT
from backend.FacilityData.persistence_trace import (
    PersistenceTraceWriter, TRACE_PENDING_SEGMENT_LIMIT, TRACE_SEGMENT_RECORD_LIMIT,
)


IMAGE_OUTPUT_SINKS = ('image_fact', 'image_jpeg')


def _binding(generation: int, destinations: tuple[tuple[str, str], ...]) -> tuple[int, tuple[tuple[str, str], ...]]:
    if (not isinstance(generation, int) or isinstance(generation, bool) or generation <= 0
            or len(destinations) != 2 or {sink for sink, _ in destinations} != set(IMAGE_OUTPUT_SINKS)
            or any(not isinstance(path, str) or not path for _, path in destinations)):
        raise ValueError('Both original image destinations and assigned generation are required')
    return generation, tuple(sorted(destinations))


class ImageOutputIntent:
    """Original acquisition capability; an ordinary copy is not a new capture."""
    __slots__ = ('_publisher', 'capture_id', 'binding', '_claimed', '_accepted',
                 '_states', '_versions', '_fingerprints', '_details', '_reported',
                 '_source_hash', '_attempt_active', '_pending_result')

    def __init__(self, publisher: ImageOutputPublisher, capture_id: str,
                 binding: tuple[int, tuple[tuple[str, str], ...]]) -> None:
        self._publisher, self.capture_id, self.binding = publisher, capture_id, binding
        self._claimed = self._accepted = self._attempt_active = False
        self._states = dict.fromkeys(IMAGE_OUTPUT_SINKS, 'PENDING')
        self._versions = dict.fromkeys(IMAGE_OUTPUT_SINKS, 0)
        self._fingerprints: dict[str, tuple[Any, ...]] = {}
        self._details: dict[str, dict[str, Any]] = {}
        self._reported: set[str] = set()
        self._source_hash: bytes | None = None
        self._pending_result: ImageOutputResult | None = None

    def __copy__(self):
        return self

    def __deepcopy__(self, _memo):
        return self

    def claim(self, capture_id: str, generation: int, destinations: tuple[tuple[str, str], ...]) -> None:
        with self._publisher._lock:
            if (self._claimed or capture_id != self.capture_id
                    or _binding(generation, destinations) != self.binding
                    or self._publisher._sealed or self._publisher._failed):
                raise ValueError('Image output does not match its original acquisition')
            self._claimed = True


class ImageOutputSource:
    """One observed native-worker interval, distinct from a capture's lifetime."""
    def __init__(self, publisher: ImageOutputPublisher) -> None:
        self._publisher, self._closed = publisher, False

    def __copy__(self):
        return self

    def __deepcopy__(self, _memo):
        return self

    def close(self) -> None:
        with self._publisher._lock:
            if not self._closed:
                self._closed = True
                self._publisher._open_sources -= 1
        self._publisher._wake.set()


class ImageOutputResult:
    """A frozen compact attempt result; it contains no original data bodies."""
    __slots__ = ('_intent', '_record', '_versions', '_states', '_published', '_acknowledged')

    def __init__(self, intent: ImageOutputIntent, record: dict[str, Any]) -> None:
        self._intent = intent
        self._record: dict[str, Any] | None = record
        self._versions, self._states = dict(intent._versions), dict(intent._states)
        self._published = self._acknowledged = False

    def __copy__(self):
        return self

    def __deepcopy__(self, _memo):
        return self


class ImageOutputAttempt:
    """JPEG/fact phases before one metadata ownership transfer."""
    def __init__(self, intent: ImageOutputIntent) -> None:
        self._intent, self._finished = intent, False

    def __copy__(self):
        return self

    def __deepcopy__(self, _memo):
        return self

    def data(self, sink: str, result: str, output_digest: bytes | None = None,
             file_identity: tuple[int, int, int, int] | None = None) -> None:
        target = {'DATA_WRITTEN': 'DATA_WRITTEN_EVIDENCE_PENDING',
                  'ALREADY_COMMITTED': 'DATA_WRITTEN_EVIDENCE_PENDING',
                  'RECOVERY_PENDING': 'RECOVERY_PENDING', 'UNCERTAIN': 'UNCERTAIN',
                  'FAILED': 'FAILED'}.get(result)
        if sink not in IMAGE_OUTPUT_SINKS or target is None:
            raise ValueError('Unknown original image sink or data result')
        if output_digest is not None and (not isinstance(output_digest, bytes) or len(output_digest) != 32):
            raise ValueError('Output digest must be the original SHA256')
        if file_identity is not None and (not isinstance(file_identity, tuple) or len(file_identity) != 4
                or any(not isinstance(value, int) or isinstance(value, bool) for value in file_identity)):
            raise ValueError('Closed output identity is required')
        if target == 'DATA_WRITTEN_EVIDENCE_PENDING' and (output_digest is None or file_identity is None):
            raise ValueError('Successful data needs confirmed content and closed file identity')
        intent, publisher = self._intent, self._intent._publisher
        with publisher._lock:
            if self._finished or not intent._attempt_active:
                raise ValueError('Image attempt is already finished')
            fingerprint = target, output_digest, file_identity
            details = {'data_result': result,
                'output_payload_hash': output_digest.hex() if output_digest is not None else None,
                'file_identity': list(file_identity) if file_identity is not None else None}
            # Reconfirming the same closed JPEG does not erase its committed
            # receipt or count it twice when the separate fact is retried.
            if intent._fingerprints.get(sink) == fingerprint:
                intent._details[sink] = details
                return
            previous = intent._states[sink]
            if publisher._counts[sink][previous] <= 0:
                raise RuntimeError('Original image output state was lost')
            publisher._counts[sink][previous] -= 1
            publisher._counts[sink][target] += 1
            intent._states[sink] = target
            intent._versions[sink] += 1
            intent._fingerprints[sink] = fingerprint
            intent._details[sink] = details

    def finish(self, *, settings_digest: str | None = None) -> ImageOutputResult:
        intent, publisher = self._intent, self._intent._publisher
        with publisher._lock:
            if self._finished or not intent._attempt_active or intent._pending_result is not None:
                raise ValueError('Attempt result cannot be finished twice')
            assert intent._source_hash is not None
            record = {'kind': 'image_output_result', 'scope_id': publisher.scope_id,
                'capture_id': intent.capture_id, 'config_generation': intent.binding[0],
                'destinations': intent.binding[1], 'source_payload_hash': intent._source_hash.hex(),
                'outputs': {sink: {'state': intent._states[sink], 'revision': intent._versions[sink],
                    **intent._details.get(sink, {'data_result': 'PENDING', 'output_payload_hash': None,
                                                'file_identity': None})} for sink in IMAGE_OUTPUT_SINKS}}
            if settings_digest is not None:
                record['image_settings_identity_sha256'] = settings_digest
            result = ImageOutputResult(intent, record)
            intent._pending_result, intent._attempt_active = result, False
            self._finished = True
            return result


class ImageOutputPublisher:
    """Six exclusive counts per original sink and a bounded receipt FIFO."""
    def __init__(self, trace: PersistenceTraceWriter, append_lock: threading.Lock,
                 wake: threading.Event, scope_id: str) -> None:
        self._trace, self._append_lock, self._wake, self.scope_id = trace, append_lock, wake, scope_id
        self._lock = threading.RLock()
        self._commit_changed = threading.Condition(self._lock)
        self._commit_waiters = 0
        self._acks: deque[tuple[int, ImageOutputResult]] = deque()
        self._counts = {sink: dict.fromkeys(CURRENT_OUTPUT_STATES, 0) for sink in IMAGE_OUTPUT_SINKS}
        self._accepted = self._reported = self._open_sources = 0
        self._sealed = self._failed = False

    def intent(self, capture_id: str, generation: int,
               destinations: tuple[tuple[str, str], ...]) -> ImageOutputIntent:
        if not isinstance(capture_id, str) or not capture_id:
            raise ValueError('Original image acquisition identity is required')
        return ImageOutputIntent(self, capture_id, _binding(generation, destinations))

    def accept(self, intent: ImageOutputIntent, *, commit_admission: Callable[[], None] | None = None) -> None:
        """Serialize native queue publication with its two output obligations.

        The optional synchronous callback publishes one queue entry or raises
        before transfer (as Queue.put_nowait does). It must not call back into
        the publisher. It is never retained. A refused queue publication adds
        no accepted output, while fail/seal cannot split a successful transfer
        from its count update. Native driver integration is separate.
        """
        with self._lock:
            if (intent._publisher is not self or not intent._claimed or intent._accepted
                    or self._sealed or self._failed):
                raise ValueError('Only an original unaccepted image capability may be admitted')
            if commit_admission is not None:
                commit_admission()
            for sink in IMAGE_OUTPUT_SINKS:
                self._counts[sink]['PENDING'] += 1
            intent._accepted = True
            self._accepted += 1

    def open_source(self) -> ImageOutputSource:
        with self._lock:
            if self._sealed or self._failed:
                raise RuntimeError('Image output publisher is terminal')
            self._open_sources += 1
            return ImageOutputSource(self)

    def attempt(self, intent: ImageOutputIntent, source_digest: bytes) -> ImageOutputAttempt:
        with self._lock:
            if (intent._publisher is not self or not intent._accepted or intent._attempt_active
                    or intent._pending_result is not None or self._sealed or self._failed
                    or not isinstance(source_digest, bytes) or len(source_digest) != 32
                    or (intent._source_hash is not None and intent._source_hash != source_digest)):
                raise ValueError('Attempt lost its original image source or untransferred result')
            intent._source_hash, intent._attempt_active = source_digest, True
            return ImageOutputAttempt(intent)

    def publish(self, result: ImageOutputResult) -> bool:
        with self._append_lock, self._lock:
            intent = result._intent
            if intent._publisher is not self:
                raise ValueError('Image result belongs to another run')
            if result._published:
                return True
            if intent._pending_result is not result:
                raise ValueError('Only the original untransferred result may be published')
            if self._sealed or self._failed or len(self._acks) >= TRACE_PENDING_SEGMENT_LIMIT * TRACE_SEGMENT_RECORD_LIMIT:
                return False
            assert result._record is not None
            token = self._trace.append(result._record)
            if token is None:
                self._wake.set()
                return False
            self._reported += len(set(IMAGE_OUTPUT_SINKS) - intent._reported)
            intent._reported.update(IMAGE_OUTPUT_SINKS)
            result._published, intent._pending_result = True, None
            self._acks.append((token, result))
        self._wake.set()
        return True

    def acknowledge(self) -> None:
        committed = self._trace.snapshot()['committed_segment_seq']
        with self._lock:
            acknowledged = False
            while self._acks and self._acks[0][0] <= committed:
                _, result = self._acks.popleft()
                intent = result._intent
                if result._acknowledged:
                    raise RuntimeError('Image result was acknowledged twice')
                for sink in IMAGE_OUTPUT_SINKS:
                    if (intent._versions[sink] == result._versions[sink]
                            and intent._states[sink] == result._states[sink] == 'DATA_WRITTEN_EVIDENCE_PENDING'):
                        self._counts[sink]['DATA_WRITTEN_EVIDENCE_PENDING'] -= 1
                        self._counts[sink]['COMMITTED'] += 1
                        intent._states[sink] = 'COMMITTED'
                result._acknowledged, result._record = True, None
                acknowledged = True
            if acknowledged:
                self._commit_changed.notify_all()

    def commit_requested(self) -> bool:
        """An owner is waiting to hand off a physical image ledger part."""
        with self._lock:
            return self._commit_waiters > 0

    def wait_for_committed(self, result: ImageOutputResult, timeout_sec: float) -> None:
        """Wait outside the native/file locks for both original sink receipts."""
        deadline = time.monotonic() + timeout_sec
        with self._commit_changed:
            self._commit_waiters += 1
            try:
                while True:
                    intent = result._intent
                    if intent._publisher is not self or not result._published or self._failed:
                        raise RuntimeError('Image output evidence cannot be confirmed')
                    if result._acknowledged:
                        if (intent._versions == result._versions
                                and all(state == 'COMMITTED' for state in intent._states.values())):
                            return
                        raise RuntimeError('Image output evidence is unresolved')
                    if self._sealed:
                        raise RuntimeError('Image output publisher closed before acknowledgement')
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise RuntimeError('Image output evidence acknowledgement timed out')
                    self._wake.set()
                    self._commit_changed.wait(remaining)
            finally:
                self._commit_waiters -= 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counts = {sink: dict(values) for sink, values in self._counts.items()}
            expected, reported, sources, pending = 2*self._accepted, self._reported, self._open_sources, len(self._acks)
            failed, accepted = self._failed, self._accepted
        trace = self._trace.snapshot()
        committed = sum(values['COMMITTED'] for values in counts.values())
        all_committed = expected == reported == committed and not failed
        return {'current_state_contract': CURRENT_STATE_CONTRACT,
            'current_state_counts': counts, 'expected_output_count': expected,
            'expected_sink_output_counts': dict.fromkeys(IMAGE_OUTPUT_SINKS, accepted),
            'current_state_counts_reconciled': all(sum(values.values()) == accepted for values in counts.values()),
            'reported_output_count': reported, 'committed_output_count': committed,
            'pending_output_evidence_count': pending, 'open_output_source_count': sources,
            'output_sources_settled': not sources and not pending, 'output_publisher_failed': failed,
            'all_outputs_committed': all_committed, 'historical_trace_failure_count': trace['failure_count'],
            'outputs_drained': all_committed and not pending and not trace['failure_count']}

    def seal(self) -> None:
        with self._lock:
            self._sealed = True
            self._commit_changed.notify_all()

    def fail(self) -> None:
        with self._lock:
            self._failed = True
            self._commit_changed.notify_all()
