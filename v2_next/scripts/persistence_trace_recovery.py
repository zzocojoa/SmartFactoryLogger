"""Restore independently acknowledged trace bytes without modifying the source."""

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import BinaryIO

from scripts.persistence_audit_inputs import discover_unsealed_sessions, file_identity, reject_links, snapshot_file
from scripts.persistence_trace_container import (
    CHECKPOINT_BODY, CHECKPOINT_SLOT_BYTES, CHECKPOINT_SLOT_STRIDE, OWNER_ID_BYTES, OWNER_RECEIPT_BYTES,
    TraceContainerWriter, _read_exact, _read_frame, _read_header,
)


@dataclass(frozen=True)
class AcknowledgedPrefix:
    container_name: str
    last_sequence: int
    byte_length: int
    sha256: str


@dataclass(frozen=True)
class RecoveryResult:
    first_sequence: int
    last_sequence: int
    retained_tail_bytes: int
    reused: bool


def read_durable_checkpoint(source: Path) -> AcknowledgedPrefix:
    """Read the latest intact independent slot for this exact active pack."""
    source = source.absolute()
    match = re.fullmatch(r'([a-f0-9]{32})-([0-9]{8,})\.open', source.name)
    if not match:
        raise ValueError('invalid_checkpoint_source')
    reject_links(source)
    marker = source.parent / '.container-owner'
    reject_links(marker)
    before = file_identity(marker)
    with marker.open('rb') as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_size, opened.st_mtime_ns, opened.st_ino, opened.st_dev) != (*before[:2], *before[3:]):
            raise ValueError('checkpoint_owner_changed')
        raw = handle.read(OWNER_RECEIPT_BYTES + 1)
        after = os.fstat(handle.fileno())
        if (opened.st_size, opened.st_mtime_ns, opened.st_ino, opened.st_dev) != (
                after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev):
            raise ValueError('checkpoint_owner_changed')
    if file_identity(marker) != before:
        raise ValueError('checkpoint_owner_changed')
    writer = match[1].encode('ascii')
    if len(raw) != OWNER_RECEIPT_BYTES or raw[:OWNER_ID_BYTES] != writer:
        raise ValueError('durable_checkpoint_unavailable')
    candidates: list[AcknowledgedPrefix] = []
    for index in range(2):
        offset = CHECKPOINT_SLOT_STRIDE * (1 + index)
        slot = raw[offset:offset + CHECKPOINT_SLOT_BYTES]
        body, checksum = slot[:-32], slot[-32:]
        if sha256(writer + body).digest() != checksum:
            continue
        first, last, length, digest = CHECKPOINT_BODY.unpack(body)
        if (first < 1 or last < first or not length or last % 2 != index
                or source.name != f'{match[1]}-{first:08}.open'):
            continue
        candidates.append(AcknowledgedPrefix(source.name, last, length, digest.hex()))
    if not candidates:
        raise ValueError('durable_checkpoint_unavailable')
    return max(candidates, key=lambda receipt: receipt.last_sequence)


def restore_checkpointed_prefix(source: Path, destination: Path) -> RecoveryResult:
    """Restore only a durable checkpoint from a stopped owner's unchanged source."""
    return restore_acknowledged_prefix(source, read_durable_checkpoint(source), destination)


def capture_acknowledged_prefix(writer: TraceContainerWriter) -> AcknowledgedPrefix:
    """Capture a live confirmed boundary for an independent recovery receipt."""
    with writer._writer_lock:
        active = writer._active
        if active is None or writer._manual_recovery_required:
            raise ValueError('no_live_acknowledged_prefix')
        writer._check_latest_publication()
        checked = snapshot_file(active)
        writer._check_latest_publication()
        return AcknowledgedPrefix(active.name, writer._committed_sequence, checked['bytes'], checked['sha256'])


class _CheckedPrefix:
    def __init__(self, handle: BinaryIO, length: int):
        self.handle = handle
        self.remaining = length
        self.digest = sha256()

    def read(self, count: int) -> bytes:
        data = self.handle.read(min(count, self.remaining))
        self.remaining -= len(data)
        self.digest.update(data)
        return data


def _confirm_v1(path: Path, payload: bytes) -> None:
    if path.is_symlink():
        raise ValueError('recovery_output_conflict')
    checked = snapshot_file(path)
    if checked['bytes'] != len(payload) or checked['sha256'] != sha256(payload).hexdigest():
        raise ValueError('recovery_output_conflict')


def _collect(source: Path, checkpoint: AcknowledgedPrefix, staged: Path | None,
             destination: Path) -> tuple[int, int]:
    before = file_identity(source)
    if checkpoint.byte_length > before[0]:
        raise ValueError('acknowledged_prefix_missing_bytes')
    with source.open('rb') as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_size, opened.st_mtime_ns, opened.st_ino, opened.st_dev) != (*before[:2], *before[3:]):
            raise ValueError('recovery_source_changed')
        prefix = _CheckedPrefix(handle, checkpoint.byte_length)
        first, metadata, header_digest = _read_header(prefix)
        writer = metadata['writer']
        if (not re.fullmatch(r'[a-f0-9]{32}', writer)
                or source.name != f'{writer}-{first:08}.open'
                or checkpoint.last_sequence < first):
            raise ValueError('recovery_receipt_identity_mismatch')
        for sequence in range(first, checkpoint.last_sequence + 1):
            payload, _ = _read_frame(prefix, _read_exact(prefix, 4), sequence, metadata, header_digest)
            name = f'{writer}-{sequence:08}.trace.jsonl'
            if staged is None:
                _confirm_v1(destination / name, payload)
            else:
                path = staged / name
                with path.open('xb') as output:
                    if output.write(payload) != len(payload):
                        raise OSError('recovery_short_write')
                    output.flush()
                    os.fsync(output.fileno())
                _confirm_v1(path, payload)
        if prefix.remaining or prefix.digest.hexdigest() != checkpoint.sha256:
            raise ValueError('acknowledged_prefix_digest_or_boundary_mismatch')
    reject_links(source)
    if before != file_identity(source):
        raise ValueError('recovery_source_changed')
    return first, before[0] - checkpoint.byte_length


def restore_acknowledged_prefix(source: Path, checkpoint: AcknowledgedPrefix,
                               destination: Path) -> RecoveryResult:
    """Publish a complete V1 recovery directory for a stopped, fenced owner.

    The receipt must come from outside the interrupted file. A frame found in
    that file alone does not prove an acknowledgement. The source is read-only,
    including any complete-but-unacknowledged frames and all partial bytes.
    """
    source = source.absolute()
    destination = destination.absolute()
    if (source.suffix != '.open' or source.name != checkpoint.container_name
            or type(checkpoint.last_sequence) is not int or checkpoint.last_sequence < 1
            or type(checkpoint.byte_length) is not int or checkpoint.byte_length < 1
            or not isinstance(checkpoint.sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', checkpoint.sha256)):
        raise ValueError('invalid_recovery_receipt')
    reject_links(source)
    reject_links(destination.parent)
    if destination.exists():
        reject_links(destination)
        if not destination.is_dir():
            raise ValueError('recovery_output_conflict')
        first, tail = _collect(source, checkpoint, None, destination)
        if sum(1 for _ in destination.iterdir()) != checkpoint.last_sequence - first + 1:
            raise ValueError('recovery_output_conflict')
        return RecoveryResult(first, checkpoint.last_sequence, tail, reused=True)

    with TemporaryDirectory(prefix='.trace-restore-', dir=destination.parent) as work:
        staged = Path(work) / 'verified'
        staged.mkdir()
        first, tail = _collect(source, checkpoint, staged, destination)
        if destination.exists():
            raise ValueError('recovery_output_conflict')
        # Same-volume publication. Windows rename refuses an existing target.
        staged.rename(destination)
    return RecoveryResult(first, checkpoint.last_sequence, tail, reused=False)


def main() -> None:
    import argparse
    import json
    from dataclasses import asdict

    parser = argparse.ArgumentParser(description='Restore a stopped V2 owner’s independently confirmed prefix to a new directory.')
    parser.add_argument('--source', required=True, type=Path, help='Unmodified .open file of the stopped owner')
    parser.add_argument('--destination', required=True, type=Path, help='Separate recovery directory')
    args = parser.parse_args()
    result = restore_checkpointed_prefix(args.source, args.destination)
    print(json.dumps(asdict(result), sort_keys=True))


if __name__ == '__main__':
    main()
