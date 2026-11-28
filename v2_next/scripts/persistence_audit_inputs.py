"""Independent wire-format and input checks shared by the offline fact audits."""

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import Any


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
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_dev


def reject_links(path: Path) -> None:
    for component in (path, *path.parents):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("symlink_or_reparse_point")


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


def read_trace_segment(path: Path) -> tuple[tuple[str, str, int], list[dict[str, Any]], dict[str, Any]]:
    reject_links(path)
    if not path.is_file():
        raise ValueError("invalid_trace_file")
    before = file_identity(path)
    with path.open("rb") as handle:
        payload = handle.read(TRACE_BYTE_LIMIT + 1)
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
    if before != file_identity(path):
        raise ValueError("trace_changed_during_read")
    snapshot = {"path": str(path), "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                "identity": list(before)}
    return (producer, writer, segment), records, snapshot


def fact_row_digest(contract: str, header: list[str], row: list[str]) -> str:
    payload = json.dumps({"contract_version": contract, "columns": header, "values": row},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
