"""Use bounded, unmodified same-HANDLE observations; never repair counters."""
import gc
import importlib.util
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

from artifact_inventory_scan import use_candidate_inventory
import rehash_contract as k
from native_artifact_policy import use_artifact_cap

SOURCE = k.c.DESKTOP/'IDXGATE_20261118_3f7a80c2/r2/consistent_memory.py'
spec = importlib.util.spec_from_file_location('qualified_consistent_memory', SOURCE)
qualified = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qualified)


def _timed_memory_read(read_raw, classify, verify_identity, save_record):
    """Keep automatic GC outside the unchanged qualified 50ms acquisition.

    This controller has one sampler and no concurrent GC configuration writer.
    Restore its prior GC state before persistence, including failure records;
    the outer finally also restores it when acquisition cannot reach that call.
    Actual lateness still fails the original helper. Only the clock's precision
    and avoidable automatic collection inside its timed callbacks change.
    """
    restore_pending = gc.isenabled()

    def restore_gc():
        nonlocal restore_pending
        if restore_pending:
            gc.enable()
            restore_pending = False

    def persist(value):
        restore_gc()
        save_record(value)

    try:
        if restore_pending:
            gc.disable()
        return qualified.read_consistent_memory(read_raw, classify,
            verify_identity, persist, clock=time.perf_counter)
    finally:
        restore_gc()


class MemoryCapture:
    def __init__(self, native, folder):
        self.native, self.folder = native, folder
        self.original = native.process_memory_info
        self.sequence = 0
        self.kernel = k.p.runtime.process_kernel()
        k.require(not getattr(self.original, '_candidate_consistency', False), 'Nested memory capture')

    def __enter__(self):
        def observe(handle):
            identity = k.c.read(self.folder/'owned-process.json')
            self.sequence += 1
            identities = []
            def verify():
                times = self.native.process_times(SimpleNamespace(_handle=handle))
                pid = self.kernel.GetProcessId(handle)
                k.require(pid == identity['pid'] and times['created'] == identity['created_filetime'],
                    'Held memory observation identity changed')
                identities.append(dict(pid=pid, times=times))
            def record(value):
                retry = None
                if len(value['attempts']) > 1 or value['status'] != 'SELECTED':
                    value.update(pid=identity['pid'], created_filetime=identity['created_filetime'],
                        observation_sequence=self.sequence, identity_observations=identities)
                    retry = self.folder/('memory-requery-'+str(self.sequence)+'.json')
                    k.save(retry, value)
                entry = dict(sequence=self.sequence,pid=identity['pid'],created_filetime=identity['created_filetime'],
                    status=value['status'],attempt_count=len(value['attempts']),selected_index=value['selected_index'],
                    raw=value['attempts'][-1]['raw'] if value['attempts'] else None,
                    identity_observations=identities,retry_file=retry.name if retry else None,
                    retry_sha256=k.sha(retry) if retry else None)
                ledger = self.folder/'memory-observation-ledger.jsonl'
                with ledger.open('xb' if self.sequence == 1 else 'ab') as stream:
                    stream.write((json.dumps(entry,separators=(',',':'))+'\n').encode('utf-8'))
                    stream.flush()
                    os.fsync(stream.fileno())
            return _timed_memory_read(lambda:self.original(handle),
                lambda raw:self.native.owned_memory_issues(raw, k.POLICY['resident_cap_bytes'], k.POLICY['private_commit_cap_bytes']),
                verify, record)
        observe._candidate_consistency = True
        self.native.process_memory_info = observe
        return self

    def __exit__(self, *error):
        self.native.process_memory_info = self.original


def phase(native, old, work, plan, digest, name, budget, resources, base, previous):
    k.require((name in ('flags','sizing') and budget == 30)
        or (name in k.CASES and budget == k.CASES[name]['seconds']), 'Fixed candidate phase budget required')
    k.save(work/(name+'-closure-before.json'), k.closure(plan, digest))
    argv = k.arguments(plan, old, work, name)
    k.require(argv[0] in old['files'] and k.sha(argv[0]) == old['files'][argv[0]], 'Pinned Java required')
    original, retained = native.stop_own, []
    result, failure = None, None
    def stop(process):
        if not any(process is held for held in retained):
            retained.append(process)
        return original(process)
    native.stop_own = stop
    try:
        with use_artifact_cap(native, k.artifact_cap_gib(name)), use_candidate_inventory(native), MemoryCapture(native, work/name):
            result = k.p.native_envelope._run_java(native, old, argv[1:], work, name, budget,
                resources, base, previous, k.POLICY)
    except Exception as error:
        failure = error
    finally:
        native.stop_own = original
    held = dict(available=False, errors=[])
    try:
        k.require(len(retained) == 1 and retained[0].poll() is not None, 'One terminated owned child required')
        process = retained[0]
        held.update(available=True, pid=process.pid, actual_exit=process.returncode,
            times=native.process_times(process), memory=native.process_memory_info(process._handle))
    except Exception as error:
        held['errors'].append(repr(error))
    finally:
        retained.clear()
    k.save(work/name/'final-held-memory.json', held)
    k.save(work/(name+'-closure-after.json'), k.closure(plan, digest))
    if failure:
        raise failure
    k.require(held['available'] and held['errors'] == [] and held['actual_exit'] == 0
        and result[0]['actual_java_exit'] == 0 and result[0]['reason'] is None, 'Candidate child did not complete')
    folders = [work/name]
    if name in k.CASES:
        folders.append(work/('index-'+name))
    inventory = {str(path.relative_to(work)):k.sha(path) for folder in folders
                 for path in sorted(Path(folder).rglob('*')) if path.is_file()}
    k.save(work/(name+'-evidence-inventory.json'),
           dict(observed_unix_ns=time.time_ns(),files=inventory))
    return result
