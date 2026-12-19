"""Uncompressed V2 trace-container writer and bounded sealed-file reader."""

from contextlib import nullcontext
from hashlib import sha256
from itertools import chain
import json
import os
from pathlib import Path
import stat
from struct import Struct
from threading import Lock
from time import monotonic
from typing import Any, BinaryIO, Callable, Iterable, Iterator, Mapping, Protocol

from backend.FacilityData.persistence_trace import (
    PersistenceTraceWriter,
    TRACE_READBACK_BYTES,
    TRACE_SEGMENT_BYTE_LIMIT,
    TRACE_SEGMENT_RECORD_LIMIT,
    _TraceContentUncertain,
    _TraceSegment,
)
from backend.Observability.persistence_timing import end_temperature_stage, start_temperature_stage
from scripts.persistence_audit_inputs import discover_unsealed_sessions, file_identity, parse_json_object, reject_links


MAGIC = b'SFLTRC2\0'
SIZE = Struct('>I')
FRAME = Struct('>4sQII')
BOUNDARY = Struct('>4sQ32s')
HEADER_LIMIT = 4096
ROLL_BYTES = 64 * 1024**2
ROLL_SECONDS = 3600.0
OWNER_ID_BYTES = 32
CHECKPOINT_BODY = Struct('>QQQ32s')
CHECKPOINT_SLOT_BYTES = CHECKPOINT_BODY.size + 32
CHECKPOINT_SLOT_STRIDE = 4096
OWNER_RECEIPT_BYTES = 3 * CHECKPOINT_SLOT_STRIDE


def _write_all(handle: BinaryIO, data: bytes | bytearray) -> None:
    if handle.write(data) != len(data):
        raise _TraceContentUncertain('container_short_write')


class _Readable(Protocol):
    def read(self, count: int) -> bytes: ...


def _read_exact(handle: _Readable, count: int) -> bytes:
    result = handle.read(count)
    if len(result) != count:
        raise ValueError('container_incomplete')
    return result


def _confirm(handle: BinaryIO, parts: Iterable[bytes]) -> None:
    # The base writer reserves this readback workspace while publication runs.
    stage = start_temperature_stage()
    buffer = memoryview(bytearray(TRACE_READBACK_BYTES))
    for part in parts:
        expected = memoryview(part)
        for offset in range(0, len(expected), len(buffer)):
            chunk = expected[offset:offset + len(buffer)]
            actual = buffer[:len(chunk)]
            if handle.readinto(actual) != len(chunk) or actual != chunk:
                raise _TraceContentUncertain('container_readback_mismatch')
    end_temperature_stage(stage, "readback")


def _footer(header_digest: bytes, sequence: int, last_digest: bytes) -> bytes:
    seal = sha256(header_digest + sequence.to_bytes(8, 'big') + last_digest).digest()
    return BOUNDARY.pack(b'SEAL', sequence, seal)


def _handle_signature(handle: BinaryIO) -> tuple[int, int, int, int]:
    stage = start_temperature_stage()
    info = os.fstat(handle.fileno())
    end_temperature_stage(stage, "handle_identity")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _sync(handle: BinaryIO, name: str) -> None:
    stage = start_temperature_stage()
    os.fsync(handle.fileno())
    end_temperature_stage(stage, name)


class TraceContainerWriter(PersistenceTraceWriter):
    """Reuse the pending queue, retry policy and commit accounting of the V1 writer."""
    format_name = "container-v2"

    def __init__(self, root: Path, producer_id: str, *, clock: Callable[[], float] = monotonic,
                 config_generation: int | None = None, roll_bytes: int = ROLL_BYTES,
                 roll_seconds: float = ROLL_SECONDS, retain_open_handle: bool = False,
                 coalesce_small_frames: bool = False, defer_owner: bool = False,
                 durable_receipts: bool = False, recovery_base: Path | None = None,
                 recovery_stream: str | None = None) -> None:
        super().__init__(root.absolute(), producer_id, clock=clock, config_generation=config_generation)
        if roll_bytes <= 2 * BOUNDARY.size or roll_seconds <= 0:
            raise ValueError('invalid_container_roll_limit')
        self.roll_bytes = roll_bytes
        self.roll_seconds = roll_seconds
        self._seal_gate = Lock()
        self._closed = False
        self._active: Path | None = None
        self._retain_open_handle = retain_open_handle
        self._coalesce_small_frames = coalesce_small_frames
        self._held_handle: BinaryIO | None = None
        self._opened_at = 0.0
        self._header_digest = b''
        self._last_digest = b''
        self._owner_path = self.root / '.container-owner'
        self._owner_signature: tuple[int, int, int, int] | None = None
        self._owner_handle: BinaryIO | None = None
        self._durable_receipts = durable_receipts
        self._prefix_digest = sha256()
        self._pack_first_sequence = 0
        self._checkpoint_uncertain_handle: BinaryIO | None = None
        self._recovery_base = recovery_base
        self._recovery_stream = recovery_stream
        self._previous_recovery: dict[str, Any] = {
            'status': 'NOT_SCANNED' if recovery_base is not None else 'NOT_APPLICABLE',
            'unsealed_count': 0, 'scan_error_count': 0, 'sessions': [],
        }
        if not defer_owner:
            self._create_owner()

    def _create_owner(self) -> None:
        # The application's producers construct recorders before entering the
        # writer thread. Directory creation and owner fsync belong to that thread.
        if self._recovery_base is not None and self._previous_recovery['status'] == 'NOT_SCANNED':
            previous = discover_unsealed_sessions(self._recovery_base, self._recovery_stream, self.root)
            with self._lock:
                self._previous_recovery = previous
        self._prepare_owner_directory()
        retain_owner = self._durable_receipts and self._retain_open_handle
        owner = self._owner_path.open('x+b' if retain_owner else 'xb', buffering=0)
        if retain_owner:
            self._owner_handle = owner
        try:
            with (nullcontext(owner) if retain_owner else owner):
                _write_all(owner, self._instance_id.encode('ascii'))
                if self._durable_receipts:
                    # Extend with zeros without allocating a multi-block
                    # buffer from the pending-record workspace.
                    owner.seek(OWNER_RECEIPT_BYTES - 1)
                    _write_all(owner, b'\0')
                _sync(owner, "owner_sync")
            self._owner_signature = self._file_identity(self._owner_path)
        except OSError as exc:
            if retain_owner:
                self._release_owner_handle()
            elif not owner.closed:
                with self._lock:
                    self._uncertain_access_handle = owner
            raise _TraceContentUncertain('container_owner_creation_uncertain') from exc

    def _prepare_owner_directory(self) -> None:
        existing = self.root
        while True:
            try:
                info = existing.lstat()
                break
            except FileNotFoundError:
                if existing.parent == existing:
                    raise FileNotFoundError('container_volume_unavailable')
                existing = existing.parent
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise _TraceContentUncertain('container_unsafe_path')
        try:
            if existing.parent != existing:
                reject_links(existing.parent)
            if existing != self.root:
                self.root.mkdir(parents=True, exist_ok=True)
                reject_links(self.root)
        except ValueError as exc:
            raise _TraceContentUncertain('container_unsafe_path') from exc
        with os.scandir(self.root) as entries:
            if any(entry.name.lower().endswith('.open') for entry in entries):
                raise _TraceContentUncertain('container_requires_recovery')

    def append(self, record: Mapping[str, Any]) -> int | None:
        with self._seal_gate:
            if self._closed:
                return None
            return super().append(record)

    def _open_header(self, seq: int) -> bytes:
        metadata = json.dumps({'format': 2, 'producer': self.producer_id, 'writer': self._instance_id,
                               'generation': self._config_generation, 'destination': self._destination_key,
                               'first_sequence': seq}, sort_keys=True, separators=(',', ':')).encode('ascii')
        if len(metadata) > HEADER_LIMIT:
            raise _TraceContentUncertain('container_header_too_large')
        return MAGIC + SIZE.pack(len(metadata)) + metadata

    def _release_held_handle(self) -> None:
        handle, self._held_handle = self._held_handle, None
        if handle is None:
            return
        try:
            handle.close()
        except OSError as exc:
            if not handle.closed:
                with self._lock:
                    self._uncertain_access_handle = handle
            raise _TraceContentUncertain('container_handle_close_needs_recovery') from exc

    def _release_owner_handle(self) -> None:
        handle, self._owner_handle = self._owner_handle, None
        if handle is None:
            return
        try:
            handle.close()
        except OSError as exc:
            if not handle.closed:
                self._checkpoint_uncertain_handle = handle
            raise _TraceContentUncertain('container_owner_close_needs_recovery') from exc

    def _release_owned_handles(self) -> None:
        try:
            self._release_held_handle()
        finally:
            self._release_owner_handle()

    def _check_latest_publication(self) -> None:
        handle = self._held_handle
        if handle is None:
            super()._check_latest_publication()
            return
        assert self._latest_publication is not None
        path, expected = self._latest_publication
        try:
            if _handle_signature(handle) != expected or self._file_identity(path) != expected:
                raise _TraceContentUncertain('container_held_identity_changed')
        except OSError as exc:
            self._release_held_handle()
            raise _TraceContentUncertain('container_held_identity_changed') from exc

    def _publish(self, segment: _TraceSegment) -> tuple[Path, tuple[int, int, int, int]]:
        try:
            return self._append_frame(segment)
        except _TraceContentUncertain:
            self._release_owned_handles()
            raise

    def probe_storage(self) -> None:
        super().probe_storage()
        if not self._retain_open_handle:
            return
        with self._lock:
            blocked = self._manual_recovery_required
        if blocked:
            # The directory probe can enter manual recovery independently
            # of the active file's identity check.
            with self._writer_lock:
                try:
                    self._release_owned_handles()
                except _TraceContentUncertain as exc:
                    with self._lock:
                        self._last_error = str(exc)

    def _append_frame(self, segment: _TraceSegment) -> tuple[Path, tuple[int, int, int, int]]:
        if self._owner_signature is None:
            try:
                self._create_owner()
            except FileExistsError as exc:
                raise _TraceContentUncertain('container_owner_conflict') from exc
        if self._file_identity(self._owner_path) != self._owner_signature:
            raise _TraceContentUncertain('container_owner_changed')
        if segment.sequence != self._committed_sequence + 1:
            raise _TraceContentUncertain('container_sequence_changed')

        frame_size = FRAME.size + segment.size + BOUNDARY.size
        if self._active is not None:
            assert self._latest_publication is not None
            previous = self._latest_publication[1]
            if self.clock() - self._opened_at >= self.roll_seconds or previous[2] + frame_size + BOUNDARY.size > self.roll_bytes:
                self._seal_file()

        initial = self._active is None
        if initial:
            self._check_latest_publication()
        header = self._open_header(segment.sequence) if initial else b''
        write_size = len(header) + frame_size
        if write_size + BOUNDARY.size > self.roll_bytes:
            raise _TraceContentUncertain('container_frame_too_large')
        path = (self.root / f'{self._instance_id}-{segment.sequence:08}.open') if initial else self._active
        assert path is not None
        if self._held_handle is not None:
            self._check_latest_publication()
        header_digest = sha256(header).digest() if initial else self._header_digest
        frame_header = FRAME.pack(b'REC2', segment.sequence, len(segment.records), segment.size)
        digest = sha256(header_digest + frame_header)
        for part in chain((segment.header,), segment.records):
            digest.update(part)
        last_digest = digest.digest()
        end = BOUNDARY.pack(b'CMIT', segment.sequence, last_digest)
        prefix = (header, frame_header, segment.header)

        # Failure before opening preserves the base writer's retry policy.
        # After a handle is open, a failed write/readback may leave a prefix on disk.
        try:
            handle = self._held_handle
            if handle is None:
                handle = path.open('x+b' if initial else 'r+b', buffering=0)
                if self._retain_open_handle:
                    self._held_handle = handle
        except FileExistsError as exc:
            raise _TraceContentUncertain('container_open_collision') from exc
        except FileNotFoundError as exc:
            if not initial:
                raise _TraceContentUncertain('container_active_missing') from exc
            raise
        try:
            with (nullcontext(handle) if self._retain_open_handle else handle):
                if initial:
                    expected = 0
                else:
                    assert self._latest_publication is not None
                    current = _handle_signature(handle)
                    if current != self._latest_publication[1]:
                        raise _TraceContentUncertain('container_append_handle_changed')
                    expected = current[2]
                handle.seek(expected)
                parts = chain(prefix, segment.records, (end,))
                write_stage = start_temperature_stage()
                if self._coalesce_small_frames and write_size <= min(4096, TRACE_READBACK_BYTES):
                    # Release the shared workspace before allocating readback storage.
                    packed = bytearray(write_size)
                    offset = 0
                    for part in parts:
                        next_offset = offset + len(part)
                        packed[offset:next_offset] = part
                        offset = next_offset
                    _write_all(handle, packed)
                    del packed
                else:
                    for part in parts:
                        _write_all(handle, part)
                end_temperature_stage(write_stage, "data_write")
                _sync(handle, "data_sync")
                handle.seek(expected)
                _confirm(handle, chain(prefix, segment.records, (end,)))
                if handle.read(1):
                    raise _TraceContentUncertain('container_unexpected_tail')
                signature = _handle_signature(handle)
            if self._file_identity(path) != signature:
                raise _TraceContentUncertain('container_path_changed_after_readback')
        except _TraceContentUncertain:
            raise
        except OSError as exc:
            raise _TraceContentUncertain('container_append_needs_recovery') from exc

        if initial:
            self._active = path
            self._opened_at = self.clock()
            self._header_digest = header_digest
            self._pack_first_sequence = segment.sequence
            self._prefix_digest = sha256()
        if self._durable_receipts:
            # These are exactly the bytes just synchronized and read back.
            for part in chain(prefix, segment.records, (end,)):
                self._prefix_digest.update(part)
        self._last_digest = last_digest
        return path, signature

    def _confirm_publication(self, segment: _TraceSegment,
                             publication: tuple[Path, tuple[int, int, int, int]]) -> None:
        if not self._durable_receipts:
            return
        assert self._active == publication[0]
        writer = self._instance_id.encode('ascii')
        sequence = segment.sequence
        body = CHECKPOINT_BODY.pack(self._pack_first_sequence, sequence,
                                    publication[1][2], self._prefix_digest.digest())
        slot = body + sha256(writer + body).digest()
        offset = CHECKPOINT_SLOT_STRIDE * (1 + sequence % 2)
        retained = self._owner_handle
        owner = retained
        try:
            if owner is None:
                owner = self._owner_path.open('r+b', buffering=0)
            with (nullcontext(owner) if retained is not None else owner):
                if (_handle_signature(owner) != self._owner_signature
                        or self._file_identity(self._owner_path) != self._owner_signature):
                    raise _TraceContentUncertain('container_checkpoint_owner_changed')
                owner.seek(0)
                if owner.read(OWNER_ID_BYTES) != writer:
                    raise _TraceContentUncertain('container_checkpoint_owner_changed')
                owner.seek(offset)
                write_stage = start_temperature_stage()
                _write_all(owner, slot)
                end_temperature_stage(write_stage, "receipt_write")
                _sync(owner, "receipt_sync")
                owner.seek(offset)
                _confirm(owner, (slot,))
                signature = _handle_signature(owner)
            if self._file_identity(self._owner_path) != signature:
                raise _TraceContentUncertain('container_checkpoint_owner_changed')
            self._owner_signature = signature
        except OSError as exc:
            if retained is None and owner is not None and not owner.closed:
                self._checkpoint_uncertain_handle = owner
            self._release_owned_handles()
            if isinstance(exc, _TraceContentUncertain):
                raise
            raise _TraceContentUncertain('container_checkpoint_write_failed') from exc

    def snapshot(self) -> dict[str, Any]:
        state = super().snapshot()
        with self._lock:
            state['trace_root'] = str(self.root)
            state['recovery_checkpoint_sequence'] = state['committed_segment_seq'] if self._durable_receipts else 0
            state['previous_recovery'] = {**self._previous_recovery,
                                         'sessions': list(self._previous_recovery['sessions'])}
            state['unresolved_access_handle_count'] += int(self._checkpoint_uncertain_handle is not None)
        return state

    def _seal_file(self) -> None:
        path = self._active
        assert path is not None and self._latest_publication is not None
        footer = _footer(self._header_digest, self._committed_sequence, self._last_digest)
        final = path.with_suffix('.tracepack')
        try:
            held = self._held_handle
            if held is not None:
                self._check_latest_publication()
            with (nullcontext(held) if held is not None else path.open('r+b', buffering=0)) as handle:
                before = _handle_signature(handle)
                if before != self._latest_publication[1]:
                    raise _TraceContentUncertain('container_seal_handle_changed')
                handle.seek(before[2])
                _write_all(handle, footer)
                _sync(handle, "seal_sync")
                handle.seek(before[2])
                _confirm(handle, (footer,))
                if handle.read(1):
                    raise _TraceContentUncertain('container_unexpected_tail')
                signature = _handle_signature(handle)
            self._release_held_handle()
            if self._file_identity(path) != signature or final.exists():
                raise _TraceContentUncertain('container_seal_path_changed')
            # This prototype is exercised on Windows, where rename does not overwrite.
            path.rename(final)
            if self._file_identity(final) != signature:
                raise _TraceContentUncertain('container_seal_identity_changed')
        except _TraceContentUncertain:
            self._release_held_handle()
            raise
        except OSError as exc:
            self._release_held_handle()
            raise _TraceContentUncertain('container_seal_needs_recovery') from exc
        self._latest_publication = final, signature
        self._active = None

    def seal(self) -> bool:
        """Seal only after the caller drained the pending queue."""
        with self._writer_lock, self._seal_gate:
            if self._closed:
                return not self._manual_recovery_required
            with self._lock:
                if self._segments or self._manual_recovery_required:
                    return False
            if self._owner_signature is None:
                self._closed = True
                return True
            try:
                self._check_latest_publication()
                if self._file_identity(self._owner_path) != self._owner_signature:
                    raise _TraceContentUncertain('container_owner_changed')
                if self._active is not None:
                    self._seal_file()
                self._release_owner_handle()
                if self._file_identity(self._owner_path) != self._owner_signature:
                    raise _TraceContentUncertain('container_owner_changed')
                self._owner_path.unlink()
            except OSError as exc:
                error = str(exc) if isinstance(exc, _TraceContentUncertain) else 'container_close_needs_recovery'
                try:
                    self._release_owned_handles()
                except _TraceContentUncertain as exc:
                    error = str(exc)
                with self._lock:
                    self._failure_count += 1
                    self._incomplete = self._manual_recovery_required = True
                    self._current_storage_availability = 'blocked'
                    self._last_error = error
                return False
            self._closed = True
            return True

    def release_resources(self) -> bool:
        """Release the handle on a stopped writer while preserving unfinished bytes."""
        with self._writer_lock, self._seal_gate:
            if self._closed:
                return not self._manual_recovery_required
            self._closed = True
            try:
                self._release_owned_handles()
            except _TraceContentUncertain as exc:
                with self._lock:
                    self._last_error = str(exc)
            with self._lock:
                if self._owner_signature is None and not self._segments and not self._manual_recovery_required:
                    return True
                self._incomplete = self._manual_recovery_required = True
                self._current_storage_availability = 'blocked'
                if self._last_error is None:
                    self._last_error = 'container_unsealed_owner_requires_recovery'
            return False


def _read_header(handle: _Readable) -> tuple[int, dict, bytes]:
    if _read_exact(handle, len(MAGIC)) != MAGIC:
        raise ValueError('container_invalid_magic')
    length = _read_exact(handle, SIZE.size)
    size, = SIZE.unpack(length)
    if not 0 < size <= HEADER_LIMIT:
        raise ValueError('container_invalid_header_length')
    body = _read_exact(handle, size)
    metadata = parse_json_object(body.decode('ascii'))
    sequence = metadata.get('first_sequence')
    if (metadata.get('format') != 2 or type(sequence) is not int or sequence < 1
            or not all(isinstance(metadata.get(key), str) and metadata[key] for key in ('producer', 'writer', 'destination'))):
        raise ValueError('container_invalid_header')
    return sequence, metadata, sha256(MAGIC + length + body).digest()


def _read_frame(handle: _Readable, prefix: bytes, sequence: int, metadata: dict,
                header_digest: bytes) -> tuple[bytes, bytes]:
    frame = prefix + _read_exact(handle, FRAME.size - 4)
    _, received, records, length_bytes = FRAME.unpack(frame)
    if (prefix != b'REC2' or received != sequence or not 1 <= records <= TRACE_SEGMENT_RECORD_LIMIT
            or not 1 <= length_bytes <= TRACE_SEGMENT_BYTE_LIMIT):
        raise ValueError('container_invalid_frame')
    payload = _read_exact(handle, length_bytes)
    digest = sha256(header_digest + frame)
    digest.update(payload)
    last = digest.digest()
    if _read_exact(handle, BOUNDARY.size) != BOUNDARY.pack(b'CMIT', sequence, last):
        raise ValueError('container_invalid_commit')
    header = parse_json_object(payload.partition(b'\n')[0].decode('utf-8'))
    if (not payload.endswith(b'\n') or payload.count(b'\n') != records + 1
            or header != {'schema_version': 1, 'producer_instance_id': metadata['producer'],
                          'writer_instance_id': metadata['writer'], 'segment_id': sequence}):
        raise ValueError('container_payload_identity_mismatch')
    return payload, last


class _HashingReader:
    def __init__(self, handle: BinaryIO, digest: Any):
        self.handle = handle
        self.digest = digest

    def read(self, count: int) -> bytes:
        body = self.handle.read(count)
        self.digest.update(body)
        return body


def iter_sealed_frames(path: Path, *, digest: Any = None) -> Iterator[tuple[int, bytes]]:
    """Yield bounded bodies provisionally; exhaust the iterator before accepting them."""
    if path.suffix.lower() != '.tracepack':
        raise ValueError('container_not_sealed')
    reject_links(path.absolute())
    before = file_identity(path)
    with path.open('rb') as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_size, opened.st_mtime_ns, opened.st_ino, opened.st_dev) != (*before[:2], *before[3:]):
            raise ValueError('container_changed_during_read')
        reader = _HashingReader(handle, digest) if digest is not None else handle
        first, metadata, header_digest = _read_header(reader)
        sequence = first
        last = b''
        while True:
            prefix = _read_exact(reader, 4)
            if prefix == b'SEAL':
                boundary = prefix + _read_exact(reader, BOUNDARY.size - 4)
                if sequence == first or boundary != _footer(header_digest, sequence - 1, last) or reader.read(1):
                    raise ValueError('container_invalid_footer')
                after = os.fstat(handle.fileno())
                reject_links(path.absolute())
                if (before != file_identity(path)
                        or (opened.st_size, opened.st_mtime_ns, opened.st_ino, opened.st_dev) !=
                           (after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev)):
                    raise ValueError('container_changed_during_read')
                return
            payload, last = _read_frame(reader, prefix, sequence, metadata, header_digest)
            yield sequence, payload
            sequence += 1


def inspect_sealed_pack(path: Path) -> dict[str, Any]:
    """Check the complete pack and hash its physical bytes in one bounded pass."""
    reject_links(path.absolute())
    before = file_identity(path)
    digest = sha256()
    for _ in iter_sealed_frames(path, digest=digest):
        pass
    if before != file_identity(path):
        raise ValueError('container_changed_during_read')
    return {'path': str(path), 'bytes': before[0], 'sha256': digest.hexdigest(), 'identity': list(before)}


def iter_verified_sealed_frames(path: Path, snapshot: Mapping[str, Any]) -> Iterator[tuple[int, bytes]]:
    """After preflight, stream the same pinned pack and recheck the parsed bytes."""
    if tuple(snapshot['identity']) != file_identity(path):
        raise ValueError('container_changed_during_read')
    digest = sha256()
    yield from iter_sealed_frames(path, digest=digest)
    if tuple(snapshot['identity']) != file_identity(path) or snapshot['sha256'] != digest.hexdigest():
        raise ValueError('container_changed_during_read')
