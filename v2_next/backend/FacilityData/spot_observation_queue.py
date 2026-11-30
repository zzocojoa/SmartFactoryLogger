"""Bounded persistence owner. Producers only serialize and enqueue immutable events.

Saturation rejects the newest event and latches an observable failure. This is not
a promise of lossless operation through an unbounded storage outage.
"""
from __future__ import annotations

import copy
import hashlib
import io
from collections import deque
from concurrent.futures import Future
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import queue
import stat
import threading
import time
import traceback
from typing import Any, Callable, ContextManager, Iterable, Iterator, Literal, Mapping
from uuid import uuid4

from backend.FacilityData.persistence_payload import (
    PayloadBudgetExceeded as _PayloadBudgetExceeded, prepare_json_payload as _prepare_json_payload,
    decoded_string_bytes as _decoded_string_bytes,
    detach_json_source as _detach_json_source,
    encode_json_payload as _encode_json_payload,
)
from backend.FacilityData.spot_observation_fact import (
    FACT_SPOOL_PENDING_BYTE_LIMIT, FactPayloadBudgetExceeded, SpotObservationFactWriter, build_spot_observation_key,
    summarize_spot_observation_fact, _sha256_matches,
)
from backend.FacilityData.freshness import clock_domain_id
from backend.FacilityData.spot_image_fact import _probe_storage_directory
from backend.FacilityData.persistence_pressure import StoragePressureSample, storage_output_counts
from backend.FacilityData.fact_source_content import FACT_SOURCE_DIGEST_SCRATCH_BYTES, fact_source_payload_digest
from backend.FacilityData.temperature_output_evidence import TemperatureOutputIntent, TemperatureOutputSource


FACT_PENDING_PAYLOAD_BYTE_LIMIT = 16 * 1024**2
# Runtime destination transitions share this process-local worker budget.
# A full budget rejects new storage, never the temperature observation itself.
FACT_DESTINATION_OWNER_LIMIT = 8
_logger = logging.getLogger(__name__)
FactAdmissionStatus = Literal[
    "ACCEPTED", "REJECTED_FULL", "REJECTED_LIMIT", "REJECTED_UNAVAILABLE",
    "REJECTED_CLOSED", "DISABLED", "INVALID",
]


def _fact_decode_capacity(claims: Iterable[int], retained: int, borrowed: int) -> int:
    """One serial worker's future peak or its current retained/loaned space."""
    return max(max(claims, default=0), retained + borrowed)


def _fact_decode_transfer_total(pending: int, encoding: int, payload: int,
                                required: int, capacity: int) -> int:
    # The caller still owns encoding inside pending; its buffers are gone by
    # publication. Only an increased per-owner decode maximum needs new credit.
    return pending - encoding + payload + max(0, required - capacity)


def _fact_decode_loan(size: int, capacity: int, retained: int, borrowed: int) -> tuple[int, int]:
    loan = min(size, max(0, capacity - retained - borrowed))
    return loan, size - loan


def _required_file_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    if not stat.S_ISREG(info.st_mode) or not info.st_ino:
        raise RuntimeError("observation fact file identity is unavailable")
    # Windows path stat and handle fstat may expose different creation-time
    # values. Compare the same identity fields used by image fact ownership.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@dataclass(frozen=True)
class FactAdmissionResult:
    status: FactAdmissionStatus
    reason: str | None
    observation_key: str

    @property
    def accepted(self) -> bool:
        return self.status == "ACCEPTED"


@dataclass(frozen=True)
class FactAdmissionBinding:
    """The selected owner's identity; callbacks must not borrow a newer owner."""
    owner_instance_id: str | None
    config_generation: int | None
    destination_path: Path | None


class FactPersistencePending(RuntimeError):
    """Normal asynchronous work remains; it is not a disk failure."""


class FactDestinationLimit(FactPersistencePending):
    def __init__(self, owner: SpotObservationQueue):
        super().__init__("observation destination owner budget is full")
        self.owner = owner


@dataclass(frozen=True)
class _FactEvent:
    payload: bytes
    text_storage_bytes: int
    observation_key: str
    enqueued_at: float
    clock_domain: str
    submitted_at: float
    # A payload-free object stays owned by the registry until removal. An
    # integer id(event) could be recycled after the payload is released.
    reservation_token: object = field(default_factory=object, compare=False, repr=False)
    output_intent: TemperatureOutputIntent | None = field(default=None, compare=False, repr=False)


@dataclass
class _FactPreparation:
    source: dict[str, Any] | None
    minimum_characters: int
    observation_key: str
    submitted_at: float
    result: Future[FactAdmissionResult]
    output_intent: TemperatureOutputIntent | None = None


def _discard_admission_tracebacks(error: BaseException) -> None:
    """Keep failure identity/chaining without retaining codec frames and buffers."""
    pending = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        # contextlib may restore the original traceback after __exit__ returns.
        # Clear completed frames too, so restoring it cannot restore their
        # temporary content roots. Executing callers retain their own cleanup.
        traceback.clear_frames(current.__traceback__)
        current.__traceback__ = None
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)


@dataclass(frozen=True)
class _RetiredFactGeneration:
    """Terminal evidence without a queue, thread, writer or history index."""
    configured_path: Path | None
    destination_path: Path | None
    state: dict[str, Any]
    manifest: dict[str, Any] | None
    file_identity: tuple[int, int, int, int] | None

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    def manifest_summary(self, *, realtime_rows=None,
                         payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None
                         ) -> dict[str, Any]:
        if not self.state["writes_drained"]:
            raise FactPersistencePending("retired observation persistence is not confirmed")
        return self._verified_file_summary(realtime_rows=realtime_rows, payload_reservation=payload_reservation)

    def _verified_file_summary(self, *, realtime_rows=None,
                               payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None
                               ) -> dict[str, Any]:
        if self.manifest is None or self.destination_path is None:
            raise FactPersistencePending("retired observation manifest is unavailable")
        if self.file_identity != _required_file_identity(self.destination_path.lstat()):
            raise RuntimeError("retired observation fact changed outside its manifest generation")
        # Closeout only. Reuse the disk-backed summary join rather than
        # restoring a writer or retaining the retired generation's key index.
        summary = summarize_spot_observation_fact(
            fact_path=self.destination_path, realtime_rows=realtime_rows, payload_reservation=payload_reservation,
            expected_sha256=self.manifest["sha256"])
        if (self.file_identity != _required_file_identity(self.destination_path.lstat())
                or any(summary.get(key) != value for key, value in self.manifest.items()
                       if key != "link_coverage")):
            raise RuntimeError("retired observation fact does not match its captured manifest")
        # Reuse verified immutable contents after the rescan. Detach mutable
        # containers so caller edits cannot alter the retained evidence. Link
        # coverage belongs to this call's realtime rows, not the captured set.
        for key, value in self.manifest.items():
            if key != "link_coverage":
                summary[key] = copy.deepcopy(value)
        return summary

    def verify_historical_prefix(self, *,
                                 payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None
                                 ) -> None:
        """Verify this generation's original bytes after a later append."""
        if (not self.state["writes_drained"] or self.state["accepting"] or self.state["writer_alive"]
                or self.manifest is None or self.destination_path is None or self.file_identity is None):
            raise FactPersistencePending("historical observation generation is not closed")
        before = _required_file_identity(self.destination_path.lstat())
        if before[:2] != self.file_identity[:2] or before[2] < self.file_identity[2]:
            raise RuntimeError("historical observation prefix belongs to a changed file")
        digest = hashlib.sha256()
        remaining = self.file_identity[2]
        scratch = min(io.DEFAULT_BUFFER_SIZE, remaining)
        reservation = (payload_reservation(scratch, "fact_prefix_hash_byte_limit")
                       if payload_reservation is not None else nullcontext())
        with reservation:
            with self.destination_path.open("rb", buffering=0) as handle:
                if _required_file_identity(os.fstat(handle.fileno())) != before:
                    raise RuntimeError("historical observation prefix file changed while opening")
                with memoryview(bytearray(scratch)) as window:
                    while remaining:
                        with window[:min(len(window), remaining)] as target:
                            count = handle.readinto(target)
                            if not count:
                                raise RuntimeError("historical observation prefix is truncated")
                            with target[:count] as chunk:
                                digest.update(chunk)
                            remaining -= count
                if _required_file_identity(os.fstat(handle.fileno())) != before:
                    raise RuntimeError("historical observation prefix file changed while reading")
        if (_required_file_identity(self.destination_path.lstat()) != before
                or not _sha256_matches(digest, self.manifest["sha256"], payload_reservation)):
            raise RuntimeError("historical observation bytes do not match the captured manifest")

    def storage_pressure_samples(self, *, enabled: bool = False) -> list[StoragePressureSample]:
        # Only physically released generations are archived. Historical errors
        # remain in snapshot/closeout, not an active destination probe.
        return []


class _FactQueueBudget:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.pending_count = 0
        self.payload_bytes = 0
        self.decode_capacity_bytes = 0
        self.destination_rejected_count = 0
        self.pending_destination_key: str | None = None
        self.generations: list[SpotObservationQueue | _RetiredFactGeneration] = []
        self.lock = threading.RLock()
        self.preparation_characters = 0
        self.admissions: queue.Queue[tuple[SpotObservationQueue, _FactPreparation]] = queue.Queue(maxsize=capacity)
        self.admission_thread: threading.Thread | None = None
        self.admission_stop = threading.Event()
        self.admission_failed = False

    def ensure_admission_worker(self) -> bool:
        """Called under the state lock; never wait for an older worker."""
        if self.admission_failed:
            return False
        if self.admission_thread is not None and self.admission_thread.is_alive():
            return not self.admission_stop.is_set()
        self.admission_stop.clear()
        self.admission_thread = threading.Thread(target=self._run_admissions, name='SPOT-FactAdmission', daemon=True)
        self.admission_thread.start()
        return True

    def _run_admissions(self) -> None:
        try:
            while not self.admission_stop.is_set() or not self.admissions.empty():
                try:
                    owner, preparation = self.admissions.get(timeout=.05)
                except queue.Empty:
                    continue
                with self.lock:
                    owner._state['admission_worker_active'] = True
                try:
                    try:
                        outcome = owner._complete_admission(preparation)
                    except BaseException:
                        owner._record_failure('admission_preparation_failed', preparation.observation_key,
                                              worker_failure=True)
                        outcome = owner._reject('INVALID', 'snapshot_serialization_failed', preparation.observation_key)
                    # Result notification owns no source/encoding payload. A
                    # cancelled waiter never cancels this native work.
                    preparation.result.set_result(outcome)
                finally:
                    del preparation
                    with self.lock:
                        owner._state['admission_worker_active'] = False
                    del owner
                    self.admissions.task_done()
        except BaseException:
            with self.lock:
                self.admission_failed = True
                owners = tuple(owner for owner in self.generations if isinstance(owner, SpotObservationQueue))
            for owner in owners:
                owner._record_failure('admission_worker_failed', '', worker_failure=True)
            # Unprocessed sources stay owned and visible. Do not restart a
            # failed service or convert the unresolved backlog to clean drain.


class SpotObservationQueue:
    def __init__(self, factory: Callable[[], SpotObservationFactWriter], capacity: int = 256,
                 *, config_generation: int | None = None,
                 previous_owner: SpotObservationQueue | None = None,
                 configured_path: Path | None = None, destination_path: Path | None = None,
                 destination_predecessor: SpotObservationQueue | _RetiredFactGeneration | None = None,
                 initialization_error: str | None = None):
        if isinstance(capacity, bool) or capacity <= 0:
            raise ValueError("capacity must be positive")
        self._factory = factory
        # Ownership survives a runtime destination change. The previous writer
        # must finish its admitted payloads and recovery at its original path.
        self.configured_path = configured_path
        self.destination_path = destination_path
        self._destination_predecessor = destination_predecessor
        self._budget: _FactQueueBudget = (
            previous_owner._budget if previous_owner is not None else _FactQueueBudget(capacity))
        with self._budget.lock:
            self._budget.pending_destination_key = None
        self._queue: queue.Queue[_FactEvent] = queue.Queue(maxsize=capacity)
        # FIFO timestamps remain owned through the in-flight write, bounded by
        # the same admitted-item limit as the payload queue.
        self._pending_enqueued_at: deque[float] = deque()
        self._pending_admissions: dict[int, float] = {}
        self._lock = self._budget.lock
        self._decode_reservations: dict[object, int] = {}
        self._decode_capacity_bytes = 0
        self._decode_retained_bytes = 0
        self._decode_borrowed_bytes = 0
        self._decode_in_progress = False
        self._decode_active_token: object | None = None
        self._stop = threading.Event()
        self._writer: SpotObservationFactWriter | None = None
        self._worker_failure_count = 0
        self._summary: dict[str, Any] | None = None
        self._required_file_identity: tuple[int, int, int, int] | None = None
        self._required_file_probe_at: float | None = 0.0
        self._required_file_probe_delay = 1.0
        self._spool_recovery_at: float | None = None
        self._spool_recovery_delay = 1.0
        self._storage_directories: dict[Literal["temperature_fact", "temperature_spool"], Path] = {}
        self._storage_probes: dict[str, dict[str, Any]] = {}
        self._processing_stages: dict[str, dict[str, Any]] = {}
        self._output_source: TemperatureOutputSource | None = None
        self._output_source_closed = False
        self._state: dict[str, Any] = {
            "owner_instance_id": uuid4().hex,
            "config_generation": config_generation,
            "queue_capacity": capacity, "accepted_count": 0, "completed_count": 0,
            "rejected_count": 0, "write_failure_count": 0, "spool_failure_count": 0,
            "spool_last_error_code": None,
            "spool_pending_count": 0, "inflight": False, "initialization_state": "pending",
            "spool_pending_bytes": None, "spool_retained_bytes": None,
            "spool_cleanup_pending_count": 0, "spool_cleanup_pending_bytes": 0,
            "spool_pending_byte_limit": FACT_SPOOL_PENDING_BYTE_LIMIT,
            "spool_usage_status": "unknown", "spool_usage_error_type": None,
            "spool_usage_failure_count": 0, "spool_usage_checked_monotonic": None,
            "spool_timing_status": "unknown", "spool_oldest_pending_monotonic": None,
            "initialization_duration_ms": None, "last_write_duration_ms": None,
            "last_error_code": None, "last_success_at": None, "accepting": True,
            "native_owner_failed": False,
            "last_queue_residence_ms": None, "existing_fact_hash_ms": None, "existing_fact_index_ms": None,
            "pending_payload_bytes": 0, "pending_source_payload_bytes": 0,
            "processing_payload_bytes": 0, "last_failed_observation_key": None,
            "decode_capacity_payload_bytes": 0, "decode_retained_payload_bytes": 0,
            "decode_borrowed_payload_bytes": 0, "decode_claim_count": 0,
            "pending_payload_byte_limit": FACT_PENDING_PAYLOAD_BYTE_LIMIT,
            "required_file_availability": "unknown", "required_file_scope": "read_write_open",
            "required_file_error_type": None, "required_file_failure_count": 0,
            "required_file_checked_monotonic": None, "required_file_last_success_monotonic": None,
            "required_file_next_probe_monotonic": None,
            "required_file_manual_recovery": False,
            "spool_next_recovery_monotonic": None, "spool_recovery_failure_count": 0,
            "spool_recovered_count": 0, "spool_recovery_error_type": None,
            "spool_manual_recovery": False,
            "initialization_next_retry_monotonic": None,
            "initialization_retry_delay_sec": 1.0,
            "initialization_failure_count": 0,
            "initialization_manual_recovery": False,
            "storage_probe_manual_recovery": False,
            "retiring": False,
            "pending_admission_count": 0, "pending_preparation_characters": 0,
            "admission_worker_active": False,
            "last_preparation_queue_residence_ms": None, "last_admission_duration_ms": None,
        }
        self._admission_binding = FactAdmissionBinding(
            self._state["owner_instance_id"], config_generation, destination_path)
        if initialization_error is not None:
            self._worker_failure_count = 1
            self._state.update(initialization_state="failed", accepting=False,
                               initialization_failure_count=1, write_failure_count=1,
                               last_error_code="initialization_failed",
                               required_file_availability="blocked", required_file_error_type=initialization_error)
        elif isinstance(destination_predecessor, SpotObservationQueue):
            # A ready predecessor can hand over queued admissions after its
            # thread exits. While recovery is pending, do not fill its shared
            # memory budget with work that cannot run until that recovery ends.
            self._state["accepting"] = destination_predecessor.request_retirement()
            self._state["initialization_state"] = "waiting_for_destination"
        self._thread = threading.Thread(target=self._run, name="SPOT-ObservationFact", daemon=True)
        with self._lock:
            self._generation_index = len(self._budget.generations)
            self._budget.generations.append(self)
        self._thread.start()

    @property
    def admission_binding(self) -> FactAdmissionBinding:
        return self._admission_binding

    def enqueue(self, snapshot: Mapping[str, Any]) -> bool:
        """Compatibility wrapper; callers needing provenance use enqueue_detailed."""
        return self.enqueue_detailed(snapshot).accepted

    def owners(self) -> Iterator[SpotObservationQueue | _RetiredFactGeneration]:
        """Current and prior generations, including immutable terminal records."""
        with self._lock:
            generations = tuple(self._budget.generations[:self._generation_index + 1])
        yield from reversed(generations)

    def active_owners(self) -> Iterator[SpotObservationQueue]:
        yield from (owner for owner in self.owners() if isinstance(owner, SpotObservationQueue))

    def retire_completed_owners(self, *, include_current: bool = False) -> None:
        # No file I/O or thread join on the producer. A failed/unconfirmed
        # owner is retained even when its thread has already stopped.
        with self._lock:
            for index in range(self._generation_index + 1):
                if index == self._generation_index and not include_current:
                    continue
                owner = self._budget.generations[index]
                if (isinstance(owner, SpotObservationQueue) and not owner._thread.is_alive()
                        and owner._destination_release_ready()):
                    self._budget.generations[index] = _RetiredFactGeneration(
                        owner.configured_path, owner.destination_path, owner.snapshot(),
                        copy.deepcopy(owner._summary), owner._required_file_identity)

    def defer_destination(self, path: Path) -> None:
        with self._lock:
            self._budget.pending_destination_key = hashlib.sha256(
                os.fsencode(os.path.normcase(str(path)))).hexdigest()

    def reject_destination(self, snapshot: Mapping[str, Any]) -> FactAdmissionResult:
        try:
            key = build_spot_observation_key(snapshot)
        except (TypeError, ValueError, OverflowError):
            key = ""
        with self._lock:
            # This is a rejected transition, not an event admitted to the old
            # generation. Keep its failure once in the shared history.
            self._budget.destination_rejected_count += 1
        return FactAdmissionResult("REJECTED_LIMIT", "destination_owner_limit", key)

    def enqueue_detailed(self, snapshot: Mapping[str, Any]) -> FactAdmissionResult:
        """Compatibility wait; acquisition uses submit_detailed instead."""
        return self.submit_detailed(snapshot).result()

    def _admission_refusal_locked(self, observation_key: str, *, sealed: bool = True) -> FactAdmissionResult | None:
        if self._state['native_owner_failed']:
            return self._reject_locked('REJECTED_UNAVAILABLE', 'native_owner_failed', observation_key)
        if (self._state['required_file_manual_recovery'] or self._state['spool_manual_recovery']
                or self._state['storage_probe_manual_recovery']):
            return self._reject_locked('REJECTED_UNAVAILABLE', 'file_manual_recovery', observation_key)
        if self._state['initialization_state'] == 'failed' and not self._stop.is_set():
            return self._reject_locked('REJECTED_UNAVAILABLE', 'initialization_failed', observation_key)
        if sealed and not self._state['accepting']:
            if self._state['initialization_state'] == 'waiting_for_destination' and not self._stop.is_set():
                return self._reject_locked('REJECTED_UNAVAILABLE', 'destination_handoff', observation_key)
            return self._reject_locked('REJECTED_CLOSED', 'persistence_closed', observation_key)
        return None

    def submit_detailed(self, snapshot: Mapping[str, Any], *,
                        output_intent: TemperatureOutputIntent | None = None) -> Future[FactAdmissionResult]:
        """Own a detached source/count lease before returning to acquisition."""
        future: Future[FactAdmissionResult] = Future()
        observation_key = ""
        try:
            source = dict(snapshot)
            observation_key = build_spot_observation_key(source)
        except (TypeError, ValueError, OverflowError):
            future.set_result(self._reject('INVALID', 'snapshot_serialization_failed', observation_key))
            return future
        with self._lock:
            refusal = self._admission_refusal_locked(observation_key)
        if refusal is not None:
            future.set_result(refusal)
            return future
        try:
            source, minimum_characters = _detach_json_source(source, FACT_PENDING_PAYLOAD_BYTE_LIMIT)
        except _PayloadBudgetExceeded:
            future.set_result(self._reject('REJECTED_LIMIT', 'pending_byte_limit', observation_key))
            return future
        except (TypeError, ValueError, OverflowError):
            future.set_result(self._reject('INVALID', 'snapshot_serialization_failed', observation_key))
            return future
        if output_intent is not None:
            try:
                binding = self.admission_binding
                output_intent.claim(observation_key, (str(binding.owner_instance_id),
                                    int(binding.config_generation or 0), str(binding.destination_path)))
            except ValueError:
                future.set_result(self._reject('INVALID', 'output_intent_mismatch', observation_key))
                return future
        preparation = _FactPreparation(source, minimum_characters, observation_key, time.monotonic(), future, output_intent)
        del source
        with self._lock:
            refusal = self._admission_refusal_locked(observation_key)
            if refusal is None and self._queue.full():
                refusal = self._reject_locked('REJECTED_FULL', 'queue_full', observation_key)
            if refusal is None and self._budget.pending_count >= self._budget.capacity:
                refusal = self._reject_locked('REJECTED_LIMIT', 'pending_item_limit', observation_key)
            if (refusal is None and self._budget.preparation_characters + minimum_characters
                    > FACT_PENDING_PAYLOAD_BYTE_LIMIT):
                refusal = self._reject_locked('REJECTED_LIMIT', 'preparation_source_limit', observation_key)
            if refusal is None and not self._budget.ensure_admission_worker():
                refusal = self._reject_locked('REJECTED_UNAVAILABLE', 'admission_worker_unavailable', observation_key)
            if refusal is None:
                future.set_running_or_notify_cancel()
                self._budget.pending_count += 1
                self._budget.preparation_characters += minimum_characters
                self._state['pending_admission_count'] += 1
                self._state['pending_preparation_characters'] += minimum_characters
                self._pending_admissions[id(preparation)] = preparation.submitted_at
                self._budget.admissions.put_nowait((self, preparation))
        if refusal is not None:
            preparation.source = None
            future.set_result(refusal)
        return future

    def _complete_admission(self, preparation: _FactPreparation) -> FactAdmissionResult:
        observation_key = preparation.observation_key
        source = preparation.source
        prepared = None
        reservation = payload_size = 0
        payload = b''
        accepted = False
        event: _FactEvent | None = None
        unexpected = False
        try:
            with self._lock:
                self._state['last_preparation_queue_residence_ms'] = (time.monotonic()-preparation.submitted_at)*1000
                refusal = self._admission_refusal_locked(observation_key, sealed=False)
            if refusal is not None:
                return refusal
            # Sizing runs without the state lock. Another writer can return its
            # workspace during that work, so an earlier free-space snapshot
            # cannot decide rejection. Reserve against live occupancy below.
            prepared, payload_size, text_characters, text_width = _prepare_json_payload(
                source, FACT_PENDING_PAYLOAD_BYTE_LIMIT)
            text_bytes = text_characters * text_width
            workspace = max(2 * text_bytes, payload_size + text_bytes)
            with self._lock:
                refusal = self._admission_refusal_locked(observation_key, sealed=False)
                if refusal is not None:
                    return refusal
                if workspace > FACT_PENDING_PAYLOAD_BYTE_LIMIT - self._budget.payload_bytes:
                    return self._reject_locked('REJECTED_LIMIT', 'pending_byte_limit', observation_key)
                self._adjust_payload_locked(workspace)
                reservation = workspace
            payload = _encode_json_payload(prepared)
            if len(payload) != payload_size:
                raise ValueError('JSON payload size changed after reservation')
            event = _FactEvent(payload, text_bytes, observation_key, time.monotonic(), clock_domain_id(),
                               preparation.submitted_at, output_intent=preparation.output_intent)
            admission_duration_ms = (time.monotonic()-preparation.submitted_at)*1000
            prepared = source = None
            preparation.source = None
            with self._lock:
                # Encoding runs without this lock; the native owner may have
                # failed after the earlier check. Never publish to its dead queue.
                refusal = self._admission_refusal_locked(observation_key, sealed=False)
                if refusal is not None:
                    return refusal
                required = 2 * text_bytes
                if _fact_decode_transfer_total(self._budget.payload_bytes, reservation, payload_size,
                                               required, self._decode_capacity_bytes) > FACT_PENDING_PAYLOAD_BYTE_LIMIT:
                    raise _PayloadBudgetExceeded
                if event.output_intent is not None:
                    if self._output_source is None:
                        self._output_source = event.output_intent.open_source()
                        if self._output_source_closed:
                            self._output_source.close()
                    self._output_source.validate(event.output_intent)
                self._queue.put_nowait(event)
                if event.output_intent is not None:
                    assert self._output_source is not None
                    self._output_source.accept(event.output_intent)
                self._pending_enqueued_at.append(event.submitted_at)
                self._state['accepted_count'] += 1
                self._state['pending_source_payload_bytes'] += payload_size
                self._decode_reservations[event.reservation_token] = required
                # A fast file worker can finish as soon as this lock opens.
                # It must then own the only admission-side byte/event refs.
                event = None
                payload = b''
                self._release_preparation_locked(preparation)
                self._adjust_payload_locked(payload_size - reservation)
                self._sync_decode_capacity_locked()
                self._state['last_admission_duration_ms'] = admission_duration_ms
                accepted = True
            return FactAdmissionResult('ACCEPTED', None, observation_key)
        except _PayloadBudgetExceeded as error:
            _discard_admission_tracebacks(error)
            outcome = self._reject('REJECTED_LIMIT', 'pending_byte_limit', observation_key)
        except (TypeError, ValueError, OverflowError) as error:
            _discard_admission_tracebacks(error)
            outcome = self._reject('INVALID', 'snapshot_serialization_failed', observation_key)
        except queue.Full as error:
            _discard_admission_tracebacks(error)
            outcome = self._reject('REJECTED_FULL', 'queue_full', observation_key)
        except BaseException as error:
            _discard_admission_tracebacks(error)
            unexpected = True
            outcome = self._reject('INVALID', 'snapshot_serialization_failed', observation_key)
        finally:
            prepared = source = None
            event = None
            preparation.source = None
            if not accepted:
                payload = b''
                with self._lock:
                    self._release_preparation_locked(preparation)
                    self._budget.pending_count -= 1
                    self._adjust_payload_locked(-reservation)
        # No return from an exception handler: leave its active exception
        # context before releasing accounting or calling external log handlers.
        if unexpected:
            self._record_failure('admission_preparation_failed', observation_key, worker_failure=True)
        return outcome

    def _release_preparation_locked(self, preparation: _FactPreparation) -> None:
        self._pending_admissions.pop(id(preparation))
        self._state['pending_admission_count'] -= 1
        self._state['pending_preparation_characters'] -= preparation.minimum_characters
        self._budget.preparation_characters -= preparation.minimum_characters

    def _adjust_payload_locked(self, delta: int) -> None:
        # Keep per-generation provenance while charging every live generation
        # to the same budget. Callers hold the shared lock through reservation.
        self._state["pending_payload_bytes"] += delta
        self._budget.payload_bytes += delta

    def _sync_decode_capacity_locked(self) -> None:
        # Maxima share space only within THIS serial worker. Every live owner
        # adds its own maximum to the common pool; owners may decode together.
        capacity = _fact_decode_capacity(self._decode_reservations.values(),
                                         self._decode_retained_bytes, self._decode_borrowed_bytes)
        delta = capacity - self._decode_capacity_bytes
        self._decode_capacity_bytes = capacity
        self._budget.decode_capacity_bytes += delta
        self._adjust_payload_locked(delta)
        self._state["processing_payload_bytes"] += delta
        self._state.update(decode_capacity_payload_bytes=capacity,
                           decode_retained_payload_bytes=self._decode_retained_bytes,
                           decode_borrowed_payload_bytes=self._decode_borrowed_bytes,
                           decode_claim_count=len(self._decode_reservations))

    def _reject(self, status: FactAdmissionStatus, code: str, observation_key: str) -> FactAdmissionResult:
        with self._lock:
            return self._reject_locked(status, code, observation_key)

    def _reject_locked(self, status: FactAdmissionStatus, code: str, observation_key: str) -> FactAdmissionResult:
        self._state["rejected_count"] += 1
        self._state["last_error_code"] = code
        return FactAdmissionResult(status, code, observation_key)

    def snapshot(self) -> dict[str, Any]:
        # Never wait on a writer/file/spool lock, scan, or filesystem call.
        with self._lock:
            state = dict(self._state)
            state["budget_count_limit"] = self._budget.capacity
            state["budget_pending_count"] = self._budget.pending_count
            state["budget_pending_bytes"] = self._budget.payload_bytes
            state["budget_decode_capacity_bytes"] = self._budget.decode_capacity_bytes
            state["destination_owner_limit"] = FACT_DESTINATION_OWNER_LIMIT
            state["destination_rejected_count"] = self._budget.destination_rejected_count
            state["pending_destination_key"] = self._budget.pending_destination_key
            state['budget_preparation_characters'] = self._budget.preparation_characters
            state['preparation_character_limit'] = FACT_PENDING_PAYLOAD_BYTE_LIMIT
            state['admission_worker_alive'] = bool(self._budget.admission_thread is not None
                                                  and self._budget.admission_thread.is_alive())
            state['admission_worker_failed'] = self._budget.admission_failed
            state["storage_destinations"] = [dict(probe) for probe in self._storage_probes.values()]
            state["processing_stages"] = {sink: dict(stage) for sink, stage in self._processing_stages.items()}
            oldest = self._pending_enqueued_at[0] if self._pending_enqueued_at else None
            if self._pending_admissions:
                prepared_oldest = min(self._pending_admissions.values())
                oldest = prepared_oldest if oldest is None else min(oldest, prepared_oldest)
            state["memory_oldest_pending_monotonic"] = oldest
            if state['spool_pending_count'] or state['spool_pending_bytes'] or state['spool_cleanup_pending_count']:
                spool_oldest = state['spool_oldest_pending_monotonic']
                oldest = (None if state['spool_timing_status'] != 'known'
                          else spool_oldest if oldest is None else min(oldest, spool_oldest))
            state["oldest_pending_monotonic"] = oldest
            # Fact data has no scheduled flush delay. Retries or newer arrivals
            # must not postpone the immediate stage deadline fixed at admission.
            state["stage_due_monotonic"] = oldest
            state["clock_domain"] = clock_domain_id()
        state["pending_write_count"] = (state["accepted_count"] - state["completed_count"]
                                        + state['pending_admission_count'])
        state["queue_depth"] = self._queue.qsize()
        state["writer_alive"] = self._thread.is_alive()
        state["writes_drained"] = (
            state["initialization_state"] == "ready" and state["pending_write_count"] == 0
            and state["write_failure_count"] == 0 and state["rejected_count"] == 0
            and state["spool_pending_count"] == 0 and state["spool_failure_count"] == 0
            and state["spool_cleanup_pending_count"] == 0
            and not state["required_file_manual_recovery"]
            and not state["spool_manual_recovery"]
            and not state["storage_probe_manual_recovery"]
            and not state['admission_worker_active'] and not state['admission_worker_failed']
            and not state['native_owner_failed']
            and state['pending_payload_bytes'] == 0
        )
        source = self._output_source
        state['temperature_persistence_outcomes'] = source.snapshot() if source is not None else None
        if source is not None:
            state['writes_drained'] &= (state['temperature_persistence_outcomes']['outputs_drained']
                and state['temperature_persistence_outcomes']['expected_output_count'] == state['accepted_count'])
        return state

    def storage_pressure_samples(self, *, enabled: bool = True) -> list[StoragePressureSample]:
        state = self.snapshot()
        # Configuration disables only new admissions. Both original destinations
        # remain required while admitted data or its spool still needs recovery.
        required = enabled or bool(state["pending_write_count"] or state["spool_pending_count"]
                                   or state["spool_pending_bytes"] or state["spool_cleanup_pending_count"])
        # Repeating the shared budget lets the controller take its maximum;
        # it must not reactivate an old, drained destination by itself.
        budget_active = required or bool(state["pending_payload_bytes"])
        destinations = {item["sink_id"]: item for item in state["storage_destinations"]}
        samples = []
        for sink_id in ("temperature_fact", "temperature_spool"):
            probe = destinations.get(sink_id, {})
            fact = sink_id == "temperature_fact"
            manual = (state["initialization_manual_recovery"] or probe.get("manual_recovery_required", False)
                      or (state["required_file_manual_recovery"] if fact else state["spool_manual_recovery"]))
            statuses = [probe.get("probe_status", "unknown")]
            if state['native_owner_failed']:
                statuses.append('blocked')
            if state["initialization_state"] != "ready":
                statuses.append("blocked" if state["initialization_state"] == "failed" else "unknown")
            if fact:
                statuses.append(state["required_file_availability"])
            elif state["spool_usage_status"] != "measured":
                statuses.append("unknown")
            availability = ("blocked" if manual or "blocked" in statuses else
                            "available" if all(value == "available" for value in statuses) else "unknown")
            oldest = (state["memory_oldest_pending_monotonic"] if fact else
                      state["spool_oldest_pending_monotonic"] if state["spool_timing_status"] == "known" else None)
            stage = state["processing_stages"].get(sink_id, {})
            unknown_spool_clock = (not fact and (state["spool_pending_count"] or state["spool_pending_bytes"]
                                                or state["spool_cleanup_pending_count"])
                                   and state["spool_timing_status"] != "known")
            if stage and not unknown_spool_clock:
                started = stage["oldest_monotonic"]
                oldest = started if oldest is None else min(oldest, started)
            pending_bytes = (state["pending_payload_bytes"] - sum(
                item["bytes"] for sink, item in state["processing_stages"].items() if sink != sink_id)
                if fact else stage.get("bytes", 0))
            samples.append(StoragePressureSample(
                sink_id=sink_id, config_generation=state["config_generation"],
                destination_key=probe.get("destination_key", ""), enabled=required, availability=availability,
                pending_count=state["pending_write_count"] if fact else 0,
                pending_bytes=pending_bytes,
                count_limit=state["budget_count_limit"], byte_limit=state["pending_payload_byte_limit"],
                spool_bytes=0 if fact else (state["spool_retained_bytes"] or 0),
                spool_limit=state["spool_pending_byte_limit"],
                pending_recovery=0 if fact else state["spool_pending_count"] + state["spool_cleanup_pending_count"],
                oldest_pending_monotonic=oldest, stage_due_monotonic=oldest,
                writer_alive=state["writer_alive"], manual_recovery_required=bool(manual),
                budget_pending_count=state["budget_pending_count"] if budget_active else 0,
                budget_pending_bytes=state["budget_pending_bytes"] if budget_active else 0,
                probe_status=probe.get("probe_status"), probe_checked_monotonic=probe.get("last_probe_monotonic"),
                last_probe_success_monotonic=probe.get("last_probe_success_monotonic"),
                last_error_code=(state["required_file_error_type"] if fact else None) or probe.get("probe_error_type"),
                output_counts=storage_output_counts(state["temperature_persistence_outcomes"], sink_id, scope="owner_generation"),
            ))
        return samples

    def _record_failure(self, code: str, observation_key: str, *, worker_failure: bool) -> None:
        with self._lock:
            if worker_failure:
                self._worker_failure_count += 1
            self._state["write_failure_count"] = self._worker_failure_count + (
                self._writer.failure_count if self._writer is not None else 0
            )
            self._state["last_error_code"] = code
            self._state["last_failed_observation_key"] = observation_key
            if code in ("fact_or_spool_write_failed", "writer_state_unavailable"):
                self._invalidate_required_file_locked()
        _logger.error("SPOT fact processing failed", extra={
            "observation_key": observation_key, "reason": code,
        })

    def _invalidate_required_file_locked(self) -> None:
        if self._state["required_file_manual_recovery"]:
            return
        if self._state["required_file_availability"] == "available":
            self._state["required_file_availability"] = "unknown"
        # New arrivals or repeated failures cannot postpone an owned retry.
        if self._required_file_probe_at is None:
            self._required_file_probe_at = time.monotonic() + self._required_file_probe_delay
        self._state["required_file_next_probe_monotonic"] = self._required_file_probe_at

    @contextmanager
    def _reserve_writer_payload(self, size: int, reason: str, *,
                                sink_id: Literal["temperature_fact", "temperature_spool"] = "temperature_fact"
                                ) -> Iterator[int]:
        with self._lock:
            # Only this serial worker can share its idle future peak. A caller
            # on another thread must acquire independent space, and no loan is
            # allowed while JSON's full text/result are being decoded.
            can_borrow = threading.current_thread() is self._thread and not self._decode_in_progress
            spare = max(0, self._decode_capacity_bytes - self._decode_retained_bytes - self._decode_borrowed_bytes) if can_borrow else 0
            if reason == "fact_digest_byte_limit":
                # Hashing can make progress with any positive window. Pending
                # payloads cannot drain until the initial hash has completed.
                available = FACT_PENDING_PAYLOAD_BYTE_LIMIT - self._budget.payload_bytes + spare
                if available > 0:
                    size = min(size, available)
            borrowed, charged = (_fact_decode_loan(size, self._decode_capacity_bytes,
                                                  self._decode_retained_bytes, self._decode_borrowed_bytes)
                                 if can_borrow else (0, size))
            if self._budget.payload_bytes + charged > FACT_PENDING_PAYLOAD_BYTE_LIMIT:
                raise FactPayloadBudgetExceeded(reason)
            self._decode_borrowed_bytes += borrowed
            self._state["decode_borrowed_payload_bytes"] = self._decode_borrowed_bytes
            self._adjust_payload_locked(charged)
            self._state["processing_payload_bytes"] += charged
            stage = self._processing_stages.setdefault(
                sink_id, {"bytes": 0, "depth": 0, "oldest_monotonic": time.monotonic()})
            stage["bytes"] += size
            stage["depth"] += 1
        try:
            yield size
        except BaseException as error:
            if borrowed:
                # Unwound writer/codec frames must not keep their temporary
                # buffers after the same capacity can serve the next decoder.
                # Preserve the original type/reason/chaining for recovery.
                _discard_admission_tracebacks(error)
            raise
        finally:
            with self._lock:
                self._adjust_payload_locked(-charged)
                self._state["processing_payload_bytes"] -= charged
                self._decode_borrowed_bytes -= borrowed
                self._sync_decode_capacity_locked()
                stage["bytes"] -= size
                stage["depth"] -= 1
                if stage["depth"] == 0:
                    del self._processing_stages[sink_id]

    def manifest_summary(self, *, realtime_rows=None,
                         payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None
                         ) -> dict[str, Any]:
        before = self.snapshot()
        if not before["writes_drained"]:
            raise FactPersistencePending("observation persistence is not drained")
        with self._lock:
            summary = copy.deepcopy(self._summary)
            writer = self._writer
            identity = self._required_file_identity
        if summary is None or writer is None:
            raise FactPersistencePending("observation writer is initializing")
        if not before["writer_alive"]:
            summary = _RetiredFactGeneration(
                self.configured_path, writer.output_path, before, summary, identity,
            ).manifest_summary(realtime_rows=realtime_rows,
                               payload_reservation=(payload_reservation if payload_reservation is not None
                                                    else self._reserve_writer_payload))
        else:
            # Active runtime summaries use the worker-owned index. Only final
            # closeout rereads actual bytes against the captured generation.
            total = linked = 0
            for row in realtime_rows or ():
                key = str(row.get("spot_observation_key") or "").strip()
                if key:
                    total += 1
                    linked += int(key in writer._seen_keys)
            summary["link_coverage"] = {
                "realtime_rows_with_observation_key": total, "linked_rows": linked,
                "missing_fact_key_rows": total-linked, "coverage_pct": round(linked / total * 100, 6) if total else 0.0,
            }
        after = self.snapshot()
        if not after["writes_drained"] or before["accepted_count"] != after["accepted_count"]:
            raise FactPersistencePending("observation manifest generation changed during closeout")
        # Closeout only; never on poll/health path. Equal bytes or timestamps
        # cannot authorize a different file to inherit this generation.
        if identity != _required_file_identity(writer.output_path.lstat()):
            raise RuntimeError("observation fact changed outside the captured manifest generation")
        summary["_persistence_generation"] = after["accepted_count"]
        return summary

    def close(self, timeout_sec: float) -> bool:
        deadline = time.monotonic() + max(0, timeout_sec)
        owners = tuple(self.active_owners())
        with self._lock:
            for owner in owners:
                owner._state["accepting"] = False
                owner._stop.set()
            stop_admission = all(not isinstance(owner, SpotObservationQueue) or owner._stop.is_set()
                                 for owner in self._budget.generations)
            admission_thread = self._budget.admission_thread if stop_admission else None
            if stop_admission:
                self._budget.admission_stop.set()
        for owner in owners:
            owner._thread.join(max(0, deadline - time.monotonic()))
        if admission_thread is not None:
            admission_thread.join(max(0, deadline - time.monotonic()))
        while time.monotonic() < deadline:
            sources = [owner._output_source for owner in owners if owner._output_source is not None]
            if not any(source.snapshot()['pending_evidence_count'] for source in sources):
                break
            time.sleep(min(.01, max(0, deadline-time.monotonic())))
        state = self.snapshot()
        return (all(not owner._thread.is_alive() for owner in owners)
                and (admission_thread is None or not admission_thread.is_alive())
                and all(owner.snapshot()["writes_drained"] for owner in self.owners())
                and state["destination_rejected_count"] == 0)

    def verify_historical_prefix(self, *,
                                 payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None
                                 ) -> None:
        with self._lock:
            if self._writer is None:
                raise FactPersistencePending("historical observation writer is unavailable")
            evidence = _RetiredFactGeneration(
                self.configured_path, self._writer.output_path, self.snapshot(),
                copy.deepcopy(self._summary), self._required_file_identity)
        evidence.verify_historical_prefix(
            payload_reservation=(payload_reservation if payload_reservation is not None
                                 else self._reserve_writer_payload))

    def _destination_release_ready(self) -> bool:
        with self._lock:
            state = self._state
            return bool(
                state["initialization_state"] == "ready" and self._summary is not None
                and state["accepted_count"] == state["completed_count"]
                and not state['pending_admission_count'] and not state['admission_worker_active']
                and not self._budget.admission_failed
                and not state["pending_payload_bytes"] and state["spool_pending_count"] == 0
                and state["spool_pending_bytes"] == 0 and state["spool_usage_status"] == "measured"
                and state["spool_cleanup_pending_count"] == 0
                and state["required_file_availability"] == "available"
                and (self._output_source is None or self._output_source.snapshot()['outputs_resolved'])
                and not any(state[key] for key in (
                    "initialization_manual_recovery", "required_file_manual_recovery",
                    "spool_manual_recovery", "storage_probe_manual_recovery")))

    def request_retirement(self) -> bool:
        """Seal admissions without joining or stopping unfinished recovery."""
        with self._lock:
            self._state["accepting"] = False
            self._state["retiring"] = True
            ready = self._destination_release_ready()
            if ready:
                self._stop.set()
            return ready

    def _refresh_state(self, writer: SpotObservationFactWriter) -> None:
        # All stat/read/manifest work is performed by the single owner thread.
        try:
            pending_bytes, retained_bytes = writer.spool_storage_usage()
            pending = writer.spool_pending_count()
            cleanup_count, cleanup_bytes = writer.spool_cleanup_usage()
            spool_oldest = writer.spool_oldest_pending_monotonic()
        except Exception as exc:
            with self._lock:
                self._state["spool_usage_status"] = "unknown"
                self._state["spool_usage_error_type"] = type(exc).__name__
                self._state["spool_usage_failure_count"] += 1
                self._state["spool_timing_status"] = "unknown"
                self._state["spool_failure_count"] = writer.spool_failure_count
                self._state["spool_last_error_code"] = writer.spool_last_error_code
                if writer._uncertain_spool_path is not None:
                    self._state["spool_manual_recovery"] = True
                    self._state["accepting"] = False
                    self._spool_recovery_at = None
                    self._state["spool_next_recovery_monotonic"] = None
            raise
        with self._lock:
            self._state.update(spool_pending_bytes=pending_bytes, spool_retained_bytes=retained_bytes,
                               spool_cleanup_pending_count=cleanup_count, spool_cleanup_pending_bytes=cleanup_bytes,
                               spool_usage_status="measured", spool_usage_error_type=None,
                               spool_usage_checked_monotonic=time.monotonic(),
                               spool_oldest_pending_monotonic=spool_oldest,
                               spool_timing_status=('empty' if pending == 0 and pending_bytes == 0 and cleanup_count == 0
                                                    else 'known' if spool_oldest is not None else 'unknown'))
            # Recovery remains schedulable while an uncertain append prevents
            # publishing a verified manifest. Do not hide owned spool rows.
            self._state["write_failure_count"] = self._worker_failure_count + writer.failure_count
            self._state["spool_failure_count"] = writer.spool_failure_count
            self._state["spool_last_error_code"] = writer.spool_last_error_code
            self._state["spool_pending_count"] = pending
            if pending == 0 and cleanup_count == 0:
                self._spool_recovery_at = None
                self._spool_recovery_delay = 1.0
            elif self._spool_recovery_at is None:
                self._spool_recovery_at = time.monotonic() + self._spool_recovery_delay
            self._state["spool_next_recovery_monotonic"] = self._spool_recovery_at
            self._state["existing_fact_hash_ms"] = writer.existing_fact_hash_ms
            self._state["existing_fact_index_ms"] = writer.existing_fact_index_ms
        summary = writer.manifest_summary()
        stat = writer.output_path.stat()
        with self._lock:
            self._summary = summary
            self._required_file_identity = _required_file_identity(stat)

    def _probe_required_file_access(self, writer: SpotObservationFactWriter) -> None:
        # The owner alone opens the existing file. This does not append, create,
        # repair history, or claim that other required destinations are ready.
        if (self._stop.is_set() or self._required_file_probe_at is None
                or time.monotonic() < self._required_file_probe_at):
            return
        error_type = None
        manual_recovery = opened = False
        try:
            expected = writer.verify_recovery_file_identity(self._required_file_identity)
            if expected is None or _required_file_identity(writer.output_path.lstat()) != expected:
                raise RuntimeError("observation fact changed before access verification")
            with writer.output_path.open("r+b") as handle:
                opened = True
                if _required_file_identity(os.fstat(handle.fileno())) != expected:
                    raise RuntimeError("observation fact handle changed during access verification")
            if _required_file_identity(writer.output_path.lstat()) != expected:
                raise RuntimeError("observation fact changed after access verification")
        except FactPayloadBudgetExceeded as exc:
            error_type = type(exc).__name__
        except (FileNotFoundError, RuntimeError) as exc:
            error_type, manual_recovery = type(exc).__name__, True
        except OSError as exc:
            error_type = type(exc).__name__
            # A close failure leaves resource ownership unresolved.
            manual_recovery = opened
        checked = time.monotonic()
        with self._lock:
            if error_type is None:
                self._required_file_identity = expected
            self._state["required_file_availability"] = "blocked" if error_type else "available"
            self._state["required_file_error_type"] = error_type
            self._state["required_file_checked_monotonic"] = checked
            self._state["required_file_manual_recovery"] = manual_recovery
            if error_type:
                self._state["required_file_failure_count"] += 1
                self._required_file_probe_at = None if manual_recovery else checked + self._required_file_probe_delay
                self._required_file_probe_delay = min(30.0, 2 * self._required_file_probe_delay)
                if manual_recovery:
                    self._state["accepting"] = False
            else:
                self._state["required_file_last_success_monotonic"] = checked
                self._required_file_probe_at = None
                self._required_file_probe_delay = 1.0
            self._state["required_file_next_probe_monotonic"] = self._required_file_probe_at

    def _register_storage_directories(self, writer: SpotObservationFactWriter) -> None:
        # These are the writer's actual fixed destinations, not a UI-selected
        # fallback. Do not publish raw filesystem paths in status snapshots.
        self._storage_directories = {
            "temperature_fact": writer.output_path.parent,
            "temperature_spool": writer.spool_write_directory,
        }
        with self._lock:
            for sink_id, directory in self._storage_directories.items():
                key = hashlib.sha256(os.fsencode(os.path.normcase(os.path.abspath(directory)))).hexdigest()
                self._storage_probes[sink_id] = {
                    "sink_id": sink_id, "destination_key": key, "probe_scope": "directory_only",
                    "probe_status": "unknown", "probe_error_type": None,
                    "probe_failure_count": 0, "last_probe_monotonic": None,
                    "last_probe_success_monotonic": None, "next_probe_monotonic": 0.0,
                    "retry_delay_sec": 1.0, "manual_recovery_required": False,
                }

    def _probe_storage_destinations(self) -> None:
        # The existing owner performs I/O even with no arrivals or UI requests.
        # Each destination keeps its own failure history and retry schedule.
        for sink_id, directory in self._storage_directories.items():
            if self._stop.is_set():
                return
            with self._lock:
                probe = self._storage_probes[sink_id]
                due = probe["next_probe_monotonic"]
            if due is None or time.monotonic() < due:
                continue
            error_type = None
            manual = False
            try:
                with self._reserve_writer_payload(128, "storage_probe_byte_limit", sink_id=sink_id):
                    _probe_storage_directory(directory)
            except (OSError, FactPayloadBudgetExceeded) as exc:
                error_type = type(exc).__name__
            except RuntimeError as exc:
                error_type, manual = type(exc).__name__, True
            checked = time.monotonic()
            with self._lock:
                probe.update(probe_status="blocked" if error_type else "available",
                             probe_error_type=error_type, last_probe_monotonic=checked,
                             manual_recovery_required=manual)
                if error_type:
                    probe["probe_failure_count"] += 1
                    probe["next_probe_monotonic"] = None if manual else checked + probe["retry_delay_sec"]
                    probe["retry_delay_sec"] = min(30.0, 2 * probe["retry_delay_sec"])
                    if manual:
                        self._state["storage_probe_manual_recovery"] = True
                        self._state["accepting"] = False
                else:
                    probe.update(last_probe_success_monotonic=checked,
                                 next_probe_monotonic=checked + 1.0, retry_delay_sec=1.0)

    def _recover_spool_if_due(self, writer: SpotObservationFactWriter) -> None:
        if (self._stop.is_set() or self._spool_recovery_at is None
                or time.monotonic() < self._spool_recovery_at
                or self._state["required_file_manual_recovery"] or self._state["spool_manual_recovery"]):
            return
        # Check the original file identity before any retry writes. A scheduled
        # access retry keeps its own backoff; recovery cannot bypass it.
        if self._required_file_probe_at is None:
            self._required_file_probe_at = time.monotonic()
        self._probe_required_file_access(writer)
        if self._required_file_probe_at is not None or self._state["required_file_availability"] != "available":
            return
        before = self._state["spool_pending_count"]
        error: Exception | None = None
        try:
            writer._flush_spool()  # Existing owner-bounded 20-row/1 MiB batch.
        except Exception as exc:
            error = exc
        try:
            self._refresh_state(writer)
        except Exception as exc:
            error = exc
        with self._lock:
            recovered = max(0, before - self._state["spool_pending_count"])
            self._state["spool_recovered_count"] += recovered
            if error is not None:
                self._state["spool_recovery_failure_count"] += 1
                self._state["spool_recovery_error_type"] = type(error).__name__
                if isinstance(error, (OSError, FactPayloadBudgetExceeded)):
                    self._spool_recovery_delay = 1.0 if recovered else min(30.0, 2 * self._spool_recovery_delay)
                    self._spool_recovery_at = time.monotonic() + self._spool_recovery_delay
                    if isinstance(error, OSError):
                        self._invalidate_required_file_locked()
                else:
                    self._state["spool_manual_recovery"] = True
                    self._state["accepting"] = False
                    self._spool_recovery_at = None
            else:
                self._state["spool_recovery_error_type"] = None
                self._spool_recovery_delay = 1.0
                self._spool_recovery_at = (time.monotonic() + 1.0
                                           if self._state["spool_pending_count"] or self._state["spool_cleanup_pending_count"]
                                           else None)
                if recovered:
                    self._state["last_success_at"] = time.time()
            self._state["spool_next_recovery_monotonic"] = self._spool_recovery_at

    def _initialize_writer(self, writer: SpotObservationFactWriter) -> bool:
        if not writer.initialization_retryable:
            if writer.ensure_initialized():
                return True
        # Only confirmed, closed read failures are retried here. Creation,
        # header writes and spool mutations retain their separate failure path.
        delay = 1.0
        try:
            while writer.initialization_retryable and not self._stop.is_set():
                due = time.monotonic() + delay
                with self._lock:
                    self._state["initialization_state"] = "failed"
                    self._state["accepting"] = False
                    self._state["initialization_failure_count"] += 1
                    self._state["write_failure_count"] = self._worker_failure_count + writer.failure_count
                    self._state["last_error_code"] = "initialization_failed"
                    self._state["required_file_availability"] = "blocked"
                    self._state["initialization_next_retry_monotonic"] = due
                    self._state["initialization_retry_delay_sec"] = delay
                while time.monotonic() < due:
                    if self._stop.wait(min(.05, max(0.0, due - time.monotonic()))):
                        return False
                if self._stop.is_set():
                    return False
                if writer.ensure_initialized():
                    return True
                delay = min(30.0, 2 * delay)
            return False
        finally:
            with self._lock:
                self._state["initialization_next_retry_monotonic"] = None
                self._state["initialization_manual_recovery"] = writer.initialization_manual_recovery

    def _verify_destination_predecessor(self, predecessor: _RetiredFactGeneration) -> bool:
        def reserve_hash(size: int, reason: str) -> ContextManager[int]:
            # A returning destination may already own queued admissions. Hash
            # with any positive free window rather than requiring the full 4KiB.
            return self._reserve_writer_payload(
                size, "fact_digest_byte_limit" if reason == "fact_summary_hash_byte_limit" else reason)

        delay = 1.0
        try:
            while True:
                try:
                    predecessor._verified_file_summary(payload_reservation=reserve_hash)
                    return True
                except FactPayloadBudgetExceeded as exc:
                    with self._lock:
                        self._worker_failure_count += 1
                        self._state["initialization_state"] = "failed"
                        self._state["accepting"] = False
                        self._state["initialization_failure_count"] += 1
                        self._state["write_failure_count"] = self._worker_failure_count
                        self._state["last_error_code"] = exc.reason
                        self._state["required_file_availability"] = "blocked"
                        self._state["initialization_next_retry_monotonic"] = time.monotonic() + delay
                        self._state["initialization_retry_delay_sec"] = delay
                # Leave the except block before waiting so its traceback does
                # not retain a failed scan's temporary contents through backoff.
                # Stop preserves admitted work as unresolved on this predecessor.
                if self._stop.wait(delay):
                    return False
                delay = min(30.0, 2 * delay)
        except Exception:
            with self._lock:
                self._state["initialization_manual_recovery"] = True
            raise
        finally:
            with self._lock:
                self._state["initialization_next_retry_monotonic"] = None

    def _run(self) -> None:
        try:
            self._run_owned()
        except Exception as error:
            _discard_admission_tracebacks(error)
            with self._lock:
                self._state['native_owner_failed'] = True
                self._state['accepting'] = False
            # An idle/probe failure belongs to the owner, not the last stored
            # observation. Preserve that success while refusing a clean stop.
            self._record_failure('native_owner_failed', '', worker_failure=True)
        finally:
            with self._lock:
                self._output_source_closed = True
                source = self._output_source
            if source is not None:
                source.close()

    def _run_owned(self) -> None:
        # Destination selection can fail before a writer exists. The owner
        # already reported that failure and sealed its admissions at creation.
        if self._state["initialization_state"] == "failed":
            return
        started = time.monotonic()
        try:
            predecessor = self._destination_predecessor
            if isinstance(predecessor, SpotObservationQueue):
                # Join only on the replacement's worker, never on poll/health.
                # close(timeout) still reports this worker if handoff is stuck.
                predecessor._thread.join()
                if not predecessor._destination_release_ready():
                    raise RuntimeError("previous observation destination release is unconfirmed")
                with predecessor._lock:
                    predecessor = _RetiredFactGeneration(
                        predecessor.configured_path, predecessor.destination_path, predecessor.snapshot(),
                        copy.deepcopy(predecessor._summary), predecessor._required_file_identity)
                self._destination_predecessor = predecessor
            if predecessor is not None:
                # Verify the released file before a fresh writer adopts it.
                # Historical failures remain in the shared registry even when
                # physical recovery permits this next generation.
                if not self._verify_destination_predecessor(predecessor):
                    raise RuntimeError("previous observation verification stopped before budget was available")
                self._destination_predecessor = None
                predecessor = None
            writer = self._factory()
            self._writer = writer
            writer.payload_reservation = self._reserve_writer_payload
            writer.spool_output_recovery = self._bind_spool_output_recovery
            self._register_storage_directories(writer)
            if not self._initialize_writer(writer):
                raise RuntimeError("fact_header_initialization_failed")
            cleanup_error = None
            try:
                writer._flush_spool()
            except OSError as exc:
                # Recovered data is already verified. A closed delete failure
                # retains its original segment for the same owner's retries.
                if writer._uncertain_spool_path is not None or not writer.spool_cleanup_usage()[0]:
                    raise
                cleanup_error = type(exc).__name__
            self._refresh_state(writer)
            self._probe_storage_destinations()
            with self._lock:
                if cleanup_error is not None:
                    self._state["spool_recovery_failure_count"] += 1
                    self._state["spool_recovery_error_type"] = cleanup_error
                self._state["initialization_state"] = "ready"
                self._state["accepting"] = not (
                    self._stop.is_set() or self._state["retiring"] or self._state["storage_probe_manual_recovery"])
                self._state["initialization_duration_ms"] = (time.monotonic()-started)*1000
            self._probe_required_file_access(writer)
            if self._state["required_file_manual_recovery"] or self._state["storage_probe_manual_recovery"]:
                return
        except Exception:
            with self._lock:
                self._state["initialization_state"] = "failed"
                self._state["accepting"] = False
                self._worker_failure_count += 1
                self._state["write_failure_count"] = self._worker_failure_count + (
                    self._writer.failure_count if self._writer is not None else 0)
                self._state["initialization_manual_recovery"] = bool(
                    self._state["initialization_manual_recovery"]
                    or (self._writer is not None and self._writer.initialization_manual_recovery))
                self._state["last_error_code"] = "initialization_failed"
            return  # Accepted-but-unwritten items remain visible; never claim clean.
        while not self._stop.is_set() or not self._queue.empty() or self._admission_pending():
            if self._state["retiring"] and self._destination_release_ready():
                break
            self._probe_storage_destinations()
            if self._state["storage_probe_manual_recovery"]:
                break
            self._recover_spool_if_due(writer)
            if self._state["required_file_manual_recovery"] or self._state["spool_manual_recovery"]:
                break
            self._probe_required_file_access(writer)
            if self._state["required_file_manual_recovery"]:
                break
            if self._state["spool_cleanup_pending_count"]:
                # Keep new admissions and their reservations in the bounded
                # queue. They must not retry early or reopen a recovered segment.
                if self._stop.wait(.05):
                    break
                continue
            try:
                event = self._queue.get(timeout=.05)
            except queue.Empty:
                continue
            started = time.monotonic()
            decoded = None
            stored = None
            source_digest = None
            outcome = None
            output_finished = False
            data_attempted = False
            token = event.reservation_token
            with self._lock:
                self._state["inflight"] = True
                self._state["last_queue_residence_ms"] = (started-event.enqueued_at)*1000
            try:
                # bytes decoding temporarily owns the whole JSON text while
                # building strings in the result. Both fit within twice the
                # text bound computed at admission; queued bytes remain owned.
                decode_reservation = 2 * event.text_storage_bytes
                with self._lock:
                    if (self._decode_reservations.get(token) != decode_reservation
                            or self._decode_capacity_bytes < decode_reservation
                            or self._decode_borrowed_bytes or self._decode_active_token is not None):
                        raise RuntimeError("Fact decode capacity lost its admission binding")
                    self._decode_active_token = token
                    self._decode_in_progress = True
                decoded = json.loads(event.payload)
                decoded_bytes = _decoded_string_bytes(decoded)
                if decoded_bytes > decode_reservation:
                    raise RuntimeError("Fact contents exceeded their admitted decode bound")
                with self._lock:
                    self._decode_in_progress = False
                    self._decode_retained_bytes = decoded_bytes
                    self._decode_reservations[token] = decoded_bytes
                    self._sync_decode_capacity_locked()
                failures_before = writer.failure_count
                spool_failures_before = writer.spool_failure_count
                # During normal collection, new arrivals do not override the
                # recovery owner's backoff. Keep existing terminal queue-drain
                # behavior for already admitted events after close is requested.
                deferred = self._state["spool_pending_count"] > 0 and not self._stop.is_set()
                if event.output_intent is not None:
                    with self._reserve_writer_payload(FACT_SOURCE_DIGEST_SCRATCH_BYTES, 'source_hash_byte_limit'):
                        source_digest = fact_source_payload_digest(decoded)
                    data_attempted = True
                    outcome = writer.write_fact_detailed(decoded, defer_to_spool=deferred,
                        admission=(event.enqueued_at, event.clock_domain),
                        output_context=event.output_intent.spool_context(source_digest))
                    stored = outcome.fact
                else:
                    stored = writer.write_fact(decoded, defer_to_spool=deferred,
                                               admission=(event.enqueued_at, event.clock_domain))
                if writer.failure_count > failures_before or writer.spool_failure_count > spool_failures_before:
                    self._record_failure("fact_or_spool_write_failed", event.observation_key,
                                         worker_failure=writer.failure_count == failures_before)
                self._refresh_state(writer)
                with self._lock:
                    if stored is not None and writer.failure_count == failures_before:
                        self._state["last_success_at"] = time.time()
                if event.output_intent is not None:
                    assert self._output_source is not None and outcome is not None
                    self._output_source.finish_data(event.output_intent, outcome.state, source_digest,
                                                    outcome.output_payload_digest, self._required_file_identity)
                    output_finished = True
                    # Publication owns compact metadata only. Do not extend a
                    # rendered fact/decoded body's lifetime through trace retry.
                    stored = decoded = outcome = source_digest = None
                    self._publish_output_intent(event.output_intent)
            except _PayloadBudgetExceeded as error:
                _discard_admission_tracebacks(error)
                self._record_failure("decode_byte_limit", event.observation_key, worker_failure=True)
            except FactPayloadBudgetExceeded as exc:
                _discard_admission_tracebacks(exc)
                self._record_failure(exc.reason, event.observation_key, worker_failure=True)
            except Exception as error:
                _discard_admission_tracebacks(error)
                self._record_failure("writer_state_unavailable", event.observation_key, worker_failure=True)
            finally:
                if event.output_intent is not None and not output_finished:
                    assert self._output_source is not None
                    self._output_source.finish_data(event.output_intent, 'UNCERTAIN' if data_attempted else 'FAILED',
                                                    source_digest, None, None)
                    self._publish_output_intent(event.output_intent)
                payload_size = len(event.payload)
                # Release the actual references before returning their budget.
                stored = decoded = outcome = source_digest = None
                del event
                with self._lock:
                    self._state["inflight"] = False
                    self._pending_enqueued_at.popleft()
                    self._state["completed_count"] += 1
                    self._budget.pending_count -= 1
                    self._adjust_payload_locked(-payload_size)
                    self._state["pending_source_payload_bytes"] -= payload_size
                    self._decode_reservations.pop(token, None)
                    self._decode_active_token = None
                    self._decode_in_progress = False
                    self._decode_retained_bytes = 0
                    self._sync_decode_capacity_locked()
                    self._state["last_write_duration_ms"] = (time.monotonic()-started)*1000
                self._queue.task_done()

    def _publish_output_intent(self, intent: TemperatureOutputIntent) -> None:
        assert self._output_source is not None
        while True:
            try:
                if self._output_source.publish(intent):
                    return
            except Exception as error:
                _discard_admission_tracebacks(error)
                self._record_failure('output_evidence_append_failed', intent.key, worker_failure=True)
            # The original native owner keeps this one compact result. Close
            # timeout cannot abandon it or make a second append of the data.
            time.sleep(.05)

    def _bind_spool_output_recovery(self, metadata: dict[str, Any]) -> Callable[[Mapping[str, str], bytes], None]:
        source, writer = self._output_source, self._writer
        if source is None or writer is None:
            raise RuntimeError('Original spool output source is not available in this run')
        intent, source_digest = source.recovery_intent(metadata)

        def recovered(fact: Mapping[str, str], output_digest: bytes) -> None:
            if fact['spot_observation_key'] != intent.key:
                raise ValueError('Recovered data does not match original spool output identity')
            identity = _required_file_identity(writer.output_path.lstat())
            if identity[2] != writer._manifest_tracked_size or not writer._manifest_state_ready:
                raise RuntimeError('Recovered data file extent is not confirmed')
            source.finish_data(intent, 'DATA_WRITTEN', source_digest, output_digest, identity)
            self._publish_output_intent(intent)
        return recovered

    def _admission_pending(self) -> bool:
        with self._lock:
            return bool(self._state['pending_admission_count'] or self._state['admission_worker_active'])
