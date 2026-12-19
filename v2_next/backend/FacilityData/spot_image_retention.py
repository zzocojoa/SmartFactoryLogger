"""Image availability records, distinct from the immutable capture and output facts.

Only a reviewed, closed-ledger capture can be expired. The review and each
deletion/restoration transition are persisted in a single SQLite database.
Neither an old mtime nor a missing JPEG alone is proof of expiration.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sqlite3
import stat
import time
from contextlib import ExitStack, closing, contextmanager, nullcontext
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any, Callable, ContextManager, Iterator, Mapping
from uuid import uuid4

from .metadata_publication import MetadataFile

RETENTION_FILENAME = "spot_image_retention.sqlite"
_SCHEMA = 1
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS captures (
    key INTEGER PRIMARY KEY, scope BLOB NOT NULL, capture TEXT NOT NULL,
    path TEXT NOT NULL, sha256 BLOB NOT NULL, size INTEGER NOT NULL,
    UNIQUE(scope,capture));
CREATE TABLE IF NOT EXISTS decisions (
    seq INTEGER PRIMARY KEY, capture_key INTEGER NOT NULL REFERENCES captures(key),
    classification TEXT NOT NULL CHECK(classification IN ('ordinary','protected')),
    reviewer TEXT NOT NULL, reviewed_ns INTEGER NOT NULL, source_sha256 BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS decision_lookup ON decisions(capture_key,seq);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, capture_key INTEGER NOT NULL REFERENCES captures(key),
    operation TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN
        ('DELETE_INTENT','DELETE_COMPLETE','RESTORE_INTENT','RESTORE_COMPLETE')),
    timestamp_ns INTEGER NOT NULL, details TEXT NOT NULL,
    UNIQUE(operation,kind));
CREATE INDEX IF NOT EXISTS event_lookup ON events(capture_key,seq);
"""


def retention_scope(log_root: PurePath, capture_root: PurePath) -> str:
    """Stable original destination identity, including on relocated audit copies."""
    import ntpath
    paths = [str(log_root), str(capture_root)]
    if isinstance(log_root, PureWindowsPath):
        paths = [ntpath.normcase(path) for path in paths]
    return hashlib.sha256("\0".join(paths).encode("utf-8", "surrogatepass")).hexdigest()


def _source_paths(log_root: Path, capture_root: Path) -> tuple[Path, Path]:
    _assert_no_link(log_root.absolute())
    _assert_no_link(capture_root.absolute())
    return log_root.resolve(strict=True), capture_root.resolve(strict=True)


def _check(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _regular(info: os.stat_result) -> bool:
    return (stat.S_ISREG(info.st_mode) and info.st_ino != 0 and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & 0x400)


def _identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _file_sha256(stream) -> str:
    digest = hashlib.sha256()
    while block := stream.read(4096):
        digest.update(block)
    return digest.hexdigest()


def _assert_no_link(path: Path) -> None:
    for part in (path, *path.parents):
        if not os.path.lexists(part):
            continue
        info = part.lstat()
        _check(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
               "retention path contains a link")


def _check_database(path: Path) -> None:
    _assert_no_link(path)
    if os.path.lexists(path):
        _check(_regular(path.lstat()), "invalid retention database file")


@contextmanager
def _write_db(path: Path, *, create: bool = False) -> Iterator[sqlite3.Connection]:
    _check_database(path)
    if not path.exists() and not create:
        raise FileNotFoundError(path)
    # No WAL or per-capture files. All committed transitions survive a normal
    # crash recovery of SQLite's rollback journal. A copied reader rejects a
    # hot journal instead of recovering a possibly incomplete input copy.
    with closing(sqlite3.connect(path, timeout=0.05, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        _check(db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete", "invalid retention journal mode")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA cache_size=-64")
        db.execute("PRAGMA temp_store=FILE")
        db.execute("PRAGMA foreign_keys=ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and create:
            _check(db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None,
                   "unrecognized retention database contents")
            db.executescript("BEGIN IMMEDIATE;" + _SCHEMA_SQL + f"PRAGMA user_version={_SCHEMA};COMMIT;")
        else:
            _check(version == _SCHEMA, "unsupported retention schema")
        yield db


@contextmanager
def _transaction(db: sqlite3.Connection) -> Iterator[None]:
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def _joined(table: str) -> str:
    # Immutable capture identity is stored once. Decisions and transition
    # receipts reference it rather than repeating long paths and SHA strings.
    fields = ("t.seq,t.capture_key,t.classification,t.reviewer,t.reviewed_ns,lower(hex(t.source_sha256)) AS source_sha256"
              if table == "decisions" else "t.seq,t.capture_key,t.operation,t.kind,t.timestamp_ns,t.details")
    return (f"SELECT {fields},lower(hex(c.scope)) AS scope,c.capture,c.path,lower(hex(c.sha256)) AS sha256,c.size "
            f"FROM {table} t JOIN captures c ON t.capture_key=c.key")


def _latest(db: sqlite3.Connection, table: str, scope: str, capture: str) -> sqlite3.Row | None:
    return db.execute(_joined(table) + " WHERE c.scope=? AND c.capture=? ORDER BY t.seq DESC LIMIT 1",
                      (bytes.fromhex(scope), capture)).fetchone()


@dataclass(frozen=True)
class CaptureRecord:
    capture: str
    path: str  # canonical path relative to capture_root
    sha256: str
    size: int

    @classmethod
    def from_fact(cls, fact: Mapping[str, str], log_root: PurePath, capture_root: PurePath) -> CaptureRecord:
        from .spot_image_fact import _is_managed_capture_stem, _MANAGED_IMAGE_EXTENSIONS

        capture = fact["spot_image_capture_id"]
        raw = fact["spot_image_path"]
        relative = PurePosixPath(raw)
        prefix = (capture_root.relative_to(log_root).as_posix() if capture_root.is_relative_to(log_root)
                  else capture_root.name)
        expected_prefix = PurePosixPath(prefix)
        _check(_is_managed_capture_stem(capture) and relative.as_posix() == raw and not relative.is_absolute()
               and ".." not in relative.parts and "\\" not in raw and ":" not in raw
               and relative.is_relative_to(expected_prefix), "invalid retention capture path")
        path = relative.relative_to(expected_prefix)
        captured_at = datetime.fromisoformat(fact["spot_image_captured_at"].replace("Z", "+00:00"))
        _check(captured_at.tzinfo is not None, "retention capture time is not UTC-aware")
        date = captured_at.astimezone(timezone.utc).strftime("%Y%m%d")
        _check(path.parts[:3] == (date[:4], date[4:6], date[6:8]) and len(path.parts) == 4
               and path.stem == capture and path.suffix in _MANAGED_IMAGE_EXTENSIONS, "invalid retention capture ID/path")
        sha = fact["spot_image_sha256"]
        size = fact["spot_image_size_bytes"]
        _check(_digest(sha) and re.fullmatch(r"[1-9][0-9]*", size) and int(size) < 2**63,
               "invalid retention capture digest or size")
        return cls(capture, path.as_posix(), sha, int(size))

    def matches(self, row: sqlite3.Row) -> bool:
        return (row["capture"], row["path"], row["sha256"], row["size"]) == (
            self.capture, self.path, self.sha256, self.size)


def _event(db: sqlite3.Connection, scope: str, record: CaptureRecord, operation: str, kind: str,
           when: int, details: Mapping[str, Any]) -> None:
    key = _capture_key(db, scope, record)
    db.execute("INSERT INTO events(capture_key,operation,kind,timestamp_ns,details) VALUES (?,?,?,?,?)",
               (key, operation, kind, when, json.dumps(details, sort_keys=True, separators=(",", ":"))))


def _capture_key(db: sqlite3.Connection, scope: str, record: CaptureRecord) -> int:
    binary_scope, binary_sha = bytes.fromhex(scope), bytes.fromhex(record.sha256)
    prior = db.execute("SELECT key,path,sha256,size FROM captures WHERE scope=? AND capture=?",
                       (binary_scope,record.capture)).fetchone()
    if prior is not None:
        _check(tuple(prior)[1:] == (record.path,binary_sha,record.size), "retention capture identity changed")
        return prior["key"]
    return db.execute("INSERT INTO captures(scope,capture,path,sha256,size) VALUES (?,?,?,?,?)",
                      (binary_scope,record.capture,record.path,binary_sha,record.size)).lastrowid


def review_closed_captures(log_root: Path, capture_root: Path, classifications: Mapping[str, str],
                           *, reviewer: str) -> int:
    """Record actual explicit classifications against a verified stopped ledger.

    A missing review is not permission to delete. The scope of this helper is
    the closed evidence provided by the caller; it does not delete any JPGs.
    A later review may protect an earlier ordinary capture.
    """
    from .spot_image_history import closed_history, _read
    from .spot_image_fact import SPOT_IMAGE_FACT_COLUMNS, SPOT_IMAGE_FACT_FILENAME, SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
    from .spot_image_segments import _digest as digest_file, _stamp, _rows, _validation_ids

    root, images = _source_paths(log_root, capture_root)
    _check(isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer) <= 256,
           "retention review requires an identified reviewer")
    _check(classifications and all(value in ("ordinary", "protected") for value in classifications.values()),
           "retention review requires explicit classifications")
    history = closed_history(root / SPOT_IMAGE_FACT_FILENAME)
    if history is not None:
        history.confirm_manifest(history.manifest)
        manifest, source_digest = history.manifest, history.digest
        rows = history.rows()
    else:
        final = root / SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
        manifest, final_digest = _read(final, 65536)
        source_digest = manifest.get("sha256")
        fact_path = root / SPOT_IMAGE_FACT_FILENAME
        stamp = _stamp(fact_path)
        _check(manifest.get("image_shutdown_id") and manifest.get("enabled") is True
               and manifest.get("fact_path") == str(fact_path) and _digest(source_digest)
               and digest_file(fact_path, stamp[2]) == source_digest, "unverified legacy closeout")
        rows = _rows(fact_path)
    manifest_root, manifest_images = Path(manifest["fact_path"]).parent, Path(manifest["capture_root"])
    _check((root, images) == (manifest_root, manifest_images), "retention review requires the original closed destination")
    scope = retention_scope(root, images)
    selected: dict[str, CaptureRecord] = {}
    count = 0
    with closing(rows), (_validation_ids() if history is None else nullcontext()) as ids:
        for values in rows:
            if history is None:
                ids.execute("INSERT INTO seen VALUES (?)", (values[0],))
            count += 1
            if values[0] in classifications:
                record = CaptureRecord.from_fact(dict(zip(SPOT_IMAGE_FACT_COLUMNS, values, strict=True)), root, images)
                _check(record.capture not in selected, "duplicate reviewed capture")
                selected[record.capture] = record
    _check(selected.keys() == classifications.keys(), "reviewed capture missing from closed image history")
    with _write_db(root / RETENTION_FILENAME, create=True) as db, _transaction(db):
        if history is not None:
            history.confirm()
        else:
            _check(count == manifest["row_count"] and _stamp(fact_path) == stamp and _read(final, 65536)[1] == final_digest,
                   "legacy closeout changed during review")
        for capture, record in selected.items():
            previous = _latest(db, "decisions", scope, capture)
            if previous is not None:
                _check(record.matches(previous), "retention review conflicts with immutable capture")
                if previous["classification"] == classifications[capture] and previous["reviewer"] == reviewer.strip():
                    continue  # Re-running an identical review need not duplicate its durable decision.
            key = _capture_key(db, scope, record)
            db.execute("INSERT INTO decisions(capture_key,classification,reviewer,reviewed_ns,source_sha256) VALUES (?,?,?,?,?)",
                       (key, classifications[capture], reviewer.strip(), time.time_ns(), bytes.fromhex(source_digest)))
    return len(selected)


def protect_reviewed_capture(log_root: Path, capture_root: Path, capture: str, *, reviewer: str) -> None:
    """Immediately protect a previously reviewed capture, including during a running session."""
    root, images = _source_paths(log_root, capture_root)
    _check(isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer) <= 256,
           "retention protection requires an identified reviewer")
    scope = retention_scope(root, images)
    with _write_db(root / RETENTION_FILENAME) as db, _transaction(db):
        prior = _latest(db, "decisions", scope, capture)
        _check(prior is not None, "unreviewed capture is already preserved")
        if prior["classification"] == "protected":
            return
        db.execute("INSERT INTO decisions(capture_key,classification,reviewer,reviewed_ns,source_sha256) VALUES (?,?,?,?,?)",
                   (prior["capture_key"], "protected", reviewer.strip(), time.time_ns(), bytes.fromhex(prior["source_sha256"])))


@contextmanager
def _guard_directories(directory: Path, *, create: bool = False) -> Iterator[None]:
    """Pin each ancestor against renames/reparse changes until the disposition closes."""
    _check(os.name == "nt", "handle-bound image retention requires Windows")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    api.CreateFileW.restype = wintypes.HANDLE
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.CloseHandle.restype = wintypes.BOOL
    api.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    api.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    directory = directory.absolute()
    with ExitStack() as held:
        for path in (*reversed(directory.parents), directory):
            if create and not os.path.lexists(path):
                path.mkdir(exist_ok=True)
            # No DELETE sharing; BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
            handle = api.CreateFileW(str(path), 0, 1, None, 3, 0x02200000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            held.callback(_close_directory, api, handle)
            info = path.lstat()
            _check(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
                   "retention directory is a reparse point")
            buffer = ctypes.create_unicode_buffer(32768)
            length = api.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
            _check(0 < length < len(buffer), "retention directory path unavailable")
            actual = buffer.value
            if actual.startswith("\\\\?\\"):
                actual = actual[4:]
            expected = path.resolve(strict=True)
            _check(os.path.normcase(os.path.normpath(actual)) == os.path.normcase(str(expected)),
                   "retention opened an unexpected directory")
        yield


def _close_directory(api, handle: int) -> None:
    if not api.CloseHandle(handle):
        raise RetentionFileCloseUncertain((api, handle)) from ctypes.WinError(ctypes.get_last_error())


class RetentionFileCloseUncertain(RuntimeError):
    def __init__(self, owner: Any):
        super().__init__("retention file close is unconfirmed")
        self.owner = owner


class RetentionRestorationUncertain(RuntimeError):
    pass


def _close_file(owner: MetadataFile) -> None:
    try:
        owner.close()
    except BaseException as error:
        raise RetentionFileCloseUncertain(owner) from error


def _default_data_stream_only(path: Path) -> bool:
    """The review hashes the default stream, so other NTFS streams must be preserved."""
    class StreamInfo(ctypes.Structure):
        _fields_ = [("size", ctypes.c_longlong), ("name", wintypes.WCHAR * 296)]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.FindFirstStreamW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(StreamInfo), wintypes.DWORD]
    api.FindFirstStreamW.restype = wintypes.HANDLE
    api.FindNextStreamW.argtypes = [wintypes.HANDLE, ctypes.POINTER(StreamInfo)]
    api.FindNextStreamW.restype = wintypes.BOOL
    api.FindClose.argtypes = [wintypes.HANDLE]
    api.FindClose.restype = wintypes.BOOL
    data = StreamInfo()
    handle = api.FindFirstStreamW(str(path), 0, ctypes.byref(data), 0)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if data.name != "::$DATA":
            return False
        if api.FindNextStreamW(handle, ctypes.byref(data)):
            return False
        if ctypes.get_last_error() != 38:  # ERROR_HANDLE_EOF
            raise ctypes.WinError(ctypes.get_last_error())
        return True
    finally:
        if not api.FindClose(handle):
            raise RetentionFileCloseUncertain((api, handle)) from ctypes.WinError(ctypes.get_last_error())


def expire_reviewed_capture(log_root: Path, capture_root: Path, path: Path, *, cutoff_ns: int,
                            retention_days: int, generation: int,
                            guard: Callable[[], ContextManager[bool]] | None = None) -> bool:
    """Expire only an explicitly reviewed ordinary capture, using its owned handle.

    The pre-delete transaction is durable before any disposition. Completion
    requires the actual verified file to have been deleted and its handle
    closed. Failed or interrupted transitions remain visible in the journal.
    """
    database = log_root / RETENTION_FILENAME
    if (not database.exists() or retention_days <= 0 or os.name != "nt"
            or cutoff_ns > time.time_ns() - retention_days * 86400 * 10**9):
        return False
    root, images = _source_paths(log_root, capture_root)
    path = path.absolute()
    _check(path.is_relative_to(images), "retention file outside capture root")
    relative = path.relative_to(images).as_posix()
    scope = retention_scope(root, images)
    with _write_db(database) as db:
        decision = _latest(db, "decisions", scope, path.stem)
        if decision is None or decision["classification"] != "ordinary" or decision["path"] != relative:
            return False
        record = CaptureRecord(decision["capture"], decision["path"], decision["sha256"], decision["size"])
        _check(_digest(record.sha256) and type(record.size) is int and record.size > 0
               and _digest(decision["source_sha256"]) and bool(decision["reviewer"]), "invalid retention review")
        with _guard_directories(path.parent):
            owner = MetadataFile(path)
            close_attempted = False
            try:
                owner.open()
                handle = owner.stream
                before = os.fstat(handle.fileno())
                if (not _regular(before) or not _regular(path.lstat()) or _identity(before) != _identity(path.lstat())
                        or before.st_size != record.size or before.st_mtime_ns >= cutoff_ns
                        or not _default_data_stream_only(path)):
                    return False
                digest = _file_sha256(handle)
                if digest != record.sha256 or _identity(os.fstat(handle.fileno())) != _identity(before):
                    return False
                operation = uuid4().hex
                request_ns = time.time_ns()
                details = {"identity": list(_identity(before)), "decision_seq": decision["seq"],
                           "generation": generation, "retention_days": retention_days,
                           "cutoff_ns": cutoff_ns, "reason": "approved_retention_mtime"}
                with _transaction(db):
                    if _latest(db, "decisions", scope, path.stem) != decision:
                        return False
                    _event(db, scope, record, operation, "DELETE_INTENT", request_ns, details)
                with _transaction(db):
                    current = _latest(db, "events", scope, record.capture)
                    if (_latest(db, "decisions", scope, path.stem) != decision or current is None
                            or current["operation"] != operation or current["kind"] != "DELETE_INTENT"):
                        return False
                    with guard() if guard is not None else nullcontext(True) as permitted:
                        if (not permitted or _identity(path.lstat()) != _identity(before)
                                or cutoff_ns > time.time_ns() - retention_days * 86400 * 10**9):
                            return False
                        owner.delete_on_close()
                        close_attempted = True
                        _close_file(owner)
                        # Handle-based disposition must actually remove the link.
                        try:
                            path.lstat()
                        except FileNotFoundError:
                            pass
                        else:
                            return False
                    complete_ns = max(request_ns, time.time_ns())
                    _event(db, scope, record, operation, "DELETE_COMPLETE", complete_ns, {"intent_seq": current["seq"]})
                return True
            finally:
                if not close_attempted and not owner.closed:
                    _close_file(owner)


def begin_restoration(log_root: Path, capture_root: Path, fact: Mapping[str, str], *,
                      origin: str = "program_replay") -> str:
    root, images = _source_paths(log_root, capture_root)
    record = CaptureRecord.from_fact(fact, root, images)
    scope = retention_scope(root, images)
    operation = uuid4().hex
    with _write_db(root / RETENTION_FILENAME, create=True) as db, _transaction(db):
        _event(db, scope, record, operation, "RESTORE_INTENT", time.time_ns(), {"origin": origin})
    return operation


def finish_restoration(log_root: Path, capture_root: Path, fact: Mapping[str, str], operation: str,
                       identity: tuple[int, int, int, int]) -> None:
    root, images = _source_paths(log_root, capture_root)
    record = CaptureRecord.from_fact(fact, root, images)
    scope = retention_scope(root, images)
    with _write_db(root / RETENTION_FILENAME) as db, _transaction(db):
        previous = _latest(db, "events", scope, record.capture)
        _check(previous is not None and record.matches(previous) and previous["operation"] == operation
               and previous["kind"] == "RESTORE_INTENT", "restoration intent changed")
        _event(db, scope, record, operation, "RESTORE_COMPLETE", max(time.time_ns(), previous["timestamp_ns"]),
               {"identity": list(identity), "origin": json.loads(previous["details"])["origin"]})


def observed_reuse(log_root: Path, capture_root: Path, fact: Mapping[str, str],
                   identity: tuple[int, int, int, int]) -> None:
    """A file already present after a prior expiry disproves that expiry's current applicability."""
    if not (log_root / RETENTION_FILENAME).exists():
        return
    root, images = _source_paths(log_root, capture_root)
    record = CaptureRecord.from_fact(fact, root, images)
    scope = retention_scope(root, images)
    with _write_db(root / RETENTION_FILENAME) as db, _transaction(db):
        previous = _latest(db, "events", scope, record.capture)
        if previous is None or previous["kind"] not in ("DELETE_COMPLETE", "RESTORE_INTENT"):
            return
        _check(record.matches(previous), "retention event conflicts with observed existing image")
        operation = uuid4().hex
        when = time.time_ns()
        _event(db, scope, record, operation, "RESTORE_INTENT", when, {"origin": "observed_existing"})
        _event(db, scope, record, operation, "RESTORE_COMPLETE", when,
               {"origin": "observed_existing", "identity": list(identity)})


def restore_capture_file(log_root: Path, capture_root: Path, fact: Mapping[str, str],
                         path: Path, image_bytes: bytes) -> tuple[int, int, int, int]:
    """Publish an existing fact's missing JPEG without replacing another file."""
    _assert_no_link(log_root.absolute())
    root = log_root.resolve(strict=True)
    images = capture_root.absolute()
    record = CaptureRecord.from_fact(fact, root, images)
    _check(path.absolute() == images.joinpath(*PurePosixPath(record.path).parts), "restoration destination mismatch")
    _check(hashlib.sha256(image_bytes).hexdigest() == record.sha256 and len(image_bytes) == record.size,
           "restoration payload conflicts with immutable fact")
    _assert_no_link(path.parent)
    # The same source path may have been removed by retention. Creation does
    # not authorize following a replacement link to an outside directory.
    if os.name != "nt":
        path.parent.mkdir(parents=True, exist_ok=True)
    with _guard_directories(path.parent, create=True) if os.name == "nt" else nullcontext():
        operation = begin_restoration(root, images, fact)
        # Preserve at most one unresolved restoration payload per capture.
        # A retry may use it only after the complete expected bytes verify.
        temporary = path.with_name(f".{record.capture}.restore.pending")
        try:
            with temporary.open("xb") as stream:
                if stream.write(image_bytes) != len(image_bytes):
                    raise OSError("short restoration write")
                stream.flush()
                os.fsync(stream.fileno())
                original = _identity(os.fstat(stream.fileno()))
        except FileExistsError:
            before = temporary.lstat()
            if not _regular(before) or before.st_size != record.size:
                raise RetentionRestorationUncertain("restoration pending file is incomplete or untrusted")
            with temporary.open("r+b", buffering=0) as stream:
                if (_identity(os.fstat(stream.fileno())) != _identity(before)
                        or _file_sha256(stream) != record.sha256
                        or _identity(temporary.lstat()) != _identity(before)):
                    raise RetentionRestorationUncertain("restoration pending file differs from immutable fact")
                os.fsync(stream.fileno())
                original = _identity(os.fstat(stream.fileno()))
        if os.name == "nt":
            owner = MetadataFile(temporary)
            owned_verified = False
            try:
                owner.open()
                if (_identity(os.fstat(owner.stream.fileno())) != original
                        or _identity(temporary.lstat()) != original
                        or not _default_data_stream_only(temporary)
                        or _file_sha256(owner.stream) != record.sha256):
                    raise RetentionRestorationUncertain("restoration temporary identity or content changed")
                owned_verified = True
                owner.rename_to(path)  # no overwrite of a concurrently created file
                _check(_identity(path.lstat()) == original, "restored image identity changed")
            finally:
                try:
                    if (owned_verified and owner.path == temporary and not owner.closed
                            and _identity(temporary.lstat()) == original):
                        owner.delete_on_close()
                finally:
                    _close_file(owner)
        else:
            _check(_identity(temporary.lstat()) == original, "restoration temporary identity changed")
            os.link(temporary, path, follow_symlinks=False)  # exclusive publication on POSIX
            temporary.unlink()
            _check(_identity(path.lstat()) == original, "restored image identity changed")
        finish_restoration(root, images, fact, operation, original)
        return original


@dataclass(frozen=True)
class Availability:
    status: str
    restoration: str | None = None
    receipt: dict[str, Any] | None = None
    transition: str | None = None


class RetentionReader:
    """Read only a stable original or copied receipt database."""
    def __init__(self, path: Path):
        self.path = path
        _check_database(path)
        _check(not any(os.path.lexists(str(path) + suffix) for suffix in ("-journal", "-wal", "-shm")),
               "unresolved retention database journal")
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        self.db.row_factory = sqlite3.Row
        try:
            _check(self.db.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA, "unsupported retention schema")
            _check(self.db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "corrupt retention database")
            _check(self.db.execute("PRAGMA foreign_key_check").fetchone() is None, "retention receipt reference mismatch")
        except BaseException:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    def assess(self, scope: str, record: CaptureRecord, *, present: bool, verified_bytes: bool) -> Availability:
        latest = _latest(self.db, "events", scope, record.capture)
        if present:
            if not verified_bytes:
                return Availability("UNCERTAIN")
            restoration = None
            if latest is not None:
                if not record.matches(latest):
                    return Availability("UNCERTAIN")
                if latest["kind"] == "RESTORE_COMPLETE":
                    if not self._valid_restore(latest, record):
                        return Availability("UNCERTAIN")
                    restoration = "RECREATED"
                elif latest["kind"] in ("RESTORE_INTENT", "DELETE_COMPLETE"):
                    restoration = "UNCONFIRMED"
                elif latest["kind"] == "DELETE_INTENT":
                    return Availability("AVAILABLE", transition="DELETE_INTENT")
            return Availability("AVAILABLE", restoration)
        if latest is None:
            return Availability("MISSING")
        if latest["kind"] == "RESTORE_COMPLETE":
            return Availability("MISSING" if record.matches(latest) and self._valid_restore(latest, record)
                                else "UNCERTAIN")
        if not record.matches(latest) or latest["kind"] != "DELETE_COMPLETE":
            return Availability("UNCERTAIN")
        intent = self._paired(latest, record, "DELETE_INTENT")
        if intent is None:
            return Availability("UNCERTAIN")
        try:
            completion = json.loads(latest["details"])
            details = json.loads(intent["details"])
            decision = self.db.execute(_joined("decisions") + " WHERE t.seq=?", (details["decision_seq"],)).fetchone()
            identity = details["identity"]
            valid = (completion == {"intent_seq": intent["seq"]} and decision is not None and record.matches(decision)
                     and decision["scope"] == scope and decision["classification"] == "ordinary"
                     and bool(decision["reviewer"]) and _digest(decision["source_sha256"])
                     and decision["reviewed_ns"] <= intent["timestamp_ns"]
                     and type(details["generation"]) is int and details["generation"] >= 0
                     and type(details["retention_days"]) is int and details["retention_days"] > 0
                     and details["reason"] == "approved_retention_mtime"
                     and isinstance(identity, list) and len(identity) == 4 and all(type(x) is int for x in identity)
                     and identity[1] > 0 and identity[2] == record.size and type(details["cutoff_ns"]) is int
                     and identity[3] < details["cutoff_ns"]
                     and details["cutoff_ns"] <= intent["timestamp_ns"] - details["retention_days"] * 86400 * 10**9)
            if not valid:
                return Availability("UNCERTAIN")
            # A later protection decision may postdate a legitimate deletion;
            # the complete receipt must still bind the pre-delete review.
            intervening = self.db.execute("SELECT 1 FROM decisions WHERE capture_key=? AND seq>? "
                                          "AND reviewed_ns<=? LIMIT 1", (decision["capture_key"], decision["seq"],
                                           latest["timestamp_ns"])).fetchone()
            if intervening:
                return Availability("UNCERTAIN")
            receipt = dict(details, reviewer=decision["reviewer"], source_sha256=decision["source_sha256"],
                           requested_ns=intent["timestamp_ns"], completed_ns=latest["timestamp_ns"],
                           operation=latest["operation"], capture_id=record.capture, path=record.path,
                           sha256=record.sha256, size=record.size, scope=scope)
            return Availability("EXPIRED", receipt=receipt)
        except (ValueError, KeyError, TypeError, sqlite3.Error):
            return Availability("UNCERTAIN")

    def _valid_restore(self, latest: sqlite3.Row, record: CaptureRecord) -> bool:
        intent = self._paired(latest, record, "RESTORE_INTENT")
        try:
            if intent is None:
                return False
            details = json.loads(latest["details"])
            identity = details["identity"]
            return (isinstance(identity, list) and len(identity) == 4 and all(type(value) is int for value in identity)
                    and identity[1] > 0 and identity[2] == record.size
                    and details["origin"] in ("program_replay", "observed_existing")
                    and json.loads(intent["details"]) == {"origin": details["origin"]})
        except (ValueError, KeyError, TypeError):
            return False

    def _paired(self, latest: sqlite3.Row, record: CaptureRecord, kind: str) -> sqlite3.Row | None:
        intent = self.db.execute(_joined("events") + " WHERE t.operation=? AND t.kind=?", (latest["operation"], kind)).fetchone()
        if (intent is None or not record.matches(intent) or intent["scope"] != latest["scope"]
                or intent["seq"] >= latest["seq"] or intent["timestamp_ns"] > latest["timestamp_ns"]):
            return None
        if self.db.execute("SELECT 1 FROM events WHERE capture_key=? AND seq>? AND seq<? LIMIT 1",
                           (intent["capture_key"], intent["seq"], latest["seq"])).fetchone():
            return None
        return intent
