"""Bounded, metadata-only observation alongside an unchanged owned verification run."""
import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import psutil

MAX_BYTES = 128*1024*1024


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            result.update(block)
    return result.hexdigest()


def save(path, value):
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def selected_processes(current, previous):
    keys = set()
    for field in ('resident_bytes','private_commit_bytes'):
        rows = sorted((item for item in current if item[field] is not None),
            key=lambda item:item[field],reverse=True)[:12]
        keys.update((item['pid'],item['created_unix_seconds']) for item in rows)
    for item in current:
        key = (item['pid'],item['created_unix_seconds'])
        before = previous.get(key)
        private = item['private_commit_bytes']
        if private is not None and before is not None and before['private_commit_bytes'] is not None:
            if private-before['private_commit_bytes'] >= 128*1024*1024:
                keys.add(key)
    return [item for item in current if (item['pid'],item['created_unix_seconds']) in keys]


class Performance(ctypes.Structure):
    _fields_ = [('cb',wintypes.DWORD),
        *((name,ctypes.c_size_t) for name in ('CommitTotal','CommitLimit','CommitPeak','PhysicalTotal',
            'PhysicalAvailable','SystemCache','KernelTotal','KernelPaged','KernelNonpaged','PageSize')),
        *((name,wintypes.DWORD) for name in ('HandleCount','ProcessCount','ThreadCount'))]


class WindowsReadOnly:
    def __init__(self, pid, expected_birth):
        require(os.name == 'nt' and ctypes.sizeof(ctypes.c_void_p) == 8,'Windows x64 required')
        self.kernel = ctypes.WinDLL('kernel32',use_last_error=True)
        self.kernel.OpenProcess.argtypes = [wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE,wintypes.DWORD]
        self.kernel.WaitForSingleObject.restype = wintypes.DWORD
        self.kernel.GetProcessTimes.argtypes = [wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
        self.kernel.GetProcessTimes.restype = wintypes.BOOL
        self.kernel.GetCurrentProcess.restype = wintypes.HANDLE
        self.api = ctypes.WinDLL('psapi',use_last_error=True).GetPerformanceInfo
        self.api.argtypes = [ctypes.POINTER(Performance),wintypes.DWORD]
        self.api.restype = wintypes.BOOL
        self.handle = self.kernel.OpenProcess(0x1000|0x100000,False,pid)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self.birth = self.times()['created_filetime']
            require(self.birth == expected_birth,'Owner birth differs; PID reuse refused')
            require(self.wait(0) == 258,'Owner must be live before observation')
        except BaseException:
            self.close()
            raise

    def times(self, handle=None):
        values = [wintypes.FILETIME() for _ in range(4)]
        actual = self.handle if handle is None else handle
        if not self.kernel.GetProcessTimes(actual,*(ctypes.byref(value) for value in values)):
            raise ctypes.WinError(ctypes.get_last_error())
        return dict(zip(('created_filetime','exited_filetime','kernel_100ns','user_100ns'),
            ((value.dwHighDateTime<<32)|value.dwLowDateTime for value in values)))

    def wait(self, milliseconds):
        status = self.kernel.WaitForSingleObject(self.handle,milliseconds)
        require(status in (0,258),'Owner HANDLE wait failed')
        return status

    def snapshot(self):
        value = Performance()
        value.cb = ctypes.sizeof(value)
        if not self.api(ctypes.byref(value),ctypes.sizeof(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        host = {name:int(getattr(value,name)*value.PageSize) for name in
            ('CommitTotal','CommitLimit','CommitPeak','PhysicalTotal','PhysicalAvailable',
             'SystemCache','KernelTotal','KernelPaged','KernelNonpaged')}
        processes,errors = [],[]
        for pid in psutil.pids():
            try:
                process = psutil.Process(pid)
                memory = process.memory_info()
                processes.append(dict(pid=pid,created_unix_seconds=process.create_time(),name=process.name(),
                    resident_bytes=memory.rss,private_commit_bytes=getattr(memory,'private',None)))
            except (psutil.NoSuchProcess,psutil.AccessDenied) as error:
                errors.append(dict(pid=pid,error=type(error).__name__))
        return host,processes,errors

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def run(options):
    require(sys.flags.optimize == 0,'Nonoptimized observer required')
    require(0.5 <= options.seconds <= 90000 and 0.25 <= options.interval <= 5,'Observation bounds differ')
    require(1024 <= options.max_bytes <= MAX_BYTES,'Observation size bounds differ')
    source = Path(__file__).resolve()
    require(digest(source) == options.source_sha256,'Observer source SHA differs')
    require(not options.output.exists(),'Preserve existing observation directory')
    owner = WindowsReadOnly(options.owner_pid,options.owner_created_filetime)
    started = time.monotonic()
    count = size = 0
    reason = error = None
    created = False
    stream_hash = hashlib.sha256()
    previous = {}
    try:
        options.output.mkdir()
        created = True
        raw = options.output/'observations.jsonl'
        with raw.open('xb') as stream:
            next_sample = started
            while True:
                if (options.output/'stop.json').exists():
                    reason = 'OWNER_REQUESTED_OBSERVATION_END_UNVALIDATED'
                    break
                if owner.wait(0) == 0:
                    reason = 'ORIGINAL_OWNER_EXITED'
                    break
                require(time.monotonic()-started < options.seconds,'Observation deadline reached')
                if time.monotonic() < next_sample:
                    owner.wait(min(250,max(1,int((next_sample-time.monotonic())*1000))))
                    continue
                before = datetime.now(timezone.utc).isoformat()
                host,current,errors = owner.snapshot()
                row = dict(sequence=count,utc_before=before,utc_after=datetime.now(timezone.utc).isoformat(),
                    elapsed_seconds=time.monotonic()-started,host=host,processes=selected_processes(current,previous),
                    observed_process_count=len(current),errors=errors,sequence_not_atomic=True)
                encoded = (json.dumps(row,separators=(',',':'))+'\n').encode('utf-8')
                require(size+len(encoded) <= options.max_bytes,'Observation size cap reached')
                stream.write(encoded)
                stream.flush()
                stream_hash.update(encoded)
                size += len(encoded)
                count += 1
                previous = {(item['pid'],item['created_unix_seconds']):item for item in current}
                if count == 1:
                    os.fsync(stream.fileno())
                    save(options.output/'ready.json',dict(observer_pid=os.getpid(),owner_pid=options.owner_pid,
                        observer_created_filetime=owner.times(owner.kernel.GetCurrentProcess())['created_filetime'],
                        observer_parent_pid=os.getppid(),owner_created_filetime=owner.birth,
                        source_sha256=options.source_sha256,metadata_only=True))
                next_sample = time.monotonic()+min(options.interval,1 if host['PhysicalAvailable'] < 8*1024**3 else options.interval)
            os.fsync(stream.fileno())
    except BaseException as failure:
        if not created:
            raise
        error = type(failure).__name__+': '+str(failure)
    finally:
        try:
            times = owner.times()
        except Exception as failure:
            times = None
            error = repr(failure)
        finally:
            owner.close()
    require(created,'Observation output was not created')
    source_unchanged = digest(source) == options.source_sha256
    result = dict(schema='sfl-owned-host-observation-v1',status='OBSERVED' if error is None and source_unchanged else 'INCOMPLETE',
        reason=reason,errors=[] if error is None else [error],source_unchanged=source_unchanged,
        owner_pid=options.owner_pid,owner_times=times,observer_pid=os.getpid(),snapshots=count,bytes=size,
        elapsed_seconds=time.monotonic()-started,seconds=options.seconds,interval=options.interval,max_bytes=options.max_bytes,
        source_sha256=options.source_sha256,observations_sha256=stream_hash.hexdigest(),
        metadata_only=True,other_processes_changed=False,model_verdict='NOT_EVALUATED',sequence_not_atomic=True)
    save(options.output/'result.json',result)
    print(json.dumps(result),flush=True)
    return 0 if result['status'] == 'OBSERVED' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--owner-pid',type=int,required=True)
    parser.add_argument('--owner-created-filetime',type=int,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--source-sha256',required=True)
    parser.add_argument('--seconds',type=float,required=True)
    parser.add_argument('--interval',type=float,default=5)
    parser.add_argument('--max-bytes',type=int,default=MAX_BYTES)
    raise SystemExit(run(parser.parse_args()))
