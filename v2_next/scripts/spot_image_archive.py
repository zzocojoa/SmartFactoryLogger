"""Publish verified copies of sealed image CSV parts, independently of the capture worker.

The logical catalog and final capture receipt remain authoritative. This copy-only
step does not retire a native part or change its original output identity.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time

from backend.FacilityData.spot_image_fact import SPOT_IMAGE_FACT_COLUMNS
from backend.FacilityData.spot_image_retention import (
    CaptureRecord, RETENTION_FILENAME, _check_database, _latest, retention_scope,
)
from backend.FacilityData.spot_image_segments import (
    ImagePart, _binding, _digest, _encoded, _identity, _load, _rows, _stamp, _validation_ids,
)
from scripts.persistence_audit_inputs import reject_links, parse_json_object
from scripts.persistence_trace_maintenance import BLOCK_BYTES, _archive_worker


ARCHIVE_DIRECTORY = 'spot_image_archives'
MAX_PART_BYTES = 128 * 1024 * 1024
RECEIPT_BYTES = 8192
DECOMPRESSION_MEMORY = '32MB'


def _check(ok, reason):
    if not ok:
        raise ValueError('image archive: ' + reason)


@dataclass(frozen=True)
class ArchiveLimits:
    minimum_age_seconds: float = 86400
    bytes_per_second: int = 1024 * 1024
    reserve_bytes: int = 10 * 1000**3

    def validate(self):
        _check(math.isfinite(self.minimum_age_seconds) and self.minimum_age_seconds >= 0
               and type(self.bytes_per_second) is int and 0 < self.bytes_per_second <= 16 * 1024**2
               and type(self.reserve_bytes) is int and self.reserve_bytes >= 0, 'invalid limits')


def _pace(started, size, limits):
    time.sleep(max(0, started + size / limits.bytes_per_second - time.monotonic()))


def _hash_stream(stream, length, limits, output=None):
    digest = hashlib.sha256()
    consumed = 0
    started = time.monotonic()
    while consumed < length:
        chunk = stream.read(min(BLOCK_BYTES, length - consumed))
        _check(chunk, 'short stream')
        consumed += len(chunk)
        _pace(started, consumed, limits)
        digest.update(chunk)
        if output is not None:
            _check(output.write(chunk) == len(chunk), 'short output write')
    _check(not stream.read(1), 'stream exceeds sealed length')
    return digest.hexdigest()


def _priority():
    return subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == 'nt' else 0


def _zstd(path):
    path = path.absolute()
    reject_links(path)
    _check(path.is_file(), 'zstd executable required')
    return path


def _receipt(part, binding, archive_bytes, archive_sha256):
    return dict(schema=1, codec='zstd', level=3, binding=binding,
                part=json.loads(_encoded(asdict(part))), archive_bytes=archive_bytes,
                archive_sha256=archive_sha256)


def _bundle_paths(directory):
    reject_links(directory)
    return directory / 'part.csv.zst', directory / 'receipt.json'


def verify_bundle(directory: Path, part: ImagePart, binding: str, zstd: Path,
                  limits: ArchiveLimits, output=None) -> dict:
    """Confirm the identities before returning a receipt; output must be private staging."""
    limits.validate()
    zstd = _zstd(zstd)
    _check(0 < part.stamp[2] <= MAX_PART_BYTES, 'part exceeds restore budget')
    archive, marker = _bundle_paths(directory)
    archive_stamp, marker_stamp = _stamp(archive), _stamp(marker)
    _check(0 < archive_stamp[2] <= MAX_PART_BYTES + 1024**2 and marker_stamp[2] <= RECEIPT_BYTES,
           'bundle exceeds budget')
    with marker.open('rb') as stream:
        raw = stream.read(RECEIPT_BYTES + 1)
    receipt = parse_json_object(raw.decode('ascii'))
    with archive.open('rb') as stream:
        archived_sha = _hash_stream(stream, archive_stamp[2], limits)
    _check(receipt == _receipt(part, binding, archive_stamp[2], archived_sha), 'receipt identity mismatch')
    timeout = 15 + part.stamp[2] / limits.bytes_per_second
    with _archive_worker([str(zstd), '-q', '-M'+DECOMPRESSION_MEMORY, '-dc', str(archive)], timeout,
                         stdout=subprocess.PIPE, creationflags=_priority()) as process:
        restored_sha = _hash_stream(process.stdout, part.stamp[2], limits, output)
        _check(process.wait() == 0 and restored_sha == part.sha256, 'restored source differs')
    _check(_stamp(archive) == archive_stamp and _stamp(marker) == marker_stamp, 'bundle changed')
    return receipt


def _eligible(root, capture_root, name, limits):
    parts, active = _load(root, capture_root)
    if active is not None:
        _require_live_owner(root)
    # Even after a normal close, the last part can be resumed by the next owner.
    part = next((entry for entry in parts[1:-1] if entry.name == name), None)
    _check(part is not None and part.name != active and part.storage_day is not None,
           'active, legacy, or unknown part')
    _check(0 < part.stamp[2] <= MAX_PART_BYTES and part.rows > 0, 'part outside archive budget')
    _check(time.time_ns() - part.stamp[3] >= limits.minimum_age_seconds * 1e9, 'retry interval not elapsed')
    return part


def _require_live_owner(root):
    """A pending catalog is eligible only while the actual owner lease is held."""
    lock = root / 'spot_image_fact.parts.lock'
    with lock.open('r+b') as stream:
        _check(_identity(os.fstat(stream.fileno())) == _identity(lock.lstat()), 'capture lease identity changed')
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            return
        raise ValueError('image archive: interrupted capture owner requires recovery')


@contextmanager
def _verified_ordinary_rows(root, capture_root, part):
    path = root / part.name
    database = root / RETENTION_FILENAME
    _check_database(database)
    _check(database.is_file(), 'no quality review database')
    scope = retention_scope(root, capture_root)
    # A normal read transaction sees one SQLite revision even while the producer
    # records newer retention events. Never use SQLite immutable mode for live data.
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=0.05)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        _check(db.execute('PRAGMA journal_mode').fetchone()[0] == 'delete', 'unsupported quality review journal')
        _check(db.execute('PRAGMA user_version').fetchone()[0] == 1, 'unknown quality review schema')
        count = 0
        low = high = ''
        with _validation_ids() as seen, closing(_rows(path)) as rows:
            for row in rows:
                record = CaptureRecord.from_fact(dict(zip(SPOT_IMAGE_FACT_COLUMNS, row, strict=True)), root, capture_root)
                seen.execute('INSERT INTO seen VALUES (?)', (record.capture,))
                decision = _latest(db, 'decisions', scope, record.capture)
                event = _latest(db, 'events', scope, record.capture)
                _check(decision is not None and decision['classification'] == 'ordinary'
                       and record.matches(decision), 'unreviewed or protected capture')
                _check(event is None or (record.matches(event) and event['kind'] in ('DELETE_COMPLETE', 'RESTORE_COMPLETE')),
                       'unresolved capture retention')
                count += 1
                low = min(low, record.capture) if low else record.capture
                high = max(high, record.capture)
        _check((count, low, high) == (part.rows, part.smallest, part.largest), 'source row inventory mismatch')
        part.check(root)
        # Hold the read transaction across the caller's publication when used
        # for the final check, so a newer protection decision cannot commit
        # between the last review and the visibility of the bundle.
        yield


def _verify_ordinary_rows(root, capture_root, part):
    with _verified_ordinary_rows(root, capture_root, part):
        pass


@contextmanager
def _one_worker(archive_root):
    lock = archive_root / 'worker.lock'
    reject_links(lock.parent)
    if lock.exists():
        reject_links(lock)
    with lock.open('a+b') as stream:
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def archive_part(root: Path, capture_root: Path, name: str, zstd: Path,
                 limits: ArchiveLimits = ArchiveLimits()) -> tuple[dict, bool]:
    """Produce one independently verified copy. Never rename or delete source files."""
    limits.validate()
    root, capture_root, zstd = root.absolute(), capture_root.absolute(), _zstd(zstd)
    reject_links(root)
    reject_links(capture_root)
    archive_root = root / ARCHIVE_DIRECTORY
    archive_root.mkdir(exist_ok=True)
    reject_links(archive_root)
    with _one_worker(archive_root):
        part = _eligible(root, capture_root, name, limits)
        binding = _binding(root, capture_root)
        _verify_ordinary_rows(root, capture_root, part)
        source = root / part.name
        final = archive_root / part.name
        if final.exists():
            receipt = verify_bundle(final, part, binding, zstd, limits)
            _check(_digest(source, part.stamp[2]) == part.sha256, 'existing source differs')
            part.check(root)
            return receipt, False
        _check(shutil.disk_usage(archive_root).free >= limits.reserve_bytes + part.stamp[2] + 1024**2,
               'insufficient disk reserve')
        with tempfile.TemporaryDirectory(prefix='.staged-', dir=archive_root) as work:
            stage = Path(work) / part.name
            stage.mkdir()
            archive, marker = _bundle_paths(stage)
            timeout = 15 + part.stamp[2] / limits.bytes_per_second
            with source.open('rb') as incoming, archive.open('xb') as outgoing:
                with _archive_worker([str(zstd), '-q', '-3', '--single-thread', '-c'], timeout,
                                     stdin=subprocess.PIPE, stdout=outgoing, creationflags=_priority()) as process:
                    sha = _hash_stream(incoming, part.stamp[2], limits, process.stdin)
                    process.stdin.close()
                    _check(process.wait() == 0 and sha == part.sha256, 'compression or source verification failed')
                outgoing.flush()
                os.fsync(outgoing.fileno())
            part.check(root)
            stamp = _stamp(archive)
            with archive.open('rb') as stream:
                sha = _hash_stream(stream, stamp[2], limits)
            receipt = _receipt(part, binding, stamp[2], sha)
            with marker.open('xb') as handle:
                handle.write(_encoded(receipt))
                handle.flush()
                os.fsync(handle.fileno())
            _check(verify_bundle(stage, part, binding, zstd, limits) == receipt, 'verification mismatch')
            # Re-check the current catalog and latest quality classification just
            # before publishing. No source is retired even if review changes later.
            _check(_eligible(root, capture_root, name, limits) == part, 'part changed before publication')
            with _verified_ordinary_rows(root, capture_root, part):
                _check(not os.path.lexists(final), 'bundle already exists')
                stage.rename(final)
        return receipt, True


def restore_part(directory: Path, destination: Path, part: ImagePart, binding: str,
                 zstd: Path, limits: ArchiveLimits = ArchiveLimits()) -> Path:
    """Materialize one bounded part in a separate directory for a verified reader."""
    limits.validate()
    reject_links(destination.parent)
    _check(destination.name == part.name and not os.path.lexists(destination), 'invalid restore destination')
    _check(shutil.disk_usage(destination.parent).free >= limits.reserve_bytes + part.stamp[2], 'restore disk reserve')
    with tempfile.TemporaryDirectory(prefix='.restore-', dir=destination.parent) as work:
        staged = Path(work) / part.name
        with staged.open('xb') as output:
            verify_bundle(directory, part, binding, zstd, limits, output)
            output.flush()
            os.fsync(output.fileno())
        _check(_digest(staged, part.stamp[2]) == part.sha256, 'restored file verification failed')
        if os.name == 'nt':
            staged.rename(destination)
        else:
            os.link(staged, destination)
    return destination


def maintain_once(root, capture_root, zstd, limits, observed):
    """Process at most one changed eligible part per scan, even after a restart.

    An unreviewed or protected part is reconsidered only when its source or
    review database changes. Published copies stay verified by their pins.
    """
    limits.validate()
    parts, active = _load(root, capture_root)
    if active is not None:
        _require_live_owner(root)
    review_db = root / RETENTION_FILENAME
    review_stamp = _stamp(review_db) if review_db.exists() else None
    for part in parts[1:-1]:
        if (part.name == active or not (root/part.name).exists() or not part.storage_day or not part.rows
                or part.stamp[2] > MAX_PART_BYTES or time.time_ns()-part.stamp[3] < limits.minimum_age_seconds*1e9):
            continue
        directory = root / ARCHIVE_DIRECTORY / part.name
        existing = None
        if directory.exists():
            archive, receipt = _bundle_paths(directory)
            existing = (_stamp(archive), _stamp(receipt))
        key = (part.stamp, review_stamp, existing)
        if observed.get(part.name) == key or (existing is not None and observed.get(part.name) == (part.stamp, None, existing)):
            continue
        try:
            receipt, created = archive_part(root, capture_root, part.name, zstd, limits)
        except ValueError as error:
            if str(error) not in ('image archive: no quality review database', 'image archive: unreviewed or protected capture',
                                  'image archive: unresolved capture retention'):
                raise
            observed[part.name] = key
            return {'part':part.name,'status':'REVIEW_HOLD','reason':str(error)}
        archive, marker = _bundle_paths(directory)
        observed[part.name] = (part.stamp, None, (_stamp(archive), _stamp(marker)))
        return {'part':part.name,'status':'COPIED' if created else 'VERIFIED_EXISTING','receipt':receipt}
    return {'status':'NO_ELIGIBLE_CHANGE'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--capture-root', type=Path, required=True)
    parser.add_argument('--part')
    parser.add_argument('--watch-seconds', type=float, default=0,
                        help='Without --part, scan repeatedly at this interval until --stop-file exists')
    parser.add_argument('--stop-file', type=Path)
    parser.add_argument('--zstd', type=Path, required=True)
    parser.add_argument('--minimum-age-seconds', type=float, default=86400)
    parser.add_argument('--bytes-per-second', type=int, default=1024**2)
    args = parser.parse_args()
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        _check(kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), _priority()), 'worker priority')
    limits = ArchiveLimits(args.minimum_age_seconds, args.bytes_per_second)
    limits.validate()
    if args.part:
        _check(not args.watch_seconds and args.stop_file is None, 'explicit part cannot watch')
        receipt, created = archive_part(args.root, args.capture_root, args.part, args.zstd, limits)
        print(json.dumps({'created': created, 'receipt': receipt}, ensure_ascii=False))
        return
    _check(math.isfinite(args.watch_seconds) and (args.watch_seconds == 0 or args.watch_seconds >= 60),
           'watch interval must be at least 60 seconds')
    _check(not args.watch_seconds or args.stop_file is not None and args.stop_file.is_absolute(),
           'watch mode requires an absolute stop file')
    observed = {}
    while True:
        if args.stop_file is not None and args.stop_file.exists():
            break
        result = maintain_once(args.root.absolute(), args.capture_root.absolute(), args.zstd, limits, observed)
        if result['status'] != 'NO_ELIGIBLE_CHANGE' or not args.watch_seconds:
            print(json.dumps(result, ensure_ascii=False), flush=True)
        if not args.watch_seconds:
            break
        deadline = time.monotonic()+args.watch_seconds
        while not args.stop_file.exists() and time.monotonic()<deadline:
            time.sleep(min(1,max(0,deadline-time.monotonic())))


if __name__ == '__main__':
    main()
