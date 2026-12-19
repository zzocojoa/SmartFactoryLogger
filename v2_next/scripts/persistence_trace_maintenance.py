"""Isolated maintenance for completed V2 trace packs on Windows."""

from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
from shutil import disk_usage
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Timer
from time import monotonic, sleep, time_ns

from scripts.persistence_audit_inputs import file_identity, parse_json_object, reject_links, snapshot_file, trace_digest
from scripts.persistence_trace_container import ROLL_BYTES, TraceContainerWriter, iter_sealed_frames


BLOCK_BYTES = 64 * 1024
RECEIPT_LIMIT = 4096


@dataclass(frozen=True)
class ArchiveReceipt:
    source_path: str
    first_sequence: int
    last_sequence: int
    source_bytes: int
    source_sha256: str


@dataclass(frozen=True)
class ClosedTraceSession:
    writer_id: str
    committed_sequence: int
    packs: tuple[ArchiveReceipt, ...]


def _digest_stream(stream, expected_bytes, copy_to=None):
    digest = sha256()
    remaining = expected_bytes
    while remaining:
        block = stream.read(min(BLOCK_BYTES, remaining))
        if not block:
            raise ValueError('archive_truncated')
        remaining -= len(block)
        digest.update(block)
        if copy_to is not None:
            copy_to.write(block)
    if stream.read(1):
        raise ValueError('archive_exceeds_source_length')
    return digest.hexdigest()


@contextmanager
def _archive_worker(command, timeout, **options):
    with subprocess.Popen(command, **options) as process:
        # A child blocked on a pipe may never get to the caller's wait().
        deadline = Timer(timeout, process.kill)
        deadline.daemon = True
        deadline.start()
        try:
            yield process
        finally:
            deadline.cancel()
            if process.poll() is None:
                process.kill()
            deadline.join()


def _bundle_receipt(directory: Path, zstd: Path, copy_to=None,
                    expected: ArchiveReceipt | None = None) -> ArchiveReceipt:
    receipt_path = directory / 'receipt.json'
    archive_path = directory / 'tracepack.zst'
    reject_links(receipt_path)
    reject_links(archive_path)
    receipt_identity = file_identity(receipt_path)
    with receipt_path.open('rb') as stream:
        body = stream.read(RECEIPT_LIMIT + 1)
    if len(body) > RECEIPT_LIMIT:
        raise ValueError('archive_receipt_too_large')
    data = parse_json_object(body.decode('utf-8'))
    if set(data) != set(ArchiveReceipt.__annotations__):
        raise ValueError('archive_receipt_schema')
    receipt = ArchiveReceipt(**data)
    if (not isinstance(receipt.source_path, str) or Path(receipt.source_path).name != directory.name
            or not Path(receipt.source_path).is_absolute() or Path(receipt.source_path).suffix != '.tracepack'
            or type(receipt.first_sequence) is not int or type(receipt.last_sequence) is not int
            or not 0 < receipt.first_sequence <= receipt.last_sequence
            or type(receipt.source_bytes) is not int or not 0 < receipt.source_bytes <= ROLL_BYTES
            or not trace_digest(receipt.source_sha256)):
        raise ValueError('archive_receipt_invalid')
    if expected is not None and receipt != expected:
        raise ValueError('archive_session_receipt_mismatch')
    before = file_identity(archive_path)
    with _archive_worker([str(zstd), '-q', '-dc', str(archive_path)], 15, stdout=subprocess.PIPE) as process:
        digest = _digest_stream(process.stdout, receipt.source_bytes, copy_to)
        if process.wait() != 0 or digest != receipt.source_sha256:
            raise ValueError('archive_sha256_mismatch')
    if file_identity(archive_path) != before or file_identity(receipt_path) != receipt_identity:
        raise ValueError('archive_changed_during_verification')
    return receipt


def _pack_bounds(path: Path, writer_id: str | None = None) -> tuple[int, int]:
    first = last = None
    for sequence, payload in iter_sealed_frames(path):
        if first is None:
            first = sequence
            if writer_id is not None:
                header = parse_json_object(payload.partition(b'\n')[0].decode('utf-8'))
                if header['writer_instance_id'] != writer_id:
                    raise ValueError('archive_session_wrong_writer')
        last = sequence
    assert first is not None and last is not None  # The iterator rejects an empty sealed pack.
    return first, last


def archive_trace_pack(source: Path, archive_root: Path, zstd: Path, *, minimum_age_seconds: float,
                       bytes_per_second: int, reserve_bytes: int) -> tuple[ArchiveReceipt, bool]:
    """Verify and copy one sealed pack. `True` means a new bundle was published."""
    if os.name != 'nt':
        raise ValueError('archive_requires_windows_publication')
    if (type(bytes_per_second) is not int or bytes_per_second <= 0 or type(reserve_bytes) is not int
            or reserve_bytes < 0 or not isfinite(minimum_age_seconds) or minimum_age_seconds < 0):
        raise ValueError('invalid_archive_limits')
    source, archive_root, zstd = source.absolute(), archive_root.absolute(), zstd.absolute()
    reject_links(source)
    reject_links(archive_root)
    if source.suffix != '.tracepack':
        raise ValueError('archive_requires_sealed_pack')
    before = file_identity(source)
    source_size, modified = before[:2]
    if not 0 < source_size <= ROLL_BYTES:
        raise ValueError('archive_source_size')
    if time_ns() - modified < minimum_age_seconds * 1_000_000_000:
        raise ValueError('archive_source_within_local_retention')

    first, last = _pack_bounds(source)
    final = archive_root / source.name
    if final.exists():
        receipt = _bundle_receipt(final, zstd)
        with source.open('rb') as stream:
            digest = _digest_stream(stream, source_size)
        if receipt != ArchiveReceipt(str(source), first, last, source_size, digest) or file_identity(source) != before:
            raise ValueError('archive_existing_bundle_differs')
        return receipt, False

    # Allow an independent bundle plus temporary filesystem overhead. The
    # writer remains responsible for its own disk and queue pressure gates.
    if disk_usage(archive_root).free < reserve_bytes + source_size + BLOCK_BYTES:
        raise OSError('archive_insufficient_space')
    with TemporaryDirectory(prefix='.staged-', dir=archive_root) as work:
        staging = Path(work) / source.name
        staging.mkdir()
        digest = sha256()
        sent = 0
        started = monotonic()
        with source.open('rb') as incoming, (staging / 'tracepack.zst').open('xb') as outgoing:
            with _archive_worker([str(zstd), '-q', '-3', '--single-thread', '-c'],
                                 15 + source_size / bytes_per_second, stdin=subprocess.PIPE, stdout=outgoing,
                                 creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS) as process:
                while block := incoming.read(BLOCK_BYTES):
                    sent += len(block)
                    if sent > source_size:
                        raise ValueError('archive_source_grew')
                    sleep(max(0, started + sent / bytes_per_second - monotonic()))
                    process.stdin.write(block)
                    digest.update(block)
                process.stdin.close()
                if process.wait() != 0:
                    raise OSError('archive_compression_failed')
            outgoing.flush()
            os.fsync(outgoing.fileno())
        if sent != source_size or file_identity(source) != before:
            raise ValueError('archive_source_changed')
        receipt = ArchiveReceipt(str(source), first, last, sent, digest.hexdigest())
        with (staging / 'receipt.json').open('xb') as marker:
            marker.write(json.dumps(asdict(receipt), ensure_ascii=False).encode('utf-8'))
            marker.flush()
            os.fsync(marker.fileno())
        if _bundle_receipt(staging, zstd) != receipt or file_identity(source) != before:
            raise ValueError('archive_unstable_before_publication')
        # Windows same-volume directory rename fails if the destination exists.
        staging.rename(final)
    return receipt, True


def rebuild_catalog(archive_root: Path, database: Path, zstd: Path) -> int:
    """Reconstruct the SQLite index from verified published bundles."""
    archive_root, database, zstd = archive_root.absolute(), database.absolute(), zstd.absolute()
    reject_links(archive_root)
    reject_links(database.parent)
    if database.exists():
        reject_links(database)
    count = 0
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute('''CREATE TABLE IF NOT EXISTS trace_pack (
            bundle_path TEXT PRIMARY KEY, source_path TEXT NOT NULL, first_sequence INTEGER NOT NULL,
            last_sequence INTEGER NOT NULL, source_bytes INTEGER NOT NULL, source_sha256 TEXT NOT NULL)''')
        connection.execute('DELETE FROM trace_pack')
        with os.scandir(archive_root) as entries:
            for entry in entries:
                if Path(entry.name).suffix != '.tracepack':
                    continue
                directory = Path(entry.path)
                reject_links(directory)
                if not entry.is_dir(follow_symlinks=False):
                    raise ValueError('archive_bundle_requires_directory')
                verification = _bundle_receipt(directory, zstd)
                connection.execute('INSERT INTO trace_pack VALUES (?, ?, ?, ?, ?, ?)',
                                   (str(directory), *asdict(verification).values()))
                count += 1
    return count


def _restore_staged(bundle: Path, staged: Path, zstd: Path,
                    expected: ArchiveReceipt | None = None) -> ArchiveReceipt:
    with staged.open('xb') as output:
        receipt = _bundle_receipt(bundle, zstd, output, expected)
        output.flush()
        os.fsync(output.fileno())
    if _pack_bounds(staged) != (receipt.first_sequence, receipt.last_sequence):
        raise ValueError('archive_restored_range_mismatch')
    _require_restored_copy(staged, receipt)
    return receipt


def _require_restored_copy(path: Path, receipt: ArchiveReceipt) -> tuple[int, int, int, int, int]:
    reject_links(path)
    before = file_identity(path)
    with path.open('rb') as input_file:
        digest = _digest_stream(input_file, receipt.source_bytes)
    if digest != receipt.source_sha256 or file_identity(path) != before:
        raise ValueError('archive_restored_destination_differs')
    return before


def restore_trace_pack(bundle: Path, restore_root: Path, zstd: Path) -> Path:
    """Restore and validate a pack in a separate directory without overwriting."""
    if os.name != 'nt':
        raise ValueError('archive_requires_windows_publication')
    bundle, restore_root, zstd = bundle.absolute(), restore_root.absolute(), zstd.absolute()
    reject_links(bundle)
    reject_links(restore_root)
    if bundle.suffix != '.tracepack':
        raise ValueError('archive_requires_sealed_pack')
    final = restore_root / bundle.name
    with TemporaryDirectory(prefix='.restore-', dir=restore_root) as work:
        staged = Path(work) / bundle.name
        receipt = _restore_staged(bundle, staged, zstd)
        if final.exists():
            _require_restored_copy(final, receipt)
            return final
        staged.rename(final)
    return final


def _session_packs(session: ClosedTraceSession) -> tuple[ArchiveReceipt, ...]:
    if (not isinstance(session.writer_id, str) or not re.fullmatch(r'[a-f0-9]{32}', session.writer_id)
            or type(session.committed_sequence) is not int or session.committed_sequence < 0):
        raise ValueError('archive_session_identity_invalid')
    expected = 1
    directory = None
    for pack in session.packs:
        if not isinstance(pack.source_path, str):
            raise ValueError('archive_session_pack_invalid')
        source = Path(pack.source_path)
        if (type(pack.first_sequence) is not int or type(pack.last_sequence) is not int
                or not 1 <= pack.first_sequence <= pack.last_sequence <= session.committed_sequence
                or type(pack.source_bytes) is not int or not 0 < pack.source_bytes <= ROLL_BYTES
                or not trace_digest(pack.source_sha256) or not source.is_absolute()
                or source.name != f'{session.writer_id}-{pack.first_sequence:08}.tracepack'
                or (directory is not None and source.parent != directory)):
            raise ValueError('archive_session_pack_invalid')
        if pack.first_sequence < expected:
            raise ValueError('archive_session_duplicate_or_out_of_order')
        if pack.first_sequence > expected:
            raise ValueError('archive_session_sequence_gap')
        directory = source.parent
        expected = pack.last_sequence + 1
    if expected != session.committed_sequence + 1:
        raise ValueError('archive_session_missing_tail')
    return session.packs


def capture_closed_trace_session(writer: TraceContainerWriter) -> ClosedTraceSession:
    """Capture a trusted inventory from a writer that has successfully sealed."""
    with writer._writer_lock:
        if not writer._closed or writer._manual_recovery_required or writer._active is not None:
            raise ValueError('archive_session_requires_normal_close')
        writer_id = writer._instance_id
        committed = writer._committed_sequence
    packs = []
    for path in writer.root.glob(f'{writer_id}-*.tracepack'):
        reject_links(path)
        before = file_identity(path)
        first, last = _pack_bounds(path, writer_id)
        snapshot = snapshot_file(path)
        if tuple(snapshot['identity']) != before:
            raise ValueError('archive_session_source_changed')
        packs.append(ArchiveReceipt(str(path), first, last, snapshot['bytes'], snapshot['sha256']))
    session = ClosedTraceSession(writer_id, committed, tuple(sorted(packs, key=lambda pack: pack.first_sequence)))
    _session_packs(session)
    return session


def read_closed_session_receipt(path: Path) -> ClosedTraceSession:
    """Load the independent closeout inventory before consulting an archive."""
    reject_links(path.absolute())
    before = file_identity(path)
    body = parse_json_object(path.read_text(encoding='utf-8'))
    if (set(body) != {'format', 'writer_id', 'committed_sequence', 'packs'}
            or type(body['format']) is not int or body['format'] != 1 or not isinstance(body['packs'], list)):
        raise ValueError('archive_session_receipt_invalid')
    if any(not isinstance(row, dict) or set(row) != set(ArchiveReceipt.__annotations__) for row in body['packs']):
        raise ValueError('archive_session_receipt_invalid')
    session = ClosedTraceSession(body['writer_id'], body['committed_sequence'],
                                 tuple(ArchiveReceipt(**row) for row in body['packs']))
    _session_packs(session)
    if file_identity(path) != before:
        raise ValueError('archive_session_receipt_changed')
    return session


def save_closed_session_receipt(session: ClosedTraceSession, path: Path) -> None:
    """Publish the independently captured inventory without replacing a receipt."""
    if os.name != 'nt':
        raise ValueError('archive_requires_windows_publication')
    _session_packs(session)
    path = path.absolute()
    reject_links(path.parent)
    with TemporaryDirectory(prefix='.session-receipt-', dir=path.parent) as work:
        staged = Path(work) / 'inventory.json'
        with staged.open('x', encoding='utf-8') as output:
            json.dump({'format': 1, **asdict(session)}, output, ensure_ascii=False)
            output.flush()
            os.fsync(output.fileno())
        if read_closed_session_receipt(staged) != session:
            raise ValueError('archive_session_receipt_changed')
        try:
            staged.rename(path)
        except FileExistsError:
            if read_closed_session_receipt(path) != session:
                raise ValueError('archive_session_receipt_conflict')


def _verify_restored_session(destination: Path, paths: tuple[Path, ...], packs: tuple[ArchiveReceipt, ...]) -> None:
    reject_links(destination)
    if not destination.is_dir():
        raise ValueError('archive_session_destination_differs')
    identity = file_identity(destination)
    if {path.name for path in destination.iterdir()} != {path.name for path in paths}:
        raise ValueError('archive_session_destination_differs')
    verified = [_require_restored_copy(path, pack) for path, pack in zip(paths, packs, strict=True)]
    if file_identity(destination) != identity or any(file_identity(path) != expected
                                                    for path, expected in zip(paths, verified, strict=True)):
        raise ValueError('archive_session_destination_changed')


def restore_trace_session(session: ClosedTraceSession, archive_root: Path, destination: Path,
                          zstd: Path) -> tuple[Path, ...]:
    """Restore a whole closed writer scope against an independent closeout inventory."""
    if os.name != 'nt':
        raise ValueError('archive_requires_windows_publication')
    packs = _session_packs(session)
    archive_root, destination, zstd = archive_root.absolute(), destination.absolute(), zstd.absolute()
    reject_links(archive_root)
    reject_links(destination.parent)
    names = tuple(Path(pack.source_path).name for pack in packs)
    paths = tuple(destination / name for name in names)
    if destination.exists():
        _verify_restored_session(destination, paths, packs)
        return paths

    with TemporaryDirectory(prefix='.restore-session-', dir=destination.parent) as work:
        staging = Path(work) / 'verified'
        staging.mkdir()
        for name, pack in zip(names, packs, strict=True):
            bundle = archive_root / name
            try:
                _restore_staged(bundle, staging / name, zstd, pack)
            except FileNotFoundError as exc:
                raise ValueError('archive_session_missing_pack') from exc
        try:
            staging.rename(destination)
        except FileExistsError:
            _verify_restored_session(destination, paths, packs)
    return paths
