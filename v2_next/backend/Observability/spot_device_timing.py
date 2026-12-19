"""Opt-in, bounded SPOT worker and device-gate timestamps for a field trial."""
from collections import deque
from contextlib import asynccontextmanager
from contextvars import ContextVar
from functools import wraps
from itertools import count, islice
import os
from threading import Lock, get_native_id
from time import perf_counter_ns

from .save_resume_trace import mark_save_resume


ENABLED = os.environ.get('SFL_FIELD_SPOT_STAGES') == '1'
LEGACY_LIMIT = 192
LIMIT = 2048
CURSOR_HEADER = 'X-SFL-Spot-Stages-After'
KINDS = ('image', 'temperature', 'internal_temperature', 'diagnostic', 'control', 'connection_test')
PHASES = ('begin', 'failed', 'end', 'gate_try', 'gate_acquire', 'gate_release', 'queued',
          'worker_start', 'lease_try', 'lease_acquired', 'connect_start', 'connect_end',
          'request_sent', 'headers_read', 'body_read', 'worker_done', 'worker_failed',
          'loop_resume', 'image_received', 'save_enter', 'save_exit',
          'save_submit', 'save_worker_start', 'save_worker_done', 'save_config_try', 'save_config_acquire',
          'save_account_try', 'save_account_acquire', 'save_prepare_start', 'save_prepare_done', 'save_queue_start', 'save_queue_done')
_KIND_CODES = {name: index for index, name in enumerate(KINDS)}
_PHASE_CODES = {name: index for index, name in enumerate(PHASES)}
_request_ids = count(1)
_scope = ContextVar('spot_field_timing_scope', default=None)
_history = deque(maxlen=LIMIT)
_lock = Lock()
_sequence = 0


def current():
    return _scope.get() if ENABLED else None


def mark(scope, phase, reference=0):
    if scope is None:
        return
    global _sequence
    with _lock:
        _sequence += 1
        _history.append((_sequence, scope[0], scope[1], phase, perf_counter_ns(), get_native_id(), reference))
    if scope[1] == 'image' and phase in ('save_worker_done', 'save_exit'):
        mark_save_resume(scope[0], 'D' if phase == 'save_worker_done' else 'R')


def observe(kind):
    def decorate(function):
        if not ENABLED:
            return function

        @wraps(function)
        async def observed(*args, **kwargs):
            actual_kind = kwargs['request_kind'].value if 'request_kind' in kwargs else kind
            scope = (next(_request_ids), actual_kind)
            token = _scope.set(scope)
            mark(scope, 'begin')
            try:
                return await function(*args, **kwargs)
            except BaseException:
                mark(scope, 'failed')
                raise
            finally:
                mark(scope, 'end')
                _scope.reset(token)
        return observed
    return decorate


@asynccontextmanager
async def _observe_gate(lock, scope):
    mark(scope, 'gate_try')
    async with lock:
        mark(scope, 'gate_acquire')
        try:
            yield
        finally:
            mark(scope, 'gate_release')


def gate(lock):
    scope = current()
    return _observe_gate(lock, scope) if scope is not None else lock


def snapshot(cursor: str | None = None):
    if not ENABLED:
        return None
    if cursor is not None and (not 1 <= len(cursor) <= 18 or not cursor.isascii() or not cursor.isdigit()):
        return None
    with _lock:
        stamp = perf_counter_ns()
        if cursor is None:
            rows = list(islice(reversed(_history), LEGACY_LIMIT))
        else:
            after = int(cursor)
            rows = []
            for row in reversed(_history):
                if row[0] <= after:
                    break
                rows.append(row)
    rows.reverse()
    if cursor is None:
        return {'version': 1, 'stamp_ns': stamp, 'rows': rows}
    return {
        'version': 2, 'stamp_ns': stamp, 'first_seq': rows[0][0] if rows else 0,
        'kinds': KINDS, 'phases': PHASES,
        'rows': [(request, _KIND_CODES[kind]*len(PHASES)+_PHASE_CODES[phase], stamp-timestamp, thread, reference)
                 for _, request, kind, phase, timestamp, thread, reference in rows],
    }
