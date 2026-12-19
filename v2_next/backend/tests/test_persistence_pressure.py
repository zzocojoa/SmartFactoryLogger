from dataclasses import replace
import threading
import time
import unittest

from backend.FacilityData.persistence_pressure import (
    StoragePressureController, StoragePressureMonitor, StoragePressureSample, storage_pressure_report,
)


class StoragePressureTests(unittest.TestCase):
    def sample(self, **changes):
        baseline = StoragePressureSample("image_jpeg", 1, "destination-A", True, "available",
                                         count_limit=128, byte_limit=128 * 1024**2, spool_limit=64 * 1024**2)
        return replace(baseline, **changes)

    def test_public_report_retains_blocked_previous_destination_and_stage_deadline(self):
        previous = self.sample(config_generation=1, destination_key="a" * 64, enabled=False, availability="blocked",
                               pending_recovery=2, oldest_pending_monotonic=90., stage_due_monotonic=95.,
                               probe_status="available", probe_checked_monotonic=99., last_error_code="PermissionError")
        current = self.sample(config_generation=2, destination_key="b" * 64, probe_status="unknown")
        report = storage_pressure_report(samples=(previous, current), age=0.1, now=100.)
        self.assertEqual(report["current_storage_availability"], "blocked")
        self.assertEqual(report["pending_recovery"], 2)
        old, new = report["destinations"]
        self.assertEqual((old["config_generation"], old["destination_key"], old["stage_overdue_seconds"]), (1, "a" * 64, 5.))
        self.assertFalse(old["required_for_new_writes"])
        self.assertEqual(old["probe_status"], "available")
        self.assertEqual(old["last_error_code"], "PermissionError")
        self.assertIsNone(new["stage_due_monotonic"])
        self.assertEqual(storage_pressure_report()["current_storage_availability"], "unknown")

    def test_unbound_required_destination_cannot_be_healthy(self):
        for changes in ({"config_generation": None}, {"config_generation": -1},
                        {"config_generation": True}, {"destination_key": ""}):
            with self.subTest(changes=changes):
                unbound = self.sample(**changes)
                decision = StoragePressureController().evaluate([unbound], now_monotonic=100.0)
                self.assertEqual(decision.state, "PERSISTENCE_BLOCKED",
                                 "unbound required destination was treated as healthy")
                self.assertEqual(decision.current_storage_availability, "unknown")
                self.assertIn("destination_binding_unavailable", decision.reasons)
                excluded = StoragePressureController().evaluate([replace(unbound, enabled=False)],
                                                                 now_monotonic=100.0)
                self.assertEqual(excluded.state, "NORMAL")
        bound = StoragePressureController().evaluate([self.sample(config_generation=0)], now_monotonic=100.0)
        self.assertEqual(bound.state, "NORMAL")
        blocked = StoragePressureController().evaluate(
            [self.sample(config_generation=None), self.sample(availability="blocked")], now_monotonic=100.0)
        self.assertEqual(blocked.current_storage_availability, "blocked")

    def test_unknown_active_sink_blocks_with_an_empty_queue(self):
        sample = self.sample(availability="unknown")
        decision = StoragePressureController().evaluate([sample], now_monotonic=100.0)
        self.assertEqual(decision.state, "PERSISTENCE_BLOCKED")
        self.assertEqual(decision.current_storage_availability, "unknown")
        self.assertIn("storage_unknown", decision.reasons)
        excluded = StoragePressureController().evaluate([replace(sample, enabled=False)], now_monotonic=100.0)
        self.assertEqual(excluded.state, "NORMAL")
        self.assertEqual(excluded.current_storage_availability, "available")

    def test_disabled_sink_retains_manual_recovery_without_pending_counts(self):
        controller = StoragePressureController()
        previous = self.sample(enabled=False, availability='blocked', manual_recovery_required=True,
                               writer_alive=False)
        current = self.sample(config_generation=2, destination_key='destination-B')
        for now in (100.0, 101.0, 102.0, 103.0):
            decision = controller.evaluate([previous, current], now_monotonic=now)
            self.assertEqual(decision.state, 'PERSISTENCE_BLOCKED',
                             'disabled unresolved destination was excluded from pressure control')
            self.assertEqual(decision.current_storage_availability, 'blocked')
            self.assertIn('manual_recovery', decision.reasons)
            self.assertIn('writer_stopped', decision.reasons)
            self.assertNotIn('pending_clock_unavailable', decision.reasons)
            self.assertEqual(decision.normal_confirmations, 0)
        resolved = replace(previous, manual_recovery_required=False, availability='unknown')
        for now, expected in ((104.0, 'PRESSURED'), (105.0, 'PRESSURED'), (106.0, 'NORMAL')):
            decision = controller.evaluate([resolved, current], now_monotonic=now)
            self.assertEqual(decision.state, expected)
            self.assertEqual(decision.current_storage_availability, 'available')
            self.assertNotIn('manual_recovery', decision.reasons)

    def test_pressure_uses_capacity_and_stage_overdue(self):
        baseline = self.sample(count_limit=100, byte_limit=100, spool_limit=100,
                               pending_count=1, oldest_pending_monotonic=0.0, stage_due_monotonic=101.0)
        cases = (
            ({"pending_count": 80}, "PRESSURED", "occupancy_high"),
            ({"pending_count": 79}, "NORMAL", None),
            ({"pending_count": 100}, "PERSISTENCE_BLOCKED", "budget_exhausted"),
            ({"pending_bytes": 80}, "PRESSURED", "occupancy_high"),
            ({"pending_bytes": 101}, "PERSISTENCE_BLOCKED", "budget_exhausted"),
            ({"spool_bytes": 80}, "PRESSURED", "occupancy_high"),
            ({"spool_bytes": 100}, "PERSISTENCE_BLOCKED", "budget_exhausted"),
            ({"stage_due_monotonic": 98.0}, "PRESSURED", "stage_overdue"),
            ({"stage_due_monotonic": 98.01}, "NORMAL", None),
            ({"manual_recovery_required": True}, "PERSISTENCE_BLOCKED", "manual_recovery"),
            ({"writer_alive": False}, "PERSISTENCE_BLOCKED", "writer_stopped"),
        )
        for changes, expected, reason in cases:
            with self.subTest(changes=changes):
                decision = StoragePressureController().evaluate([replace(baseline, **changes)], now_monotonic=100.0)
                self.assertEqual(decision.state, expected)
                self.assertEqual(decision.oldest_pending_age_seconds, 100.0)
                self.assertEqual(decision.max_stage_overdue_seconds,
                                 max(0.0, 100.0 - changes.get("stage_due_monotonic", 101.0)))
                if reason:
                    self.assertIn(reason, decision.reasons)
        scheduled = StoragePressureController().evaluate([baseline], now_monotonic=100.0)
        self.assertEqual(scheduled.state, "NORMAL")
        self.assertEqual(scheduled.max_stage_overdue_seconds, 0.0)
        self.assertEqual(scheduled.max_occupancy_ratio, 0.01)

    def test_normal_recovery_requires_three_control_ticks_with_continuing_pending(self):
        controller = StoragePressureController()
        healthy = self.sample(count_limit=100, pending_count=1, oldest_pending_monotonic=0.0,
                              stage_due_monotonic=200.0)
        self.assertEqual(controller.evaluate([replace(healthy, availability="unknown")], now_monotonic=100.0).state,
                         "PERSISTENCE_BLOCKED")
        first = controller.evaluate([healthy], now_monotonic=101.0)
        self.assertEqual(first.state, "PRESSURED")
        self.assertEqual(first.normal_confirmations, 1)
        for now in (101.0, 101.1, 101.5, 101.999):
            self.assertEqual(controller.evaluate([healthy], now_monotonic=now), first)
        self.assertEqual(controller.evaluate([healthy], now_monotonic=102.0).normal_confirmations, 2)
        normal = controller.evaluate([healthy], now_monotonic=103.0)
        self.assertEqual(normal.state, "NORMAL")
        self.assertEqual(normal.normal_confirmations, 3)
        self.assertEqual(normal.oldest_pending_age_seconds, 103.0)

        timeline = (
            (104.0, replace(healthy, pending_count=80), "PRESSURED", 0),
            (105.0, replace(healthy, pending_count=60), "PRESSURED", 0),
            (106.0, healthy, "PRESSURED", 1),
            (107.0, replace(healthy, stage_due_monotonic=106.0), "PRESSURED", 0),
            (108.0, healthy, "PRESSURED", 1),
            (109.0, replace(healthy, pending_recovery=1), "PRESSURED", 0),
            (110.0, healthy, "PRESSURED", 1),
            (111.0, healthy, "PRESSURED", 2),
            (112.0, healthy, "NORMAL", 3),
        )
        for now, sample, expected, count in timeline:
            with self.subTest(now=now):
                decision = controller.evaluate([sample], now_monotonic=now)
                self.assertEqual(decision.state, expected)
                self.assertEqual(decision.normal_confirmations, count)

    def test_early_sample_catches_overdue_write_without_promoting_recovery(self):
        row = self.sample(pending_count=1, oldest_pending_monotonic=81272.968,
                          stage_due_monotonic=81273.968)
        controller = StoragePressureController()
        first = controller.evaluate([row], now_monotonic=81275.906)
        self.assertEqual(first.state, "NORMAL")
        delayed = controller.evaluate([row], now_monotonic=81276.890)
        self.assertEqual(delayed.state, "PRESSURED")
        self.assertEqual(delayed.reasons, ("stage_overdue",))
        self.assertAlmostEqual(delayed.max_stage_overdue_seconds, 2.922)
        healthy = self.sample()
        for offset, count in ((0.9, 0), (1, 1), (1.9, 1), (2, 2), (2.9, 2), (3, 3)):
            result = controller.evaluate([healthy], now_monotonic=81276.890 + offset)
            self.assertEqual(result.normal_confirmations, count)
            self.assertEqual(result.state, "NORMAL" if count == 3 else "PRESSURED")

    def test_early_deadline_uses_current_sample_and_blocked_takes_priority(self):
        row = self.sample(pending_count=1, oldest_pending_monotonic=98.0, stage_due_monotonic=99.0)
        for now, sample, state in (
            (100.999, row, "NORMAL"),
            (101.0, row, "PRESSURED"),
            (101.001, row, "PRESSURED"),
            (101.001, self.sample(), "NORMAL"),
            (101.001, replace(row, writer_alive=False), "PERSISTENCE_BLOCKED"),
            (101.001, replace(row, clock_domain="foreign"), "PERSISTENCE_BLOCKED"),
            (101.001, replace(row, pending_count=128), "PERSISTENCE_BLOCKED"),
            (100.999, replace(row, pending_count=103), "PRESSURED"),
        ):
            with self.subTest(now=now, state=state):
                controller = StoragePressureController()
                controller.evaluate([row], now_monotonic=100.5)
                self.assertEqual(controller.evaluate([sample], now_monotonic=now).state, state)
        controller = StoragePressureController()
        blocked = controller.mark_unavailable(now_monotonic=100.5, reason="sampling_failed")
        self.assertIs(controller.evaluate([row], now_monotonic=101.0), blocked)

    def test_early_bad_sample_breaks_the_three_consecutive_confirmations(self):
        for sample in (
            self.sample(pending_count=1, oldest_pending_monotonic=10.0, stage_due_monotonic=11.5),
            self.sample(pending_recovery=1, oldest_pending_monotonic=11.0, stage_due_monotonic=13.0),
            self.sample(pending_count=65, oldest_pending_monotonic=11.0, stage_due_monotonic=13.0),
        ):
            with self.subTest(sample=sample):
                controller = StoragePressureController()
                controller.mark_unavailable(now_monotonic=10, reason="starting")
                controller.evaluate([self.sample()], now_monotonic=11)
                self.assertEqual(controller.evaluate([self.sample()], now_monotonic=12).normal_confirmations, 2)
                reset = controller.evaluate([sample], now_monotonic=12.5)
                self.assertEqual((reset.state, reset.normal_confirmations), ("PRESSURED", 0))
                self.assertEqual(controller.evaluate([self.sample()], now_monotonic=13).normal_confirmations, 0)
                for i in (1, 2, 3):
                    tick = controller.evaluate([self.sample()], now_monotonic=12.5 + i)
                    self.assertEqual(tick.normal_confirmations, i)
                    self.assertEqual(tick.state, "NORMAL" if i == 3 else "PRESSURED")

    def test_foreign_clock_or_missing_deadline_blocks_recovery(self):
        valid = self.sample(pending_count=1, oldest_pending_monotonic=99.0, stage_due_monotonic=100.0)
        for changes in ({"clock_domain": "other-process"}, {"stage_due_monotonic": None},
                        {"oldest_pending_monotonic": None}, {"stage_due_monotonic": float("nan")}):
            with self.subTest(changes=changes):
                decision = StoragePressureController().evaluate([replace(valid, **changes)], now_monotonic=100.0)
                self.assertEqual(decision.state, "PERSISTENCE_BLOCKED")
                self.assertIsNone(decision.max_stage_overdue_seconds)
                self.assertIsNone(decision.oldest_pending_age_seconds)
                self.assertIn("pending_clock_unavailable", decision.reasons)
        normal = StoragePressureController().evaluate([valid], now_monotonic=100.0)
        self.assertEqual(normal.state, "NORMAL")
        self.assertEqual(normal.max_stage_overdue_seconds, 0.0)
        self.assertEqual(normal.oldest_pending_age_seconds, 1.0)

    def test_monitor_evaluates_without_ui_and_owns_one_thread(self):
        first_sample = threading.Event()
        sample_lock = threading.Lock()
        current = self.sample(availability="unknown")
        calls = []

        def sample_provider():
            with sample_lock:
                calls.append((time.monotonic(), threading.get_ident()))
                result = current
            first_sample.set()
            return [result]

        monitor = StoragePressureMonitor(sample_provider)
        try:
            monitor.start()
            self.assertTrue(first_sample.wait(2.0), "monitor never sampled without a UI request")
            deadline = time.monotonic() + 2.0
            while "storage_unknown" not in monitor.snapshot().reasons and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertIn("storage_unknown", monitor.snapshot().reasons)
            self.assertFalse(monitor.start(), "a second evaluator thread was started")
            with sample_lock:
                current = replace(current, availability="available")
                count = len(calls)
            for _ in range(100):
                self.assertEqual(monitor.snapshot().state, "PERSISTENCE_BLOCKED")
            with sample_lock:
                self.assertEqual(len(calls), count, "snapshot reads advanced the controller")
            started = time.monotonic()
            deadline = started + 5.0
            while monitor.snapshot().state != "NORMAL" and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(monitor.snapshot().state, "NORMAL")
            self.assertGreaterEqual(time.monotonic() - started, 2.0)
            with sample_lock:
                self.assertEqual(len({thread for _, thread in calls}), 1)
                self.assertNotEqual(calls[0][1], threading.get_ident())
                self.assertTrue(all(second[0] - first[0] >= 0.99 for first, second in zip(calls, calls[1:])))
        finally:
            self.assertTrue(monitor.stop(timeout=2.0))
        with sample_lock:
            stopped_count = len(calls)
        time.sleep(1.1)
        with sample_lock:
            self.assertEqual(len(calls), stopped_count)

    def test_monitor_failure_and_stop_do_not_retain_normal_decision(self):
        fail = threading.Event()
        failed = threading.Event()

        def sample_provider():
            if fail.is_set():
                failed.set()
                raise OSError("injected status sampling failure")
            return [self.sample()]

        def wait_for(monitor, state):
            deadline = time.monotonic() + 5.0
            while monitor.snapshot().state != state and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(monitor.snapshot().state, state)

        monitor = StoragePressureMonitor(sample_provider)
        try:
            self.assertTrue(monitor.start())
            wait_for(monitor, "NORMAL")
            fail.set()
            self.assertTrue(failed.wait(2.0))
            wait_for(monitor, "PERSISTENCE_BLOCKED")
            self.assertIn("sampling_failed", monitor.snapshot().reasons)
            count = monitor.snapshot().sampling_failure_count
            self.assertGreaterEqual(count, 1)
            fail.clear()
            restored = time.monotonic()
            wait_for(monitor, "NORMAL")
            self.assertGreaterEqual(time.monotonic() - restored, 2.0)
            self.assertEqual(monitor.snapshot().sampling_failure_count, count)
        finally:
            self.assertTrue(monitor.stop(timeout=2.0))
        self.assertEqual(monitor.snapshot().state, "PERSISTENCE_BLOCKED")
        self.assertIn("monitor_stopped", monitor.snapshot().reasons)
        self.assertGreaterEqual(monitor.snapshot().sampling_failure_count, 1)

    def test_disabled_generation_remains_active_until_its_pending_drains(self):
        controller = StoragePressureController()
        old = self.sample(enabled=False, availability="blocked", pending_count=1,
                          oldest_pending_monotonic=90.0, stage_due_monotonic=100.0)
        current = self.sample(config_generation=2, destination_key="destination-B")
        self.assertEqual(controller.evaluate([old, current], now_monotonic=100.0).state, "PERSISTENCE_BLOCKED")
        drained = replace(old, pending_count=0)
        for now, expected in ((101.0, "PRESSURED"), (102.0, "PRESSURED"), (103.0, "NORMAL")):
            self.assertEqual(controller.evaluate([drained, current], now_monotonic=now).state, expected)
        changed = replace(current, config_generation=3, destination_key="destination-C", availability="unknown")
        self.assertEqual(controller.evaluate([current, changed], now_monotonic=104.0).state, "PERSISTENCE_BLOCKED")

    def test_stalled_sampler_expires_normal_and_requires_recovery(self):
        block, entered, release = threading.Event(), threading.Event(), threading.Event()

        def sample_provider():
            if block.is_set():
                entered.set()
                if not release.wait(8.0):
                    raise TimeoutError("fixture sampler was not released")
            return [self.sample()]

        monitor = StoragePressureMonitor(sample_provider)
        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2.0
            while monitor.snapshot().state != "NORMAL" and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(monitor.snapshot().state, "NORMAL")
            block.set()
            self.assertTrue(entered.wait(2.0))
            deadline = time.monotonic() + 2.2
            while monitor.snapshot().state == "NORMAL" and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(monitor.snapshot().state, "PERSISTENCE_BLOCKED",
                             "stalled sampler retained a stale NORMAL decision")
            self.assertIn("sampling_stale", monitor.snapshot().reasons)
            report = monitor.report()
            self.assertEqual(report["current_storage_availability"], "unknown")
            self.assertEqual(report["pressure_reasons"], ["sampling_stale"])
            self.assertEqual(report["sampling_failure_count"], 0)
            self.assertIsNone(report["pending_recovery"])
            self.assertEqual(report["destinations"], [])
            self.assertFalse(monitor.start())
            # Let the blocked call itself exceed two controller intervals.
            time.sleep(max(0.0, deadline - time.monotonic()))
            release.set()
            deadline = time.monotonic() + 1.0
            while monitor.snapshot().sampling_failure_count == 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertGreaterEqual(monitor.snapshot().sampling_failure_count, 1)
            self.assertNotEqual(monitor.snapshot().state, "NORMAL")
            recovered_after = time.monotonic()
            deadline = recovered_after + 5.0
            while monitor.snapshot().state != "NORMAL" and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(monitor.snapshot().state, "NORMAL")
            self.assertGreaterEqual(time.monotonic() - recovered_after, 1.9)
        finally:
            release.set()
            self.assertTrue(monitor.stop(timeout=2.0))

    def test_monitor_stop_timeout_does_not_spawn_a_replacement(self):
        block = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def sample_provider():
            if block.is_set():
                entered.set()
                release.wait(5.0)
            return [self.sample()]

        monitor = StoragePressureMonitor(sample_provider)
        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2.0
            while monitor.snapshot().state != "NORMAL" and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(monitor.snapshot().state, "NORMAL")
            block.set()
            self.assertTrue(entered.wait(2.0))
            self.assertFalse(monitor.stop(timeout=0.01))
            self.assertEqual(monitor.snapshot().state, "PERSISTENCE_BLOCKED")
            self.assertIn("monitor_stopping", monitor.snapshot().reasons)
            self.assertFalse(monitor.start(), "a live sampling owner was replaced after a timeout")
        finally:
            release.set()
            self.assertTrue(monitor.stop(timeout=2.0))
        self.assertIn("monitor_stopped", monitor.snapshot().reasons)


class ImageStartupPressureTests(unittest.TestCase):
    def monitor(self, provider):
        monitor = StoragePressureMonitor(provider, wait_for_initial_probe=True)
        self.addCleanup(self.assert_stopped, monitor)
        return monitor

    def assert_stopped(self, monitor):
        self.assertTrue(monitor.stop())
        self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')

    def wait_for(self, monitor, condition):
        until = time.monotonic() + 4
        while time.monotonic() < until:
            decision = monitor.snapshot()
            if condition(decision):
                return decision
            time.sleep(0.005)
        self.fail(monitor.report())

    def test_early_probe_requires_three_confirmations_spaced_a_second_apart(self):
        samples = []

        def collect():
            samples.append(time.monotonic())
            return [StoragePressureSample('image_fact', 1, 'a'*64, True, 'available')]

        monitor = self.monitor(collect)
        monitor.initial_probe_completed()
        self.assertTrue(monitor.start())
        self.assertFalse(monitor.start())
        for count in (1, 2, 3):
            observed = self.wait_for(monitor, lambda decision: decision.normal_confirmations == count)
            self.assertEqual(observed.state, 'PRESSURED' if count < 3 else 'NORMAL')
            monitor.initial_probe_completed()
        self.assertEqual(len(samples), 3)
        for a, b in zip(samples, samples[1:]):
            self.assertGreaterEqual(b - a, .99)

    def test_signal_does_not_clear_other_failures_or_allow_stopped_publication(self):
        entered, release = threading.Event(), threading.Event()

        def collect():
            entered.set()
            if not release.wait(3):
                raise TimeoutError
            return [StoragePressureSample('image_fact', 2, 'a'*64, True, 'available'),
                    StoragePressureSample('temperature_fact', 1, 'b'*64, False, 'blocked',
                                          pending_recovery=1, manual_recovery_required=True)]

        monitor = self.monitor(collect)
        self.assertTrue(monitor.start())
        self.assertFalse(entered.wait(.025))
        self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
        monitor.initial_probe_completed()
        self.assertTrue(entered.wait(.8))
        release.set()
        decision = self.wait_for(monitor, lambda d: 'manual_recovery' in d.reasons)
        self.assertEqual(decision.state, 'PERSISTENCE_BLOCKED')
        self.assertEqual(decision.pending_recovery, 1)
        self.assertEqual(decision.normal_confirmations, 0)
        self.assertTrue(monitor.stop())
        monitor.initial_probe_completed()
        self.assertEqual(monitor.report()['destinations'], [])

    def test_missing_probe_samples_unknown_and_partial_failure_does_not_recover(self):
        monitor = self.monitor(lambda: [
            StoragePressureSample('image_fact', 1, 'a'*64, True, 'unknown'),
            StoragePressureSample('csv', 1, 'b'*64, True, 'available')])
        self.assertTrue(monitor.start())
        observed = self.wait_for(monitor, lambda d: 'storage_unknown' in d.reasons)
        self.assertEqual(observed.state, 'PERSISTENCE_BLOCKED')
        self.assertEqual(len(monitor.report()['destinations']), 2)

    def test_stop_cancels_unfinished_probe_before_sampling(self):
        called = threading.Event()
        monitor = self.monitor(lambda: called.set() or [])
        self.assertTrue(monitor.start())
        self.assertTrue(monitor.stop(timeout=.7))
        monitor.initial_probe_completed()
        self.assertFalse(called.is_set())


if __name__ == "__main__":
    unittest.main()
