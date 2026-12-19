"""Optional Windows clock signal for the image-save trace sidecar."""
import atexit
import ctypes
import os
from pathlib import Path
from threading import Lock, get_native_id

from .health_clock import _api, capture_health_clock


_MAX_BYTES = 512 * 1024
_path = Path(os.environ.get('SFL_SAVE_TRACE_SIGNAL', ''))
_enabled = (os.name == 'nt' and os.environ.get('SFL_FIELD_SPOT_STAGES') == '1'
            and _path.is_absolute() and _path.name == 'save-resume-qpc.log')
_lock = Lock()
_fd = None
_size = 0


@atexit.register
def _close():
    global _fd
    if _fd is not None:
        fd, _fd = _fd, None
        try:
            os.close(fd)
        except OSError:
            pass


def _write(row):
    global _size
    if _size + len(row) > _MAX_BYTES - 32:
        raise OSError('trace signal size limit')
    if os.write(_fd, row) != len(row):
        raise OSError('incomplete trace signal write')
    _size += len(row)


def mark_save_resume(request, phase):
    global _enabled, _fd
    if not _enabled:
        return
    with _lock:
        if not _enabled:
            return
        try:
            if _fd is None:
                identity = capture_health_clock()
                if identity['status'] != 'OBSERVED':
                    raise OSError('trace clock unavailable')
                _fd = os.open(_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_BINARY, 0o600)
                _write((f"H,{identity['pid']},{identity['process_created_filetime']},"
                        f"{identity['qpc_frequency']}\n").encode('ascii'))
            ticks = ctypes.c_int64()
            if not _api().QueryPerformanceCounter(ctypes.byref(ticks)):
                raise OSError('trace counter unavailable')
            _write(f'{phase},{request},{ticks.value},{get_native_id()}\n'.encode('ascii'))
        except OSError:
            if _fd is not None:
                try:
                    os.write(_fd, b'\nE\n')
                except OSError:
                    pass
            _enabled = False
            _close()
