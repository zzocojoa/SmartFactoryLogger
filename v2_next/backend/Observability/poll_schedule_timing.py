"""Bounded, opt-in timing for the SPOT poll and its shared asyncio loop."""
import asyncio
from collections import deque
import os
import threading
import time

from backend.Observability.health_clock import capture_health_clock


HEARTBEAT_SECONDS = 0.25
HISTORY_LIMIT = 96
_active_trace = None


class PollScheduleTrace:
    def __init__(self, loop):
        self.loop = loop
        self.tid = threading.get_native_id()
        self.native = capture_health_clock()
        self.heartbeat = deque(maxlen=HISTORY_LIMIT)
        self.poll = deque(maxlen=HISTORY_LIMIT)
        self.heartbeat_sequence = 0
        self.timer = None
        self._schedule(loop.time() + HEARTBEAT_SECONDS)

    def _schedule(self, expected):
        self.timer = self.loop.call_at(expected, self._beat, expected)

    def _beat(self, expected):
        observed = self.loop.time()
        self.heartbeat_sequence += 1
        self.heartbeat.append((self.heartbeat_sequence, round(expected * 1e9), round(observed * 1e9),
                               time.perf_counter_ns(), time.thread_time_ns()))
        # Do not issue catch-up callbacks after a stall.
        following = expected + HEARTBEAT_SECONDS
        self._schedule(following if following > observed else observed + HEARTBEAT_SECONDS)

    def mark(self, sequence, phase, expected):
        self.poll.append((sequence, phase, round(expected * 1e9), time.monotonic_ns(),
                          time.perf_counter_ns(), time.thread_time_ns()))

    def stop(self, _task):
        self.timer.cancel()

    def snapshot(self):
        if threading.get_native_id() != self.tid or self.native['status'] != 'OBSERVED':
            return None
        return {'schema': 'sfl-poll-schedule-v1', 'native': self.native,
                'snapshot_perf_ns': time.perf_counter_ns(),
                'heartbeat': list(self.heartbeat), 'poll': list(self.poll)}


def start_poll_schedule_trace():
    global _active_trace
    if os.environ.get('SFL_CAPTURE_POLL_SCHEDULE') != '1':
        return None
    loop = asyncio.get_running_loop()
    trace = PollScheduleTrace(loop)
    asyncio.current_task(loop=loop).add_done_callback(trace.stop)
    _active_trace = trace
    return trace


def snapshot_poll_schedule():
    return _active_trace.snapshot() if _active_trace is not None else None
