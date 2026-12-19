"""Independent wire-format and input checks shared by the offline fact audits."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Iterator


# On-disk version 1 trace segments published by PersistenceTraceWriter.
TRACE_BYTE_LIMIT = 1024**2
TRACE_RECORD_LIMIT = 1000


def trace_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value) and value.isascii()


def trace_integer(value: Any, minimum: int = 1) -> bool:
    return type(value) is int and minimum <= value <= 2**63 - 1


def records_admission_rejection(record: dict[str, Any], stream: str) -> bool:
    if record.get("kind") == f"{stream}_producer_summary":
        return trace_integer(record.get("rejected_count"))
    return record.get("kind") == f"{stream}_disposition_range" and record.get("status") in (
        "REJECTED_FULL", "REJECTED_LIMIT", "REJECTED_UNAVAILABLE", "REJECTED_CLOSED", "INVALID",
    )


def trace_digest(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def file_identity(path: Path) -> tuple[int, int, int, int, int]:
    return _file_identity(path.stat())


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_dev


def reject_links(path: Path) -> None:
    for component in (path, *path.parents):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("symlink_or_reparse_point")


def _is_link(info: os.stat_result) -> bool:
    return bool(stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def discover_unsealed_sessions(trace_base: Path, stream: str | None, current: Path) -> dict[str, Any]:
    """Inspect session directories only; never infer that another owner's process is stopped."""
    if stream not in ('csv', 'temperature', 'image'):
        raise ValueError('invalid_recovery_stream')
    base = trace_base.absolute()
    current = current.absolute()
    result: dict[str, Any] = {'status': 'NONE', 'unsealed_count': 0, 'scan_error_count': 0, 'sessions': []}

    def inspect(session: Path, *, legacy: bool) -> None:
        if session == current:
            return
        marker = session / '.container-owner'
        try:
            info = marker.lstat()
            has_owner = True
            if _is_link(info) or not stat.S_ISREG(info.st_mode):
                result['scan_error_count'] += 1
        except FileNotFoundError:
            has_owner = False
        except OSError:
            result['scan_error_count'] += 1
            return
        # Old V1 session directories can hold millions of segment files.
        # Only inspect their contents if a V2 owner marker identifies them.
        if legacy and not has_owner:
            return
        open_count = 0
        samples: list[str] = []
        try:
            with os.scandir(session) as entries:
                for entry in entries:
                    if not entry.name.lower().endswith('.open'):
                        continue
                    open_count += 1
                    if len(samples) < 3:
                        samples.append(entry.path)
                    if _is_link(entry.stat(follow_symlinks=False)):
                        result['scan_error_count'] += 1
        except OSError:
            result['scan_error_count'] += 1
        if has_owner or open_count:
            result['unsealed_count'] += 1
            if len(result['sessions']) < 32:
                result['sessions'].append({'session': str(session), 'owner_marker': has_owner,
                                           'open_count': open_count, 'open_paths': samples})

    def scan(parent: Path, *, legacy: bool) -> None:
        try:
            reject_links(parent)
            with os.scandir(parent) as entries:
                for entry in entries:
                    if legacy and stream == 'csv' and entry.name in ('image', 'temperature', 'container-v2'):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if _is_link(info):
                            result['scan_error_count'] += 1
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            inspect(Path(entry.path), legacy=legacy)
                    except OSError:
                        result['scan_error_count'] += 1
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            result['scan_error_count'] += 1

    scan(base / 'container-v2' / stream, legacy=False)
    scan(base if stream == 'csv' else base / stream, legacy=True)
    if result['scan_error_count']:
        result['status'] = 'SCAN_FAILED'
    elif result['unsealed_count']:
        result['status'] = 'UNRESOLVED'
    return result


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def snapshot_file(path: Path) -> dict[str, Any]:
    reject_links(path)
    if not path.is_file():
        raise ValueError("regular_input_file_required")
    before = file_identity(path)
    digest = sha256_file(path)
    if before != file_identity(path):
        raise ValueError("input_changed_during_read")
    return {"path": str(path), "bytes": before[0], "sha256": digest, "identity": list(before)}


def parse_json_object(text: str) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate_json_key")
        return result

    result = json.loads(text, object_pairs_hook=unique)
    if not isinstance(result, dict):
        raise ValueError("json_object_required")
    return result


def _decode_trace_payload(payload: bytes) -> tuple[tuple[str, str, int], list[dict[str, Any]]]:
    if len(payload) > TRACE_BYTE_LIMIT or not payload.endswith(b"\n"):
        raise ValueError("invalid_trace_size_or_termination")
    lines = payload[:-1].split(b"\n")
    if not 2 <= len(lines) <= TRACE_RECORD_LIMIT + 1:
        raise ValueError("invalid_trace_record_count")
    header = parse_json_object(lines[0].decode("utf-8"))
    producer, writer, segment = (header.get(key) for key in ("producer_instance_id", "writer_instance_id", "segment_id"))
    version = header.get("schema_version")
    if type(version) is int and version != 1:
        raise ValueError("unsupported_trace_schema")
    if type(version) is not int or not trace_text(producer) or not trace_text(writer) or not trace_integer(segment):
        raise ValueError("invalid_trace_header")
    records = [parse_json_object(line.decode("utf-8")) for line in lines[1:]]
    header_fields = {"schema_version", "producer_instance_id", "writer_instance_id", "segment_id"}
    if any("kind" not in record and header_fields <= record.keys() for record in records):
        raise ValueError("unexpected_trace_segment_header")
    return (producer, writer, segment), records


def read_trace_segment(path: Path) -> tuple[tuple[str, str, int], list[dict[str, Any]], dict[str, Any]]:
    if path.suffix.lower() in (".pending", ".open"):
        raise ValueError("unpublished_trace_segment")
    reject_links(path)
    if not path.is_file():
        raise ValueError("invalid_trace_file")
    before = file_identity(path)
    with path.open("rb") as handle:
        opened = _file_identity(os.fstat(handle.fileno()))
        # Windows reports different ctime semantics for path and handle stats.
        if opened[:2] != before[:2] or opened[3:] != before[3:]:
            raise ValueError("trace_changed_during_read")
        payload = handle.read(TRACE_BYTE_LIMIT + 1)
        if _file_identity(os.fstat(handle.fileno())) != opened:
            raise ValueError("trace_changed_during_read")
    identity, records = _decode_trace_payload(payload)
    reject_links(path)
    if before != file_identity(path):
        raise ValueError("trace_changed_during_read")
    snapshot = {"path": str(path), "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                "identity": list(before)}
    return identity, records, snapshot


def read_trace_segments(path: Path) -> Iterator[tuple[tuple[str, str, int], list[dict[str, Any]], dict[str, Any]]]:
    """Stream logical records and a single physical-file pin for either format."""
    if path.suffix.lower() != ".tracepack":
        yield read_trace_segment(path)
        return
    from scripts.persistence_trace_container import inspect_sealed_pack, iter_verified_sealed_frames
    snapshot = inspect_sealed_pack(path)
    for sequence, payload in iter_verified_sealed_frames(path, snapshot):
        identity, records = _decode_trace_payload(payload)
        if identity[2] != sequence:
            raise ValueError("container_payload_identity_mismatch")
        yield identity, records, snapshot


def fact_row_digest(contract: str, header: list[str], row: list[str]) -> str:
    payload = json.dumps({"contract_version": contract, "columns": header, "values": row},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
