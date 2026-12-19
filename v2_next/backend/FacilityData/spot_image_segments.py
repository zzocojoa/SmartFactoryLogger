"""Opt-in SPOT image segments. Only a stopped, verified source may enter this format.

The running field app still uses SpotImageCaptureWriter directly. In this pilot
a single capture worker owns the context, after drain of the preceding owner.
A clean exit commits the catalog. An interrupted exit requires an independently
verified active-file receipt and reconciliation of the pending queue.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
import threading
from contextlib import ExitStack, closing, contextmanager, nullcontext
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from backend.FacilityData.image_output_evidence import ImageOutputPublisher, ImageOutputResult
from backend.FacilityData.image_output_content import IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES, image_fact_payload_digest
from backend.FacilityData.persistence_payload import PayloadBudgetExceeded

from backend.FacilityData.spot_image_fact import (
    SPOT_IMAGE_FACT_COLUMNS, SPOT_IMAGE_FACT_FILENAME, SpotImageCaptureWriter,
    SpotImageManifestSnapshot, _bounded_fact_rows, _count_simple_fact_rows, _is_managed_capture_stem,
)

SEGMENT_BYTE_LIMIT = 32 * 1024 * 1024
STARTUP_SEGMENT_BYTES = SEGMENT_BYTE_LIMIT
_CATALOG = "spot_image_fact.parts.json"
_PREFIX = "spot_image_fact.part-"
_HEADER = b"\xef\xbb\xbf" + ",".join(SPOT_IMAGE_FACT_COLUMNS).encode("ascii") + b"\r\n"
_MAX_CATALOG_BYTES = 4 * 1024 * 1024
# A bounded number of handles, never one per JPEG. Excess parts and
# non-Windows sessions keep the original before/after validation.
_READ_LEASE_LIMIT = 256 if os.name == "nt" else 0


def _name(number: int) -> str:
    return f"{_PREFIX}{number:08d}.csv" if number else SPOT_IMAGE_FACT_FILENAME


def _require(ok: object, reason: str) -> None:
    if not ok:
        raise RuntimeError("SPOT image ledger: " + reason)


def _change_time(handle: Any, info: os.stat_result) -> int:
    # Windows st_ctime means creation time. NTFS ChangeTime also changes
    # when the old modification time is restored after an edit.
    if os.name != "nt":
        return info.st_ctime_ns
    import ctypes
    import msvcrt

    class BasicInfo(ctypes.Structure):
        _fields_ = [(key, ctypes.c_longlong) for key in ("created", "accessed", "written", "changed")] + [
            ("attributes", ctypes.c_uint32)]

    data = BasicInfo()
    raw = ctypes.c_void_p(msvcrt.get_osfhandle(handle.fileno()))
    if not ctypes.windll.kernel32.GetFileInformationByHandleEx(raw, 0, ctypes.byref(data), ctypes.sizeof(data)):
        raise ctypes.WinError()
    _require(data.changed > 0, "missing filesystem change time")
    return data.changed


def _identity(info: os.stat_result) -> tuple[int, int, int, int]:
    _require(stat.S_ISREG(info.st_mode) and info.st_ino and info.st_nlink == 1
             and not getattr(info, "st_reparse_tag", 0), "untrusted file identity")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _stamp(path: Path) -> tuple[int, ...]:
    before = _identity(path.lstat())
    with path.open("rb", buffering=0) as handle:
        info = os.fstat(handle.fileno())
        _require(_identity(info) == before, "changed before open")
        changed = _change_time(handle, info)
    _require(_identity(path.lstat()) == before, "changed during open")
    return (*before, changed)


@contextmanager
def _exclusive(root: Path) -> Iterator[None]:
    # Non-blocking OS lease, released on process exit. Keep the lock inode.
    lock = root / "spot_image_fact.parts.lock"
    with lock.open("a+b") as file:
        _require(_identity(os.fstat(file.fileno())) == _identity(lock.lstat()), "invalid lease")
        file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@dataclass(frozen=True)
class ImagePart:
    name: str
    stamp: tuple[int, ...]
    rows: int
    sha256: str
    smallest: str
    largest: str
    storage_day: str | None = None

    def check(self, root: Path) -> None:
        _require(_stamp(root / self.name) == self.stamp, "changed segment " + self.name)


def _rows(path: Path) -> Iterator[list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file, closing(_bounded_fact_rows(file)) as rows:
        _require(next(rows, None) == SPOT_IMAGE_FACT_COLUMNS, "header mismatch")
        for row in rows:
            _require(len(row) == len(SPOT_IMAGE_FACT_COLUMNS) and _is_managed_capture_stem(row[0]), "invalid row")
            yield row


def _digest(path: Path, size: int) -> str:
    _require(size > 0, "missing segment content")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        remaining = size
        while remaining:
            chunk = handle.read(min(1024 * 1024, remaining))
            _require(chunk, "short segment")
            remaining -= len(chunk)
            digest.update(chunk)
        _require(chunk.endswith(b"\n"), "unterminated segment")
    return digest.hexdigest()


def _inspect(path: Path, count: int, digest: str, ids: sqlite3.Connection) -> ImagePart:
    """Costly full check only for adoption, explicit recovery and offline export."""
    stamp = _stamp(path)
    _require(_digest(path, stamp[2]) == digest, "content mismatch")
    rows = 0
    low = high = ""
    with closing(_rows(path)) as values:
        for row in values:
            key = row[0]
            try:
                ids.execute("INSERT INTO seen VALUES (?)", (key,))
            except sqlite3.IntegrityError as error:
                raise RuntimeError("SPOT image ledger: duplicate capture ID") from error
            rows += 1
            low = min(low, key) if low else key
            high = max(high, key)
    _require(rows == count and _stamp(path) == stamp, "row count or identity mismatch")
    return ImagePart(path.name, stamp, rows, digest, low, high)


@contextmanager
def _validation_ids() -> Iterator[sqlite3.Connection]:
    # Temporary disk-backed uniqueness check. No per-capture index survives.
    with closing(sqlite3.connect("")) as ids:
        ids.execute("PRAGMA cache_size=-2048")
        ids.execute("CREATE TABLE seen (id TEXT PRIMARY KEY) WITHOUT ROWID")
        yield ids


def _names(root: Path) -> set[str]:
    return {p.name for p in root.iterdir() if p.name.lower() == SPOT_IMAGE_FACT_FILENAME
            or p.name.lower().startswith(_PREFIX)}


def _encoded(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("ascii")


def _binding(root: Path, capture_root: Path) -> str:
    paths = [os.path.normcase(str(p.resolve())) for p in (root, capture_root)]
    return hashlib.sha256("\0".join(paths).encode("utf-8", "surrogatepass")).hexdigest()


def _utc_storage_day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _storage_days(body: dict[str, Any]) -> list[str | None]:
    days = body.get("storage_days", [None] * len(body["parts"]))
    _require(isinstance(days, list) and len(days) == len(body["parts"]), "invalid storage days")
    previous = ""
    for day in days:
        if day is not None:
            _require(isinstance(day, str) and date.fromisoformat(day).isoformat() == day
                     and day >= previous, "invalid storage day")
            previous = day
    return days


def _publish(root: Path, capture_root: Path, parts: list[ImagePart], active: str | None) -> str:
    records = [asdict(p) for p in parts]
    body = {"schema": 1, "parts": records, "pending": active,
            "binding": _binding(root, capture_root),
            "storage_days": [record.pop("storage_day") for record in records]}
    data = _encoded({"body": body, "checksum": hashlib.sha256(_encoded(body)).hexdigest()})
    _require(len(data) <= _MAX_CATALOG_BYTES, "catalog limit")
    with tempfile.NamedTemporaryFile(dir=root, prefix=".image-ledger-", delete=False) as file:
        temporary = Path(file.name)
        try:
            if file.write(data) != len(data):
                raise OSError("short catalog write")
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, root / _CATALOG)
        return hashlib.sha256(data).hexdigest()
    finally:
        temporary.unlink(missing_ok=True)


class _SealedFiles(ExitStack):
    """Owned by the ledger context. A read lease denies other writes and renames."""

    def __init__(self) -> None:
        super().__init__()
        self.held: set[str] = set()

    def protect(self, path: Path, *, key: str | None = None) -> None:
        if len(self.held) >= _READ_LEASE_LIMIT:
            return
        import _winapi
        # OPEN_EXISTING, FILE_SHARE_READ only. Open the reparse point itself
        # and validate the regular file identity after taking the handle.
        handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 1, 0,
                                    _winapi.OPEN_EXISTING, 0x00200000, 0)
        try:
            self.callback(_winapi.CloseHandle, handle)
        except Exception:
            _winapi.CloseHandle(handle)
            raise
        self.held.add(key or path.name)


def _archive_refs(root, parts, binding):
    if not os.path.lexists(root / 'spot_image_archives'):
        return {}
    from scripts.spot_image_archive_native import native_refs
    return native_refs(root, parts, binding)


def _lease_archive(ref, leases):
    for label, path in (('archive', ref.archive), ('receipt', ref.receipt), ('retirement', ref.retirement[0])):
        leases.protect(path, key=f'{ref.part.name}:{label}')


def _archive_leased(ref, leases):
    return all(f'{ref.part.name}:{label}' in leases.held for label in ('archive', 'receipt', 'retirement'))


def _catalog_parts(root: Path, capture_root: Path | None = None, *, expected_sha256: str | None = None):
    _require(not os.path.lexists(root / 'spot_image_archive_view.json'), 'audit archive view is not a live ledger')
    path = root / _CATALOG
    stamp = _stamp(path)
    _require(stamp[2] <= _MAX_CATALOG_BYTES, "catalog limit")
    with path.open("rb") as file:
        raw = file.read(_MAX_CATALOG_BYTES + 1)
    if expected_sha256 is not None:
        _require(hashlib.sha256(raw).hexdigest() == expected_sha256, "catalog receipt mismatch")
    record = json.loads(raw)
    body = record["body"]
    _require(_stamp(path) == stamp and body["schema"] == 1 and
             record["checksum"] == hashlib.sha256(_encoded(body)).hexdigest(), "invalid catalog")
    if capture_root is not None:
        _require(body["binding"] == _binding(root, capture_root), "capture path mismatch")
    parts = []
    for n, (data, day) in enumerate(zip(body["parts"], _storage_days(body), strict=True)):
        data["stamp"] = tuple(data["stamp"])
        item = ImagePart(**data, storage_day=day)
        _require(item.name == _name(n) and len(item.stamp) == 5 and item.rows >= 0 and
                 len(item.sha256) == 64 and (item.smallest <= item.largest if item.rows else
                                             item.smallest == item.largest == ""), "invalid segment")
        parts.append(item)
    active = body["pending"]
    _require((parts or active == _name(0)) and
             active in (None, _name(len(parts)), parts[-1].name if parts else None), "invalid active name")
    return parts, active, body['binding']


def _load(root: Path, capture_root: Path | None = None, *,
          expected_sha256: str | None = None, leases: _SealedFiles | None = None,
          startup_limit: int = SEGMENT_BYTE_LIMIT) -> tuple[list[ImagePart], str | None]:
    parts, active, binding = _catalog_parts(root, capture_root, expected_sha256=expected_sha256)
    names = _names(root)
    refs = _archive_refs(root, parts, binding)
    if leases is not None and refs:
        from scripts.spot_image_archive_view import archive_reader_tool
        archive_reader_tool()
    expected = {p.name for p in parts} - refs.keys()
    _require(names == expected or (active and names == expected | {active}), "missing or unknown segment")
    for part in parts:
        if part.name != active:
            ref = refs.get(part.name)
            if ref is not None:
                if leases is not None:
                    _lease_archive(ref, leases)
                ref.check()
            elif leases is not None and active is None and (part is not parts[-1] or part.stamp[2] >= startup_limit):
                leases.protect(root / part.name)
                part.check(root)
            else:
                part.check(root)
    return parts, active


def _verify_receipt(root: Path, capture_root: Path, name: str, receipt: SpotImageManifestSnapshot) -> None:
    _require(receipt.fact_path == (root/name).absolute() and receipt.capture_root == capture_root.absolute()
             and receipt.identity is not None and receipt.sha256 and receipt.matches_file(), "missing closeout receipt")


def _reserve_header(root: Path, name: str) -> ImagePart:
    with (root/name).open("xb") as file:
        if file.write(_HEADER) != len(_HEADER):
            raise OSError("short image header")
        file.flush()
        os.fsync(file.fileno())
    return ImagePart(name, _stamp(root/name), 0, hashlib.sha256(_HEADER).hexdigest(), "", "")


_FIRST_FIELD = re.compile(rb"(spotimg_[0-9]{8}T[0-9]{12}Z_(?:[a-fA-F0-9]{12}|[a-fA-F0-9]{32})),")


def _ordered_part(path: Path, receipt: SpotImageManifestSnapshot) -> ImagePart | None:
    """Strictly increasing, unquoted IDs prove uniqueness using constant state.

    Keep the last ID across block boundaries. Any non-simple record or
    out-of-order ID restarts the full, disk-backed check from the beginning.
    """
    stamp = _stamp(path)
    digest = hashlib.sha256()
    previous = first = carry = b""
    seen = False
    count = 0
    with path.open("rb") as handle:
        _require(_identity(os.fstat(handle.fileno())) == stamp[:4], "changed before ordered scan")
        while chunk := handle.read(256 * 1024):
            digest.update(chunk)
            block = carry + chunk
            end = block.rfind(b"\n") + 1
            if not end:
                return None
            complete, carry = block[:end], block[end:]
            n = _count_simple_fact_rows(complete, seen)
            if n is None:
                return None
            lines = complete.split(b"\n")
            if len(lines) != n + (1 if seen else 2):
                return None
            for line in lines[0 if seen else 1:-1]:
                match = _FIRST_FIELD.match(line)
                if match is None or match[1] <= previous:
                    return None
                previous = match[1]
                first = first or previous
            seen = True
            count += n
    _require(seen and not carry and digest.hexdigest() == receipt.sha256 and count == receipt.row_count
             and _stamp(path) == stamp, "ordered file mismatch")
    return ImagePart(path.name, stamp, count, digest.hexdigest(), first.decode("ascii"), previous.decode("ascii"))


def prepare_legacy_image_parts(root: Path, capture_root: Path, receipt: SpotImageManifestSnapshot) -> ImagePart:
    """Explicit offline preparation. No capture or active-file creation on this path."""
    with _exclusive(root):
        _require(not os.path.lexists(root / _CATALOG) and _names(root) == {_name(0)},
                 "expected only a closed legacy file")
        _verify_receipt(root, capture_root, _name(0), receipt)
        path = root / _name(0)
        part = _ordered_part(path, receipt)
        if part is None:
            with _validation_ids() as ids:
                part = _inspect(path, receipt.row_count, receipt.sha256, ids)
        _verify_receipt(root, capture_root, _name(0), receipt)
        _check_files(root, [part], _binding(root, capture_root))
        _publish(root, capture_root, [part], None)
        return part


def _begin(root: Path, capture_root: Path, leases: _SealedFiles, startup_limit: int) -> tuple[list[ImagePart], str]:
    try:
        (root / _CATALOG).lstat()
    except FileNotFoundError:
        _require(not _names(root), "offline legacy preparation required")
        parts = []
    else:
        parts, pending = _load(root, capture_root, leases=leases, startup_limit=startup_limit)
        _require(pending is None, "pending recovery required")
    active = parts[-1].name if parts and parts[-1].stamp[2] < startup_limit else _name(len(parts))
    _publish(root, capture_root, parts, active)
    if not parts or parts[-1].name != active:
        parts.append(_reserve_header(root, active))
        # Publish the existing header identity before admitting any capture.
        # A missing file is recoverable only before this second publication.
        _publish(root, capture_root, parts, active)
    return parts, active


def reconcile_image_segments(root: Path, capture_root: Path, *,
                             confirmed: SpotImageManifestSnapshot | None) -> None:
    """Offline only, after pending outputs are accounted for externally.

    Without a verified receipt only an interrupted, still empty new file
    reservation may be cleared. Never discard an appended or partial row.
    """
    with _exclusive(root):
        parts, active = _load(root, capture_root)
        _require(active is not None, "no interrupted session")
        same = bool(parts and parts[-1].name == active)
        previous = parts[:-1] if same else parts
        path = root / active
        refs = _archive_refs(root, parts, _binding(root, capture_root))
        with _validation_ids() as ids:
            for item in previous:
                _verify_part(root, item, ids, refs.get(item.name))
            if same:
                old = parts[-1]
                current = _stamp(path)
                _require(old.stamp[:2] == current[:2] and old.stamp[2] <= current[2]
                         and _digest(path, old.stamp[2]) == old.sha256, "changed active prefix")
                _require(confirmed is not None, "recovery receipt required")
                _verify_receipt(root, capture_root, active, confirmed)
                tail = replace(_inspect(path, confirmed.row_count, confirmed.sha256, ids), storage_day=old.storage_day)
                _verify_receipt(root, capture_root, active, confirmed)
            else:
                _require(confirmed is None, "unexpected receipt before header commit")
                if active not in _names(root):
                    _reserve_header(root, active)
                tail = _inspect(path, 0, hashlib.sha256(_HEADER).hexdigest(), ids)
        parts = [*previous, tail]
        _check_files(root, parts, _binding(root, capture_root))
        _publish(root, capture_root, parts, None)


def _check_files(root: Path, parts: list[ImagePart], binding: str) -> None:
    refs = _archive_refs(root, parts, binding)
    _require(_names(root) == {p.name for p in parts} - refs.keys(), "unexpected file set")
    for part in parts:
        if part.name in refs:
            refs[part.name].check()
        else:
            part.check(root)


def _verify_part(root, part, ids, ref=None):
    with ref.materialized() if ref is not None else nullcontext(root / part.name) as path:
        actual = _inspect(path, part.rows, part.sha256, ids)
        if ref is not None:
            actual = replace(actual, stamp=part.stamp)
        _require(replace(actual, storage_day=part.storage_day) == part, 'invalid sealed part')
        if ref is not None:
            ref.check()


class _ReplayWriter(SpotImageCaptureWriter):
    """Only an exact, preloaded fact may reach JPEG reconciliation."""

    def _append_fact(self, fact: Any) -> None:
        raise RuntimeError("SPOT image ledger: append to sealed history refused")


class _VerifiedReplayWriter(_ReplayWriter):
    """Exact historical replay reports its original logical output identity."""
    part: ImagePart
    archived: Any = None

    def __post_init__(self) -> None:
        self._initialize_recovery_key()
        self._manifest_state_ready = False

    def _writer_for_new_fact(self, row_bytes, captured_at):
        raise RuntimeError("SPOT image ledger: only exact historical replay is allowed")

    def _existing_fact_for_capture_id(self, capture_id):
        raise RuntimeError("SPOT image ledger: historical row was not preloaded")

    def _assert_fact_unchanged(self) -> None:
        _require(not self._fact_append_is_uncertain(), 'historical replay uncertain')
        if self.archived is None:
            self.part.check(self.log_path)
        else:
            self.archived.check()
            _require(not self.fact_path.exists(), 'archive replay uncertain')

    def _observe_fact_output(self, fact, result, observer):
        _require(result == 'ALREADY_COMMITTED', 'archive cannot report a new data write')
        self._assert_fact_unchanged()
        reservation = (self.payload_reservation(IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES,
            'image_fact_output_hash_byte_limit', 'image_fact', self.fact_path, self.config_generation)
            if self.payload_reservation is not None else nullcontext())
        with reservation:
            digest = image_fact_payload_digest(SPOT_IMAGE_FACT_COLUMNS, fact)
            self._assert_fact_unchanged()
            observer('image_fact', result, digest, self.part.stamp[:4])


class _ActiveWriter(SpotImageCaptureWriter):
    # Limit reuse of a negative lookup to one call, one ID and one unchanged file.
    checked_miss: tuple[str, tuple[int, int, int, int]] | None = None
    rollover: Callable[[int, float], SpotImageCaptureWriter]

    def _writer_for_new_fact(self, row_bytes: int, captured_at: float) -> SpotImageCaptureWriter:
        return self.rollover(row_bytes, captured_at)

    def _existing_fact_for_capture_id(self, capture_id: str) -> dict[str, str] | None:
        if self.checked_miss == (capture_id, self._fact_identity):
            return None
        return super()._existing_fact_for_capture_id(capture_id)


class ImageSegmentSession:
    """One serialized worker. Never issue a receipt on a failed or unclosed session."""
    def __init__(self, root: Path, capture_root: Path, parts: list[ImagePart], active: str, leases: _SealedFiles,
                 *, segment_byte_limit: int, before_rollover: Callable[[], None], **writer_options: Any):
        self._owner = threading.current_thread()
        self.root = root
        self.capture_root = capture_root
        self._binding = _binding(root, capture_root)
        self._leases = leases
        self._byte_limit = segment_byte_limit
        self._before_rollover = before_rollover
        self._view_lock = threading.RLock()
        writer_options.setdefault("retention_days", 0)
        self.writer = _ActiveWriter(root, capture_root, fact_filename=active, **writer_options)
        self.writer.rollover = self._rotate_if_needed
        self._new_rows = 0
        self.failed = False
        self.closed = False
        self.closed_digest: str | None = None
        resumed = parts and parts[-1].name == active
        self.sealed = parts[:-1] if resumed else parts
        self._archives = _archive_refs(root, parts, self._binding)
        self.sealed_rows = sum(part.rows for part in self.sealed)
        self._sealed_low = min((part.smallest for part in self.sealed if part.rows), default="")
        self._sealed_high = max((part.largest for part in self.sealed), default="")
        self.storage_day = parts[-1].storage_day if resumed else None
        self._latest_day = max((part.storage_day or "" for part in parts), default="")
        self._active_base = parts[-1] if resumed else None
        _require(active not in leases.held, "active file cannot be sealed")
        self._unleased = tuple(part for part in self.sealed if part.name not in leases.held and part.name not in self._archives)
        self._unleased_archives = tuple(ref for ref in self._archives.values() if not _archive_leased(ref, leases))
        self.low = parts[-1].smallest if resumed else ""
        self.high = parts[-1].largest if resumed else ""
        expected = (parts[-1].rows, parts[-1].sha256) if resumed else (0, hashlib.sha256(_HEADER).hexdigest())
        _require(self.writer.try_manifest_stats() == (*expected, True), "active file validation failed")
        if resumed:
            parts[-1].check(root)
        self._catalog = _stamp(root / _CATALOG)
        self._active_stamp = _stamp(self.writer.fact_path)
        from .spot_image_index import ImageIndexLookup, MaterializedImageCache
        self._index = ImageIndexLookup(root, self._binding)
        self._archive_cache = MaterializedImageCache()

    def close_readers(self):
        try:
            self._index.close()
        finally:
            self._archive_cache.close()

    def _check(self) -> None:
        _require(threading.current_thread() is self._owner, "wrong session owner")
        _require(not self.closed and not self.failed, "session unavailable")
        _require(self.writer.written_count == self._new_rows, "unaccounted append")
        _require(_binding(self.root, self.capture_root) == self._binding, "capture path changed")
        _require(_stamp(self.root/_CATALOG) == self._catalog, "changed catalog")
        _require(_stamp(self.writer.fact_path) == self._active_stamp, "changed active segment")
        self.writer._assert_fact_unchanged()
        for part in self._unleased:
            part.check(self.root)
        for ref in self._unleased_archives:
            ref.check()

    def _target(self, key: str) -> SpotImageCaptureWriter:
        # An inclusive range can only rule a part OUT. Only an exact CSV
        # lookup can authorize replay. No assumption about timestamp order.
        candidates = self.sealed if self._sealed_low <= key <= self._sealed_high else ()
        for part in candidates:
            if part.smallest <= key <= part.largest:
                ref = self._archives.get(part.name)
                with self._archive_cache.use(ref) if ref is not None else nullcontext(self.root / part.name) as path:
                    match = self._index.lookup(part, path, key)
                    indexed = match is not None
                    if match is None:
                        with closing(_rows(path)) as rows:
                            match = next((row for row in rows if row[0] == key), None)
                if ref is not None:
                    ref.check()
                else:
                    part.check(self.root)
                if match is not None:
                    writer_class = _VerifiedReplayWriter if ref is not None or indexed else _ReplayWriter
                    original = writer_class(
                        self.root, self.capture_root, fact_filename=part.name, retention_days=0,
                        link_stale_threshold_ms=self.writer.link_stale_threshold_ms,
                        config_generation=self.writer.config_generation,
                        payload_reservation=self.writer.payload_reservation)
                    if ref is not None or indexed:
                        original.part = part
                        original.archived = ref
                    else:
                        _require(original.try_manifest_stats() == (part.rows, part.sha256, True), "replay mismatch")
                    original._remember_fact(dict(zip(SPOT_IMAGE_FACT_COLUMNS, match, strict=True)))
                    return original
        if self.low <= key <= self.high and self.writer._cached_fact_for_capture_id(key) is None:
            self.writer._existing_fact_for_capture_id(key)
        return self.writer

    def write_capture(self, *, capture_id: str, **kwargs: Any) -> dict[str, str]:
        _require(threading.current_thread() is self._owner, "wrong session owner")
        with self._view_lock:
            return self._write_capture(capture_id=capture_id, **kwargs)

    def _write_capture(self, *, capture_id: str, **kwargs: Any) -> dict[str, str]:
        try:
            self._check()
            _require(_is_managed_capture_stem(capture_id), "invalid capture ID")
            target = self._target(capture_id)
            was_active = target is self.writer
            before = target.written_count
            # _target checked all overlapping ranges and loaded any exact
            # match. A late timestamp must not trigger an identical CSV scan.
            if target is self.writer and self.writer._cached_fact_for_capture_id(capture_id) is None:
                self.writer.checked_miss = (capture_id, self._active_stamp[:4])
            try:
                fact = target.write_capture(capture_id=capture_id, **kwargs)
            except BaseException:
                if not was_active:
                    # A replay helper for an older sealed part can own an
                    # unresolved restoration handle. Preserve that resource
                    # and its recovery latch with the live session owner.
                    if target._retention_close_uncertain:
                        self.writer._retention_close_uncertain = True
                        self.writer._unclosed_retention_files.extend(target._unclosed_retention_files)
                    if target._retention_recovery_required:
                        self.writer._retention_recovery_required = True
                raise
            finally:
                if was_active:
                    target.checked_miss = None
            if was_active:
                delta = self.writer.written_count - (before if target is self.writer else 0)
                _require(delta in (0, 1), "unaccounted capture append")
                if delta:
                    self._new_rows += 1
                    self._active_stamp = _stamp(self.writer.fact_path)
                self.low = min(self.low, capture_id) if self.low else capture_id
                self.high = max(self.high, capture_id)
            else:
                _require(target.written_count == 0, "sealed part changed")
            self._check()
            return fact
        except BaseException:
            self.failed = True
            raise

    def _seal_part(self) -> ImagePart:
        self._check()
        self.writer.close_retention_scan()
        path = self.writer.fact_path
        with path.open("r+b") as file:
            os.fsync(file.fileno())
        stamp = _stamp(path)
        _require(stamp == self._active_stamp, "changed during segment synchronization")
        ready = self.writer.try_manifest_stats()
        _require(ready and ready[1] and ready[2] and stamp[:4] == self.writer._fact_identity, "unverified closeout")
        return ImagePart(path.name, stamp, ready[0], ready[1], self.low, self.high, self.storage_day)

    def _rotate_if_needed(self, row_bytes: int, captured_at: float) -> SpotImageCaptureWriter:
        if len(_HEADER) + row_bytes > self._byte_limit:
            raise PayloadBudgetExceeded("image_fact_segment_row_byte_limit")
        day = max(_utc_storage_day(), self._latest_day)
        old = self.writer
        has_rows = bool(self._new_rows or (self._active_base and self._active_base.rows))
        needs_rotation = has_rows and (self._active_stamp[2] + row_bytes > self._byte_limit
                                       or (self.storage_day is not None and day > self.storage_day))
        if needs_rotation:
            self._before_rollover()
            part = self._seal_part()
            self._leases.protect(old.fact_path)
            part.check(self.root)
            sealed = [*self.sealed, part]
            _check_files(self.root, sealed, self._binding)
            _require(_stamp(self.root / _CATALOG) == self._catalog, "lost session ownership")
            active = _name(len(sealed))
            _publish(self.root, self.capture_root, sealed, active)
            header = replace(_reserve_header(self.root, active), storage_day=day)
            _publish(self.root, self.capture_root, [*sealed, header], active)
            new = _ActiveWriter(self.root, self.capture_root, fact_filename=active,
                retention_days=old.retention_days, link_stale_threshold_ms=old.link_stale_threshold_ms,
                config_generation=old.config_generation, payload_reservation=old.payload_reservation,
                retention_guard=old.retention_guard,
                last_cleanup_at=old.last_cleanup_at)
            new.rollover = self._rotate_if_needed
            _require(new.try_manifest_stats() == (0, header.sha256, True), "new active file validation failed")
            header.check(self.root)
            if old.destination_probe_snapshot():
                new.probe_storage_destinations(captured_at=captured_at)
                _require(not new.probe_manual_recovery_required(), "new segment destination probe failed")
            self.sealed, self.writer = sealed, new
            self.sealed_rows += part.rows
            self._sealed_low = min(self._sealed_low, part.smallest) if self._sealed_low else part.smallest
            self._sealed_high = max(self._sealed_high, part.largest)
            self._unleased = tuple(item for item in sealed if item.name not in self._leases.held and item.name not in self._archives)
            self._new_rows = 0
            self.low = self.high = ""
            self._active_base = header
            self._active_stamp = header.stamp
            self._catalog = _stamp(self.root / _CATALOG)
            self.storage_day = day
            self._check()
        elif self.storage_day != day:
            # Legacy small files receive their first storage-day label; an
            # empty active header can change day without producing empty parts.
            _require(self._active_base is not None, "missing active reservation")
            self._active_base = replace(self._active_base, storage_day=day)
            _publish(self.root, self.capture_root, [*self.sealed, self._active_base], old.fact_filename)
            self._catalog = _stamp(self.root / _CATALOG)
            self.storage_day = day
            self._check()
        self._latest_day = day
        return self.writer

    def _finish(self) -> None:
        with self._view_lock:
            try:
                self._before_rollover()
                self._finish_locked()
            except BaseException:
                self.failed = True
                raise

    def _finish_locked(self) -> None:
        part = self._seal_part()
        final = [*self.sealed, part]
        _check_files(self.root, final, self._binding)
        _require(_stamp(self.root / _CATALOG) == self._catalog, "lost session ownership")
        self.closed_digest = _publish(self.root, self.capture_root, final, None)


@contextmanager
def image_segment_session(root: Path, capture_root: Path, *, segment_byte_limit: int | None = None,
                          before_rollover: Callable[[], None] = lambda: None,
                          **writer_options: Any) -> Iterator[ImageSegmentSession]:
    """Caller owns queue drain. An exception or process loss leaves pending evidence."""
    limit = SEGMENT_BYTE_LIMIT if segment_byte_limit is None else segment_byte_limit
    _require(type(limit) is int and limit > len(_HEADER), "invalid segment byte limit")
    startup_limit = STARTUP_SEGMENT_BYTES if segment_byte_limit is None else limit
    with _exclusive(root), _SealedFiles() as leases:
        parts, active = _begin(root, capture_root, leases, startup_limit)
        session = ImageSegmentSession(root, capture_root, parts, active, leases, segment_byte_limit=limit,
                                      before_rollover=before_rollover, **writer_options)
        try:
            yield session
            session.close_readers()
            session._finish()
        finally:
            session.closed = True
            try:
                session.close_readers()
            finally:
                session.writer.close_retention_scan()


def closed_image_parts(root: Path) -> tuple[ImagePart, ...]:
    with _exclusive(root):
        parts, pending = _load(root)
        _require(pending is None, "pending recovery required")
        return tuple(parts)


def prepared_image_ledger(root: Path) -> bool:
    """Only offline preparation opts in. Never silently reopen a damaged set as file zero."""
    try:
        (root / _CATALOG).lstat()
    except FileNotFoundError:
        if not root.exists():
            return False
        _require(not os.path.lexists(root / "spot_image_fact.parts.lock")
                 and not any(name.startswith(_PREFIX) for name in _names(root)), "missing segment catalog")
        return False
    return True


@contextmanager
def confirmed_catalog(receipt: SpotImageManifestSnapshot) -> Iterator[None]:
    """Hold the same lease across the publication, outside the producer lock."""
    root = receipt.fact_path.parent
    if not receipt.part_count:
        _require(not prepared_image_ledger(root), "legacy receipt for segmented ledger")
        yield
        return
    with _exclusive(root):
        _require(receipt.catalog_sha256, "missing catalog digest")
        parts, pending = _load(root, receipt.capture_root, expected_sha256=receipt.catalog_sha256)
        _require(pending is None
                 and receipt.part_count == len(parts) and receipt.total_rows == sum(p.rows for p in parts)
                 and parts[-1].name == receipt.fact_path.name and parts[-1].rows == receipt.row_count
                 and parts[-1].sha256 == receipt.sha256, "unconfirmed segment receipt")
        yield


class QueuedImageWriter:
    """One lease per worker and destination. Only the worker can settle or abort it."""

    def __init__(self, log_path: Path, capture_root: Path, *, evidence_wait_seconds: float = 30.0, **options: Any):
        self._last_output: ImageOutputResult | None = None
        self._evidence_wait_seconds = evidence_wait_seconds
        self._lease = image_segment_session(log_path, capture_root, before_rollover=self._await_previous_output, **options)
        self.session = self._lease.__enter__()
        self.receipt: SpotImageManifestSnapshot | None = None

    def __getattr__(self, name: str) -> Any:
        # Keep the existing writer's probe, payload, retention and stats interfaces.
        return getattr(self.session.writer, name)

    def write_capture(self, **kwargs: Any) -> dict[str, str]:
        return self.session.write_capture(**kwargs)

    def prepare_output(self, publisher: ImageOutputPublisher | None) -> None:
        _require(threading.current_thread() is self.session._owner, "wrong queue owner")
        if self._last_output is not None and publisher is not self._last_output._intent._publisher:
            self._await_previous_output()

    def record_output(self, result: ImageOutputResult) -> None:
        _require(threading.current_thread() is self.session._owner, "wrong queue owner")
        self._last_output = result

    def _await_previous_output(self) -> None:
        result = self._last_output
        if result is not None:
            try:
                result._intent._publisher.wait_for_committed(result, self._evidence_wait_seconds)
            except BaseException:
                self.session.failed = True
                raise
            self._last_output = None

    def try_manifest_view(self) -> tuple[tuple[int, str | None, bool], dict[str, Any]] | None:
        # Health reads must never wait on a writer that may itself be acquiring
        # the native payload reservation or waiting for a trace ACK.
        if not self.session._view_lock.acquire(blocking=False):
            return None
        try:
            stats = self.session.writer.try_manifest_stats()
            if stats is None:
                return None
            if self.session.failed:
                stats = stats[0], None, False
            return stats, self.metadata(stats[0])
        finally:
            self.session._view_lock.release()

    def try_manifest_stats(self) -> tuple[int, str | None, bool] | None:
        view = self.try_manifest_view()
        return view[0] if view is not None else None

    def metadata(self, rows: int) -> dict[str, Any]:
        return {"fact_filename": self.session.writer.fact_filename,
                "segments": {"file": _CATALOG, "count": len(self.session.sealed) + 1,
                             "total_rows": self.session.sealed_rows + rows,
                             "sha256": self.receipt.catalog_sha256 if self.receipt else None}}

    def finish(self, previous: SpotImageManifestSnapshot | None, *, clean: bool) -> None:
        _require(threading.current_thread() is self.session._owner, "wrong queue owner")
        with self.session._view_lock:
            self._finish(previous, clean=clean)

    def _finish(self, previous: SpotImageManifestSnapshot | None, *, clean: bool) -> None:
        _require(not self.session.closed, "already released")
        if not clean or self.session.failed:
            error = RuntimeError("unresolved segment queue")
            self._lease.__exit__(type(error), error, None)
            raise error
        self._lease.__exit__(None, None, None)
        if previous is not None:
            # A → B → A can create an empty successor even without a new event.
            # Keep only the last physical file per logical destination.
            active = self.session.writer.manifest_snapshot(previous.mode)
            self.receipt = replace(active, settings_identity=previous.settings_identity,
                                   catalog_sha256=self.session.closed_digest,
                                   part_count=len(self.session.sealed) + 1,
                                   total_rows=self.session.sealed_rows + active.row_count)


def export_legacy_image_facts(root: Path, destination: Path) -> int:
    """Explicit, stopped-source export for existing offline readers and rollback rehearsals."""
    _require(destination.name == SPOT_IMAGE_FACT_FILENAME and destination.parent.resolve() != root.resolve(),
             "export requires a different directory")
    with _exclusive(root), _validation_ids() as ids:
        history = None
        if os.path.lexists(root / 'spot_image_archive_view.json'):
            from .spot_image_history import closed_history
            history = closed_history(root / _CATALOG)
            _require(history is not None and history.archive_view is not None, 'invalid archive view')
            expected_count = history.count
        else:
            parts, pending = _load(root)
            _require(pending is None, "pending recovery required")
            expected_count = sum(part.rows for part in parts)
            _, _, binding = _catalog_parts(root)
            refs = _archive_refs(root, parts, binding)
        count = 0
        with tempfile.TemporaryDirectory(dir=destination.parent) as working:
            out = Path(working) / destination.name
            with out.open("x", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(SPOT_IMAGE_FACT_COLUMNS)
                if history is not None:
                    with closing(history.rows()) as rows:
                        for row in rows:
                            writer.writerow(row)
                            count += 1
                else:
                    for part in parts:
                        ref = refs.get(part.name)
                        with ref.materialized() if ref is not None else nullcontext(root/part.name) as path:
                            actual = _inspect(path, part.rows, part.sha256, ids)
                            if ref is not None:
                                actual = replace(actual, stamp=part.stamp)
                            _require(replace(actual, storage_day=part.storage_day) == part, "export validation failed")
                            with closing(_rows(path)) as rows:
                                for row in rows:
                                    writer.writerow(row)
                                    count += 1
                handle.flush()
                os.fsync(handle.fileno())
            if history is not None:
                history.confirm()
            else:
                _check_files(root, parts, binding)
            _require(count == expected_count, "export count mismatch")
            # Both operations refuse an existing destination. Windows rename
            # also works when the destination volume disallows hard links.
            if os.name == "nt":
                os.rename(out, destination)
            else:
                os.link(out, destination)
        return count
