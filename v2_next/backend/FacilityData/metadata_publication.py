"""Handle-bound, non-replacing metadata operations for the Windows application.

There is deliberately no path-based replacement fallback on unsupported systems.
A caller registers this owner before open() and retains it if close cannot be
confirmed, including a partially constructed native handle or descriptor.
"""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
from typing import BinaryIO


class MetadataFile:
    def __init__(self, path: Path) -> None:
        if os.name != "nt":
            raise NotImplementedError("Protected metadata publication requires Windows")
        self.path = path
        self._native: int | None = None
        self._fd: int | None = None
        self._stream: BinaryIO | None = None
        self._open_attempted = False
        self._api = ctypes.WinDLL("kernel32", use_last_error=True)
        self._api.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        self._api.CreateFileW.restype = wintypes.HANDLE
        self._api.SetFileInformationByHandle.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ]
        self._api.SetFileInformationByHandle.restype = wintypes.BOOL
        self._api.CloseHandle.argtypes = [wintypes.HANDLE]
        self._api.CloseHandle.restype = wintypes.BOOL

    def open(self) -> None:
        """Acquire in stages after the caller has retained this cleanup owner."""
        import msvcrt

        if self._open_attempted:
            raise RuntimeError("Metadata file acquisition cannot be repeated")
        self._open_attempted = True
        # READ | DELETE; share READ only; OPEN_EXISTING | OPEN_REPARSE_POINT.
        # This protects the opened link against ordinary writes and renames.
        native = self._api.CreateFileW(str(self.path.absolute()), 0x80010000, 1, None, 3, 0x00200000, None)
        if native == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self._native = native
        self._fd = msvcrt.open_osfhandle(native, os.O_RDONLY | os.O_BINARY)
        # The descriptor now owns the native handle. Once fdopen succeeds,
        # the stream owns both. The caller's finally closes the latest owner.
        self._stream = os.fdopen(self._fd, "rb", buffering=0)

    @property
    def stream(self) -> BinaryIO:
        if self._stream is None:
            raise RuntimeError("Metadata file stream is not available")
        return self._stream

    def rename_to(self, destination: Path) -> None:
        """Rename this opened file without replacing any destination link."""
        name = str(destination.absolute())
        encoded_name = name.encode("utf-16-le")

        class RenameInfo(ctypes.Structure):
            _fields_ = [
                ("ReplaceIfExists", wintypes.BOOLEAN),
                ("RootDirectory", wintypes.HANDLE),
                ("FileNameLength", wintypes.DWORD),
                ("FileName", wintypes.WCHAR * (len(encoded_name) // 2 + 1)),
            ]

        info = RenameInfo()
        info.ReplaceIfExists = False
        info.FileNameLength = len(encoded_name)
        info.FileName = name
        if not self._api.SetFileInformationByHandle(self._native, 3, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.path = destination

    def delete_on_close(self) -> None:
        """Remove only this owned link after the caller verified its successor."""
        delete = wintypes.BOOLEAN(True)
        if not self._api.SetFileInformationByHandle(self._native, 4, ctypes.byref(delete), ctypes.sizeof(delete)):
            raise ctypes.WinError(ctypes.get_last_error())

    @property
    def closed(self) -> bool:
        if self._stream is not None:
            return self._stream.closed
        return self._native is None and self._fd is None

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()
        elif self._fd is not None:
            os.close(self._fd)
        elif self._native is not None:
            if not self._api.CloseHandle(self._native):
                raise ctypes.WinError(ctypes.get_last_error())
        self._fd = None
        self._native = None
