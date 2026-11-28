"""Small selection regressions and actual Windows owner-lifetime boundaries."""
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

import psutil

SOURCE = Path(__file__).with_name('observe.py')
spec = importlib.util.spec_from_file_location('sfl_host_observer',SOURCE)
observer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(observer)
ROOT = Path(os.environ['SFL_HOST_OBSERVER_TEST_ROOT'])


def birth(handle=None):
    kernel = ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
    kernel.GetProcessTimes.restype = wintypes.BOOL
    values = [wintypes.FILETIME() for _ in range(4)]
    actual = kernel.GetCurrentProcess() if handle is None else handle
    if not kernel.GetProcessTimes(actual,*(ctypes.byref(value) for value in values)):
        raise ctypes.WinError(ctypes.get_last_error())
    return (values[0].dwHighDateTime<<32)|values[0].dwLowDateTime


def arguments(folder,owner=None,seconds=30,maximum=observer.MAX_BYTES,digest=None,born=None):
    return [sys.executable,'-X','utf8','-B',str(SOURCE),'--owner-pid',str(os.getpid() if owner is None else owner),
        '--owner-created-filetime',str(birth() if born is None else born),'--output',str(folder),
        '--source-sha256',observer.digest(SOURCE) if digest is None else digest,
        '--seconds',str(seconds),'--interval','0.25','--max-bytes',str(maximum)]


def wait_file(path,seconds=10):
    started = time.monotonic()
    while time.monotonic()-started < seconds:
        if path.exists():
            try:
                return json.loads(path.read_bytes())
            except json.JSONDecodeError:
                pass
        time.sleep(0.05)
    raise TimeoutError(str(path))


def fixture_parent(folder):
    observer.save(folder.parent/'fixture-owner.json',dict(pid=os.getpid(),created_filetime=birth()))
    with (folder.parent/'orphan-observer.stdout').open('xb') as out,(folder.parent/'orphan-observer.stderr').open('xb') as err:
        process = subprocess.Popen(arguments(folder),stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
    observer.save(folder.parent/'fixture-child.json',dict(pid=process.pid,created_filetime=birth(process._handle)))
    wait_file(folder/'ready.json')
    while not (folder.parent/'exit.now').exists():
        if process.poll() is not None:
            raise RuntimeError('Observer unexpectedly exited')
        time.sleep(0.05)
    os._exit(23)


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.folder = ROOT/self._testMethodName
        self.folder.mkdir()

    def run_child(self,argv):
        with (self.folder/'stdout.log').open('xb') as out,(self.folder/'stderr.log').open('xb') as err:
            result = subprocess.run(argv,stdout=out,stderr=err,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
        return result.returncode

    def process(self,pid,private,born=1):
        return dict(pid=pid,created_unix_seconds=born,name='fixture',resident_bytes=0,private_commit_bytes=private)

    def test_private_growth_outside_top_twelve(self):
        many = [self.process(pid,2*1024**3) for pid in range(1,15)]
        candidate = self.process(99,300*1024**2)
        previous = {(99,1):self.process(99,100*1024**2)}
        self.assertIn(candidate,observer.selected_processes([*many,candidate],previous))

    def test_pid_reuse_does_not_borrow_growth(self):
        many = [dict(self.process(pid,2*1024**3),resident_bytes=2*1024**3) for pid in range(1,15)]
        candidate = self.process(99,300*1024**2,born=2)
        self.assertNotIn(candidate,observer.selected_processes([*many,candidate],{(99,1):self.process(99,0)}))

    def test_unknown_private_memory_preserved(self):
        item = self.process(1,None)
        self.assertEqual(observer.selected_processes([item],{}),[item])
        self.assertIsNone(item['private_commit_bytes'])

    def test_streaming_digest(self):
        path = self.folder/'blob'
        data = b'bounded'*300000
        path.write_bytes(data)
        self.assertEqual(observer.digest(path),hashlib.sha256(data).hexdigest())

    def test_save_refuses_overwrite(self):
        path = self.folder/'evidence.json'
        observer.save(path,{'original':True})
        original = path.read_bytes()
        with self.assertRaises(FileExistsError):
            observer.save(path,{'replacement':True})
        self.assertEqual(original,path.read_bytes())

    def test_normal_stop_preserves_live_owner(self):
        output = self.folder/'observation'
        argv = arguments(output)
        with (self.folder/'stdout.log').open('xb') as out,(self.folder/'stderr.log').open('xb') as err:
            process = subprocess.Popen(argv,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            ready = wait_file(output/'ready.json')
            self.assertEqual(ready['owner_created_filetime'],birth())
            observer.save(output/'stop.json',{'requested':True})
            self.assertEqual(process.wait(timeout=10),0)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
        value = wait_file(output/'result.json')
        self.assertEqual(value['status'],'OBSERVED')
        self.assertEqual(value['owner_times']['exited_filetime'],0)
        self.assertFalse(value['other_processes_changed'])
        self.assertEqual(value['model_verdict'],'NOT_EVALUATED')

    def test_owner_exit_stops_observer(self):
        output = self.folder/'observation'
        parent = subprocess.Popen([sys.executable,'-X','utf8','-B',str(Path(__file__)),'--fixture-parent',str(output)],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        held = None
        held_owner = None
        try:
            ready = wait_file(output/'ready.json')
            witness = wait_file(self.folder/'fixture-child.json')
            self.assertTrue(ready['observer_pid'] == witness['pid'] or ready['observer_parent_pid'] == witness['pid'])
            held = observer.WindowsReadOnly(ready['observer_pid'],ready['observer_created_filetime'])
            parent_witness = wait_file(self.folder/'fixture-owner.json')
            self.assertEqual(ready['owner_pid'],parent_witness['pid'])
            self.assertTrue(parent_witness['pid'] == parent.pid or psutil.Process(parent_witness['pid']).ppid() == parent.pid)
            held_owner = observer.WindowsReadOnly(parent_witness['pid'],parent_witness['created_filetime'])
            parent_birth = parent_witness['created_filetime']
            self.assertEqual(ready['owner_created_filetime'],parent_birth)
            observer.save(self.folder/'exit.now',{'requested':True})
            self.assertEqual(parent.wait(timeout=10),23)
            value = wait_file(output/'result.json')
            self.assertEqual(value['status'],'OBSERVED')
            self.assertEqual(value['reason'],'ORIGINAL_OWNER_EXITED')
            self.assertEqual(value['owner_times']['created_filetime'],parent_birth)
            self.assertGreater(value['owner_times']['exited_filetime'],parent_birth)
            self.assertEqual(held_owner.wait(5000),0)
            self.assertEqual(held.wait(5000),0)
        finally:
            if held_owner is not None:
                held_owner.close()
            if held is not None:
                held.close()
            if parent.poll() is None:
                parent.terminate()
                parent.wait(timeout=10)

    def test_deadline_is_incomplete(self):
        output = self.folder/'observation'
        self.assertEqual(self.run_child(arguments(output,seconds=0.5)),1)
        self.assertEqual(wait_file(output/'result.json')['status'],'INCOMPLETE')

    def test_size_cap_is_incomplete(self):
        output = self.folder/'observation'
        self.assertEqual(self.run_child(arguments(output,maximum=1024)),1)
        self.assertEqual(wait_file(output/'result.json')['snapshots'],0)
        self.assertFalse((output/'ready.json').exists())

    def test_existing_directory_untouched(self):
        output = self.folder/'observation'
        output.mkdir()
        witness = output/'original'
        witness.write_bytes(b'preserve')
        self.assertEqual(self.run_child(arguments(output)),1)
        self.assertEqual(list(output.iterdir()),[witness])
        self.assertEqual(witness.read_bytes(),b'preserve')

    def test_wrong_birth_refused_before_output(self):
        output = self.folder/'observation'
        self.assertEqual(self.run_child(arguments(output,born=birth()+1)),1)
        self.assertFalse(output.exists())

    def test_wrong_source_refused_before_output(self):
        output = self.folder/'observation'
        self.assertEqual(self.run_child(arguments(output,digest='0'*64)),1)
        self.assertFalse(output.exists())


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--fixture-parent':
        fixture_parent(Path(sys.argv[2]))
    else:
        unittest.main(verbosity=2)
