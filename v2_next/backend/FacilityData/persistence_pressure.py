"""Memory-only storage pressure decisions; owner I/O is deliberately separate."""
from dataclasses import dataclass, field, replace
import re
import threading
import time
from typing import Callable, Iterable

from backend.FacilityData.freshness import clock_domain_id, finite_number
from backend.FacilityData.persistence_outcomes import CURRENT_OUTPUT_STATES, CURRENT_STATE_CONTRACT


@dataclass(frozen=True)
class StorageOutputCounts:
    scope: str
    counts: tuple[int, ...]
    reconciled: bool | None


def storage_output_counts(outcomes: dict | None, sink_id: str, *, scope: str) -> StorageOutputCounts | None:
    if not outcomes or outcomes.get("current_state_contract") != CURRENT_STATE_CONTRACT:
        return None
    outputs = outcomes.get("current_state_counts")
    states = outputs.get(sink_id) if isinstance(outputs, dict) else None
    if not isinstance(states, dict) or any(type(states.get(key)) is not int or states[key] < 0 for key in CURRENT_OUTPUT_STATES):
        return None
    reconciled = outcomes.get("current_state_counts_reconciled")
    return StorageOutputCounts(scope, tuple(states[key] for key in CURRENT_OUTPUT_STATES),
                               reconciled if type(reconciled) is bool else None)


@dataclass(frozen=True)
class StoragePressureSample:
    sink_id: str
    config_generation: int | None
    destination_key: str
    enabled: bool
    availability: str
    pending_count: int = 0
    pending_bytes: int = 0
    count_limit: int = 1
    byte_limit: int = 1
    spool_bytes: int = 0
    spool_limit: int = 1
    pending_recovery: int = 0
    oldest_pending_monotonic: float | None = None
    stage_due_monotonic: float | None = None
    clock_domain: str = field(default_factory=clock_domain_id)
    writer_alive: bool = True
    manual_recovery_required: bool = False
    admission_blocked_reason: str | None = None
    # A shared owner budget is not a separate data stage. In particular,
    # retained row receipts must not restart the completed data-stage clock.
    budget_pending_count: int = 0
    budget_pending_bytes: int = 0
    probe_status: str | None = None
    probe_checked_monotonic: float | None = None
    last_probe_success_monotonic: float | None = None
    last_error_code: str | None = None
    output_counts: StorageOutputCounts | None = None

    @property
    def has_pending(self) -> bool:
        return bool(self.pending_count or self.pending_bytes or self.spool_bytes or self.pending_recovery)

    @property
    def active(self) -> bool:
        return bool(self.enabled or self.has_pending or self.manual_recovery_required
                    or self.budget_pending_count or self.budget_pending_bytes)


@dataclass(frozen=True)
class StoragePressureDecision:
    state: str
    current_storage_availability: str
    max_occupancy_ratio: float
    max_stage_overdue_seconds: float | None
    oldest_pending_age_seconds: float | None
    pending_recovery: int
    normal_confirmations: int
    reasons: tuple[str, ...]
    sampling_failure_count: int = 0


class StoragePressureController:
    def __init__(self, *, initial_block: StoragePressureDecision | None = None) -> None:
        self._last_checked: float | None = None
        self._last_decision = initial_block
        self._normal_confirmations = 0

    def mark_unavailable(self, *, now_monotonic: float, reason: str) -> StoragePressureDecision:
        self._last_checked = now_monotonic
        self._normal_confirmations = 0
        self._last_decision = StoragePressureDecision("PERSISTENCE_BLOCKED", "unknown", 0.0, None, None,
                                                      0, 0, (reason,))
        return self._last_decision

    def evaluate(self, samples: Iterable[StoragePressureSample], *, now_monotonic: float) -> StoragePressureDecision:
        active = [sample for sample in samples if sample.active]
        binding_unknown = any(
            not sample.sink_id or not sample.destination_key
            or not isinstance(sample.config_generation, int) or isinstance(sample.config_generation, bool)
            or sample.config_generation < 0 for sample in active
        )
        availability = ("blocked" if any(sample.availability == "blocked" for sample in active)
                        else "unknown" if binding_unknown or any(sample.availability != "available" for sample in active)
                        else "available")
        reasons = set() if availability == "available" else {"storage_" + availability}
        if binding_unknown:
            reasons.add("destination_binding_unavailable")
        occupancy = max((max(max(sample.pending_count, sample.budget_pending_count) / sample.count_limit,
                             max(sample.pending_bytes, sample.budget_pending_bytes) / sample.byte_limit,
                             sample.spool_bytes / sample.spool_limit) for sample in active), default=0.0)
        pending_times = []
        for sample in active:
            if not sample.has_pending:
                continue
            oldest = finite_number(sample.oldest_pending_monotonic)
            due = finite_number(sample.stage_due_monotonic)
            if (sample.clock_domain != clock_domain_id() or oldest is None or due is None
                    or oldest < 0 or oldest > now_monotonic or due < oldest):
                reasons.add("pending_clock_unavailable")
            else:
                pending_times.append((oldest, due))
        overdue = (None if "pending_clock_unavailable" in reasons
                   else max((max(0.0, now_monotonic - due) for _, due in pending_times), default=0.0))
        oldest_age = (None if "pending_clock_unavailable" in reasons
                      else max((now_monotonic - oldest for oldest, _ in pending_times), default=None))
        if occupancy >= 1.0:
            reasons.add("budget_exhausted")
        if any(sample.manual_recovery_required for sample in active):
            reasons.add("manual_recovery")
        if any(sample.admission_blocked_reason is not None for sample in active):
            reasons.add("admission_blocked")
        if any(not sample.writer_alive for sample in active):
            reasons.add("writer_stopped")
        blocked = bool(reasons)
        if occupancy >= 0.8:
            reasons.add("occupancy_high")
        if overdue is not None and overdue >= 2.0:
            reasons.add("stage_overdue")
        pending_recovery = sum(sample.pending_recovery for sample in active)
        recovering = occupancy <= 0.5 and overdue is not None and overdue < 1.0 and pending_recovery == 0
        if not blocked and self._last_checked is not None and now_monotonic - self._last_checked < 1.0:
            # Only a full tick can relax a block or count a healthy observation.
            # A fresh failure must still interrupt recovery immediately.
            assert self._last_decision is not None
            previous = self._last_decision.state
            if previous == "PERSISTENCE_BLOCKED" or (not reasons and (previous == "NORMAL" or recovering)):
                return self._last_decision
        if blocked:
            state = "PERSISTENCE_BLOCKED"
            self._normal_confirmations = 0
        elif reasons:
            state = "PRESSURED"
            self._normal_confirmations = 0
        elif self._last_decision is not None and self._last_decision.state != "NORMAL":
            self._normal_confirmations = self._normal_confirmations + 1 if recovering else 0
            state = "NORMAL" if self._normal_confirmations >= 3 else "PRESSURED"
            if state == "PRESSURED":
                reasons.add("normal_recovery_confirmation")
        else:
            state = "NORMAL"
            self._normal_confirmations = 0
        self._last_checked = now_monotonic
        self._last_decision = StoragePressureDecision(state, availability, occupancy, overdue, oldest_age,
                                                      pending_recovery, self._normal_confirmations, tuple(sorted(reasons)))
        return self._last_decision


class StoragePressureMonitor:
    # Two missed one-second controller intervals invalidate published health.
    _STALE_AFTER_SECONDS = 2.0

    def __init__(self, sample_provider: Callable[[], Iterable[StoragePressureSample]], *,
                 wait_for_initial_probe: bool = False) -> None:
        self.sample_provider = sample_provider
        self._initial_probe = threading.Event() if wait_for_initial_probe else None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._controller = StoragePressureController()
        self._sampling_failure_count = 0
        self._decision = self._unavailable_decision("not_started")
        self._decision_at: float | None = None
        self._report_samples: tuple[StoragePressureSample, ...] | None = None

    def _unavailable_decision(self, reason: str) -> StoragePressureDecision:
        return StoragePressureDecision("PERSISTENCE_BLOCKED", "unknown", 0.0, None, None,
                                       0, 0, (reason,), self._sampling_failure_count)

    def initial_probe_completed(self) -> None:
        """Wake the first sample only. The signal never grants permission to write."""
        if self._initial_probe is not None:
            self._initial_probe.set()

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop.clear()
            self._decision = self._unavailable_decision("starting")
            # An owner can finish before start(). Even then, recovery from
            # startup unknown needs three independent healthy observations.
            self._controller = StoragePressureController(
                initial_block=self._decision if self._initial_probe is not None else None)
            self._decision_at = None
            self._report_samples = None
            self._thread = threading.Thread(target=self._run, name="storage-pressure-controller", daemon=True)
            self._thread.start()
            return True

    def _run(self) -> None:
        try:
            # Do not spend the first one-second interval evaluating an image
            # destination while its owner is still opening it. A slow or lost
            # probe cannot silence monitoring of the other destinations.
            if self._initial_probe is not None:
                self._initial_probe.wait(1.0)
            while not self._stop.is_set():
                started = time.monotonic()
                next_check = started + 1.0
                report_samples = None
                try:
                    samples = tuple(self.sample_provider())
                    sampled_at = time.monotonic()
                    if sampled_at - started >= self._STALE_AFTER_SECONDS:
                        with self._lock:
                            self._sampling_failure_count += 1
                        decision = self._controller.mark_unavailable(now_monotonic=sampled_at, reason="sampling_stale")
                    else:
                        decision = self._controller.evaluate(samples, now_monotonic=sampled_at)
                        # The controller guards the interval between completed
                        # samples. A shorter second read must not reuse a decision.
                        next_check = sampled_at + 1.0
                        report_samples = tuple(sample for sample in samples if sample.active)
                except Exception:
                    with self._lock:
                        self._sampling_failure_count += 1
                    decision = self._controller.mark_unavailable(now_monotonic=started, reason="sampling_failed")
                with self._lock:
                    self._decision_at = started
                    self._decision = (self._unavailable_decision("monitor_stopping") if self._stop.is_set()
                                      else replace(decision, sampling_failure_count=self._sampling_failure_count))
                    self._report_samples = None if self._stop.is_set() else report_samples
                self._stop.wait(max(0.0, next_check - time.monotonic()))
        finally:
            with self._lock:
                if self._thread is threading.current_thread():
                    self._decision = self._unavailable_decision("monitor_stopped")
                    self._report_samples = None

    def snapshot(self) -> StoragePressureDecision:
        with self._lock:
            if self._report_is_stale_locked(time.monotonic()):
                return self._unavailable_decision("sampling_stale")
            return self._decision

    def _report_is_stale_locked(self, now: float) -> bool:
        return (not self._stop.is_set() and self._decision_at is not None
                and now - self._decision_at >= self._STALE_AFTER_SECONDS)

    def report(self) -> dict:
        with self._lock:
            now = time.monotonic()
            stale = self._report_is_stale_locked(now)
            decision = self._unavailable_decision("sampling_stale") if stale else self._decision
            samples = None if stale else self._report_samples
            age = now - self._decision_at if samples is not None and self._decision_at is not None else None
        return storage_pressure_report(decision, samples, age=age, now=now)

    def stop(self, timeout: float = 2.0) -> bool:
        with self._lock:
            thread = self._thread
            self._stop.set()
            if self._initial_probe is not None:
                self._initial_probe.set()
            self._decision = self._unavailable_decision("monitor_stopping" if thread else "monitor_stopped")
            self._report_samples = None
        if thread is None:
            return True
        thread.join(timeout=max(0.0, timeout))
        stopped = not thread.is_alive()
        if stopped:
            with self._lock:
                if self._thread is thread:
                    self._thread = None
        return stopped


def storage_pressure_report(decision: StoragePressureDecision | None = None,
                            samples: tuple[StoragePressureSample, ...] | None = None, *,
                            age: float | None = None, now: float = 0.0) -> dict:
    """Public values come from one published monitor turn, with no owner I/O."""
    samples = samples or ()
    destinations = []
    for sample in samples:
        key = sample.destination_key if re.fullmatch(r"[0-9a-f]{64}", sample.destination_key) else None
        generation = sample.config_generation if type(sample.config_generation) is int and sample.config_generation >= 0 else None
        clock_known = sample.clock_domain == clock_domain_id()
        due = finite_number(sample.stage_due_monotonic) if clock_known else None
        oldest = finite_number(sample.oldest_pending_monotonic) if clock_known else None
        known_stage = sample.has_pending and oldest is not None and due is not None and 0 <= oldest <= now and due >= oldest
        stage_due = due if known_stage else None
        error = sample.last_error_code
        output = sample.output_counts
        destinations.append({
            "sink_id": sample.sink_id, "config_generation": generation, "destination_key": key,
            "required_for_new_writes": sample.enabled,
            "current_storage_availability": (sample.availability if sample.availability == "blocked"
                                             or (key is not None and generation is not None and sample.availability == "available")
                                             else "unknown"),
            "pending_recovery": sample.pending_recovery, "manual_recovery_required": sample.manual_recovery_required,
            "pending_count": sample.pending_count, "pending_bytes": sample.pending_bytes,
            "probe_status": sample.probe_status if sample.probe_status in ("available", "blocked") else "unknown",
            "probe_checked_monotonic": finite_number(sample.probe_checked_monotonic) if clock_known else None,
            "last_probe_success_monotonic": finite_number(sample.last_probe_success_monotonic) if clock_known else None,
            "last_error_code": error if isinstance(error, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", error) else None,
            "clock_domain": sample.clock_domain if clock_known else None,
            "stage_due_monotonic": stage_due,
            "stage_overdue_seconds": max(0.0, now - stage_due) if stage_due is not None else None,
            "output_states": ({"contract_version": CURRENT_STATE_CONTRACT, "scope": output.scope,
                               "counts": dict(zip(CURRENT_OUTPUT_STATES, output.counts, strict=True)),
                               "counts_reconciled": output.reconciled} if output is not None else None),
        })
    availability = {destination["current_storage_availability"] for destination in destinations}
    pending_recovery = sum(sample.pending_recovery for sample in samples) if samples else None
    return {"contract_version": "STORAGE_PERSISTENCE_STATUS_V1",
            "current_storage_availability": ("blocked" if "blocked" in availability
                                             else "available" if availability == {"available"} else "unknown"),
            "pressure_state": decision.state if decision is not None else None,
            "pressure_reasons": list(decision.reasons) if decision is not None else [],
            "sampling_failure_count": decision.sampling_failure_count if decision is not None else None,
            "sample_age_seconds": age,
            "pending_recovery": pending_recovery,
            "destinations": destinations}
