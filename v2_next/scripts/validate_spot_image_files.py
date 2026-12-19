"""Read-only checks of copied SPOT image bytes; separate from CSV schema validation."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import ntpath
import os
import re
import sqlite3
import stat
import sys
import tempfile
import warnings
from collections import Counter
from collections.abc import Sequence
from contextlib import ExitStack, closing, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any

from PIL import Image, ImageFile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.FacilityData.persistence_identity import IMAGE_PERSISTENCE_IDENTITY_VERSION, image_persistence_identity_digest
from backend.FacilityData.spot_image_fact import (
    SPOT_IMAGE_FACT_COLUMNS, SPOT_IMAGE_FACT_FILENAME, _bounded_fact_rows, _is_managed_capture_stem,
)
from backend.FacilityData.spot_image_history import ClosedImageHistory, closed_history
from backend.FacilityData.spot_image_retention import (
    RETENTION_FILENAME, Availability, CaptureRecord, RetentionReader, retention_scope,
)
from scripts.persistence_audit_inputs import (
    fact_row_digest,
    parse_json_object,
    read_trace_segments,
    records_admission_rejection,
    reject_links as _reject_links,
    sha256_file,
    snapshot_file,
    trace_digest as _trace_digest,
    trace_integer as _trace_integer,
    trace_text as _trace_text,
)

_IMAGE_SINKS = {"image_fact", "image_jpeg"}
_DATA_STATES = {"DATA_WRITTEN_EVIDENCE_PENDING", "COMMITTED"}
_OTHER_STATES = {"PENDING", "RECOVERY_PENDING", "UNCERTAIN", "FAILED"}
_IMAGE_MANIFEST_NAME = "spot_image_fact_manifest.final.json"
_IMAGE_MANIFEST_BYTE_LIMIT = 64 * 1024
_IMAGE_SETTINGS_CONFLICTS = {"invalid_image_settings_identity", "image_settings_identity_output_mismatch",
                             "image_settings_manifest_mismatch", "image_settings_manifest_changed"}


@dataclass(frozen=True)
class ImageOutputLocation:
    original_fact: str
    fact_path: Path
    original_capture_root: str
    capture_root: Path


def _source_path(path: str) -> PurePath:
    windows = PureWindowsPath(path)
    result = windows if windows.drive else PurePosixPath(path)
    if not result.is_absolute() or ".." in result.parts or "\x00" in path:
        raise ValueError("invalid_original_image_destination")
    return result


def _destination_key(path: PurePath) -> str:
    """Recalculate the producer's absolute-path key using the source path's OS syntax."""
    if isinstance(path, PureWindowsPath):
        payload = ntpath.normcase(ntpath.normpath(str(path))).encode("utf-8", "surrogatepass")
    else:
        payload = os.fsencode(path)
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class _CaptureRoot:
    path: Path
    original: PurePath | None = None
    prefix: PurePath | None = None


@dataclass
class _FactInput:
    path: Path
    original: PurePath | None
    roots: list[_CaptureRoot]


def _file_identity(path: Path) -> tuple[int, int, int, int]:
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino


def inspect_image_file(path: Path, expected_sha256: str, expected_size: int) -> dict[str, Any]:
    issues: list[str] = []
    result: dict[str, Any] = {"status": "FAIL", "issues": issues}
    try:
        before = _file_identity(path)
        result["bytes"] = before[0]
        result["sha256"] = sha256_file(path)
        if result["sha256"] != expected_sha256:
            issues.append("sha256_mismatch")
        if result["bytes"] != expected_size:
            issues.append("size_mismatch")
        if ImageFile.LOAD_TRUNCATED_IMAGES:
            issues.append("decoder_allows_truncation")
        else:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(path) as image:
                        result.update(width=image.width, height=image.height, mime=Image.MIME.get(image.format))
                        frame_count = 0
                        while True:
                            image.load()
                            frame_count += 1
                            try:
                                image.seek(frame_count)
                            except EOFError:
                                break
                        result["decoded_frames"] = frame_count
                    with Image.open(path) as image:
                        image.verify()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
                issues.append("decode_failed")
        if _file_identity(path) != before:
            issues.append("changed_during_read")
    except OSError as error:
        issues.append("missing_file" if isinstance(error, FileNotFoundError) else "file_read_failed")
    result["status"] = "FAIL" if issues else "PASS"
    return result


def _relative_image_path(text: str) -> PurePosixPath:
    portable = text.replace("\\", "/")
    parts = PurePosixPath(portable)
    if not portable or parts.is_absolute() or ".." in parts.parts or ":" in portable or "\x00" in portable:
        raise ValueError("unsafe_image_path")
    return parts


def _image_path(text: str, log_root: Path, capture_root: Path) -> Path:
    candidate = log_root.joinpath(*_relative_image_path(text).parts)
    if not candidate.is_relative_to(capture_root):
        raise ValueError("image_outside_capture_root")
    return candidate


def _path_key(relative: str) -> str:
    return os.path.normcase(relative).replace("\\", "/")


def _inventory(root: Path, log_root: Path | None):
    """Yield every entry that cannot be traversed and every regular file; never follow links."""
    for path in sorted(root.iterdir()):
        relative = (path if log_root is None else path.relative_to(log_root)).as_posix()
        try:
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                yield {"path": relative, "issues": ["symlink_or_reparse_point"]}
            elif path.is_dir():
                yield from _inventory(path, log_root)
            elif path.is_file():
                before = _file_identity(path)
                digest = sha256_file(path)
                issues = [] if before == _file_identity(path) else ["changed_during_read"]
                yield {"path": relative, "identity": before, "sha256": digest, "issues": issues}
            else:
                yield {"path": relative, "issues": ["unsupported_file_type"]}
        except OSError:
            yield {"path": relative, "issues": ["inventory_read_failed"]}


def _image_trace_binding(record: dict[str, Any]) -> tuple[int, str, str]:
    generation = record.get("config_generation")
    destinations = record.get("destinations")
    if (not _trace_integer(generation) or not isinstance(destinations, list) or len(destinations) != 2
            or any(not isinstance(pair, list) or len(pair) != 2 or not _trace_text(pair[0])
                   or not _trace_digest(pair[1]) for pair in destinations)):
        raise ValueError("invalid_image_binding")
    keys = dict(destinations)
    if keys.keys() != _IMAGE_SINKS:
        raise ValueError("invalid_image_binding")
    return generation, keys["image_fact"], keys["image_jpeg"]


def _index_image_output(db: sqlite3.Connection, record: dict[str, Any], owner: tuple[str, str, str]) -> None:
    capture, _, _ = owner
    binding = (*owner, *_image_trace_binding(record), record.get("source_payload_hash"))
    outputs = record.get("outputs")
    if not _trace_digest(binding[-1]) or not isinstance(outputs, dict) or outputs.keys() != _IMAGE_SINKS:
        raise ValueError("invalid_image_output_result")
    settings_digest = record.get("image_settings_identity_sha256")
    if settings_digest is not None and not _trace_digest(settings_digest):
        raise ValueError("invalid_image_settings_identity")
    revisions = []
    for sink, detail in outputs.items():
        if not isinstance(detail, dict):
            raise ValueError("invalid_image_output_revision")
        revision, state = detail.get("revision"), detail.get("state")
        digest, identity = detail.get("output_payload_hash"), detail.get("file_identity")
        if (not _trace_integer(revision, 0) or not isinstance(state, str)
                or state not in _DATA_STATES | _OTHER_STATES):
            raise ValueError("invalid_image_output_revision")
        has_data = state in _DATA_STATES
        if ((revision == 0) != (state == "PENDING")
                or (has_data and (digest is None or identity is None))
                or (digest is not None and not _trace_digest(digest))
                or (identity is not None and (not isinstance(identity, list) or len(identity) != 4
                                              or any(type(value) is not int for value in identity)))):
            raise ValueError("invalid_image_output_content")
        fingerprint = json.dumps(["data" if has_data else state, digest, identity], separators=(",", ":"))
        revisions.append((capture, sink, revision, state, digest, fingerprint))
    previous = db.execute("SELECT * FROM image_results WHERE capture_id=?", (capture,)).fetchone()
    if previous is None:
        db.execute("INSERT INTO image_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*binding, settings_digest))
    elif previous[:-1] != binding:
        if previous[:-2] != binding[:-1]:
            raise ValueError("image_output_binding_mismatch")
        raise ValueError("conflicting_image_output_source")
    elif previous[-1] != settings_digest:
        raise ValueError("image_settings_identity_output_mismatch")
    for entry in revisions:
        previous = db.execute("SELECT fingerprint FROM image_revisions WHERE capture_id=? AND sink=? AND revision=?",
                              entry[:3]).fetchone()
        if previous is None:
            db.execute("INSERT INTO image_revisions VALUES (?, ?, ?, ?, ?, ?)", entry)
        elif previous != (entry[-1],):
            raise ValueError("conflicting_image_output_revision")


def _index_image_record(db: sqlite3.Connection, identity: tuple[str, str, int], position: int,
                        record: dict[str, Any]) -> None:
    producer, writer, segment = identity
    kind = record.get("kind")
    if not _trace_text(kind):
        raise ValueError("invalid_image_trace_record")
    if kind == "image_producer_summary":
        scope, accepted = record.get("scope_id"), record.get("accepted_count")
        if (not _trace_text(scope) or record.get("producer_instance_id") != producer
                or not _trace_integer(accepted, 0) or type(record.get("details_incomplete")) is not bool):
            raise ValueError("invalid_image_trace_summary")
        try:
            db.execute("INSERT INTO image_summaries VALUES (?, ?, ?, ?)",
                       (producer, scope, accepted, record["details_incomplete"]))
        except sqlite3.IntegrityError as error:
            raise ValueError("duplicate_image_trace_summary") from error
        return
    if kind not in ("image_acquisition", "image_admission_binding", "image_output_result"):
        return
    capture, scope = record.get("capture_id"), record.get("scope_id")
    if not _trace_text(capture) or not _trace_text(scope):
        raise ValueError("invalid_image_trace_identity")
    owner = capture, producer, scope
    if kind == "image_output_result":
        _index_image_output(db, record, owner)
        prior = db.execute("SELECT writer, segment, position FROM image_result_order WHERE capture_id=?",
                           (capture,)).fetchone()
        if prior is not None and prior[0] != writer:
            raise ValueError("conflicting_image_result_writer")
        if prior is None or (segment, position) > (prior[1], prior[2]):
            reused = record["outputs"]["image_fact"].get("data_result") == "ALREADY_COMMITTED"
            db.execute("INSERT OR REPLACE INTO image_result_order VALUES (?, ?, ?, ?, ?)",
                       (capture, writer, segment, position, int(reused)))
        return
    sequence = record.get("producer_seq")
    if not _trace_integer(sequence):
        raise ValueError("invalid_image_producer_sequence")
    try:
        if kind == "image_acquisition":
            db.execute("INSERT INTO image_acquisitions VALUES (?, ?, ?, ?)", (*owner, sequence))
        else:
            required = record.get("required_sinks")
            if required not in (["image_fact", "image_jpeg"], ["image_jpeg", "image_fact"]):
                raise ValueError("invalid_required_image_sinks")
            binding = _image_trace_binding(record)
            settings = record.get("image_settings_identity")
            supported = settings is not None and not (isinstance(settings, dict) and settings.get("contract_version")
                                                       not in (None, IMAGE_PERSISTENCE_IDENTITY_VERSION))
            digest = image_persistence_identity_digest(settings) if supported else None
            if supported and (digest is None or settings["capture_id"] != capture
                              or settings["config_generation"] != binding[0]):
                raise ValueError("invalid_image_settings_identity")
            db.execute("INSERT INTO image_bindings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (*owner, sequence, *binding, digest,
                        int(settings["build_git_commit"] is not None) if digest is not None else None))
    except sqlite3.IntegrityError as error:
        raise ValueError("duplicate_image_production_or_binding") from error


def _index_image_trace(db: sqlite3.Connection, path: Path) -> tuple[dict[str, Any], int]:
    rejected_segments = 0
    for identity, records, snapshot in read_trace_segments(path):
        try:
            db.execute("INSERT INTO image_segments VALUES (?, ?, ?)", identity)
        except sqlite3.IntegrityError as error:
            raise ValueError("duplicate_image_trace_segment") from error
        for position, record in enumerate(records):
            _index_image_record(db, identity, position, record)
        rejected_segments += int(any(records_admission_rejection(record, "image") for record in records))
    return snapshot, rejected_segments


def audit_image_trace(trace_paths: Sequence[Path]) -> dict[str, Any]:
    """Preserve confirmed trace failures even when no image files were supplied."""
    issues: Counter[str] = Counter({"missing_image_input": 1})
    inputs = []
    for path in trace_paths:
        file_issues: Counter[str] = Counter()
        try:
            for _, records, snapshot in read_trace_segments(path.absolute()):
                if any(records_admission_rejection(record, "image") for record in records):
                    file_issues["recorded_image_admission_rejection"] += 1
                if any(record.get("kind") == "image_output_result" and any(
                    isinstance(output, dict) and output.get("state") == "FAILED"
                    for output in (record.get("outputs") or {}).values()
                ) for record in records if isinstance(record.get("outputs"), dict)):
                    file_issues["recorded_image_write_failure"] += 1
        except FileNotFoundError:
            issues["missing_image_trace_segment"] += 1
        except (OSError, ValueError, RecursionError) as error:
            issues[str(error) if type(error) is ValueError else "image_trace_parse_or_read_failed"] += 1
        else:
            inputs.append(snapshot)
            issues.update(file_issues)
    failed = issues["recorded_image_admission_rejection"] or issues["recorded_image_write_failure"]
    return {"image_trace_gate": "FAIL" if failed else "INCOMPLETE", "issue_counts": dict(issues),
            "image_trace_inputs": inputs}


def _match_image_trace(db: sqlite3.Connection, capture: str, header: list[str], row: dict[str, str],
                       jpeg_digest: str | None, settings_counts: Counter[str]) -> list[str]:
    recorded = db.execute("SELECT * FROM image_results WHERE capture_id=?", (capture,)).fetchone()
    if recorded is None:
        return ["missing_image_output_result"]
    binding = db.execute("SELECT * FROM image_bindings WHERE capture_id=?", (capture,)).fetchone()
    acquisition = db.execute("SELECT * FROM image_acquisitions WHERE capture_id=?", (capture,)).fetchone()
    if binding is None or acquisition is None:
        return ["missing_image_acquisition_or_binding"]
    if acquisition != binding[:4] or (*binding[:3], *binding[4:7]) != recorded[:-2]:
        return ["image_output_binding_mismatch"]
    fact_hash = fact_row_digest("SPOT_IMAGE_FACT_ROW_CONTENT_V1", header, [row[column] for column in header])
    issues = []
    for sink, expected in (("image_fact", fact_hash), ("image_jpeg", jpeg_digest)):
        result = db.execute("SELECT state, digest FROM image_revisions WHERE capture_id=? AND sink=? "
                            "ORDER BY revision DESC LIMIT 1", (capture, sink)).fetchone()
        if result is not None and result[0] == "FAILED":
            issues.append(sink + "_write_failed")
        elif result is None or result[0] not in _DATA_STATES:
            issues.append(sink + "_output_unconfirmed")
        elif result[1] != expected:
            issues.append(sink + "_output_hash_mismatch")
    if not issues:
        expected_settings, known_build = binding[-2:]
        saved_settings = recorded[-1]
        if expected_settings is None and saved_settings is None:
            settings_counts["legacy"] += 1
        elif expected_settings is None or saved_settings is None:
            settings_counts["missing"] += 1
        elif expected_settings != saved_settings:
            issues.append("image_settings_identity_output_mismatch")
        else:
            settings_counts["verified" if known_build else "unknown_build"] += 1
    return issues


def _retention_availability(reader: RetentionReader | None, fact: _FactInput, row: dict[str, str],
                            path: Path, *, present: bool, verified_bytes: bool,
                            history: ClosedImageHistory | None, legacy_origin: dict | None) -> Availability:
    if reader is None:
        return Availability("AVAILABLE" if verified_bytes else "UNCERTAIN" if present else "MISSING")
    root = next((root for root in fact.roots if path.is_relative_to(root.path)), None)
    if root is None:
        raise ValueError("retention_capture_root_mismatch")
    if fact.original is not None and root.original is not None:
        original_log, original_capture = fact.original.parent, root.original
    elif history is not None or legacy_origin is not None:
        manifest = history.manifest if history is not None else legacy_origin
        original_log = _source_path(manifest["fact_path"]).parent
        original_capture = _source_path(manifest["capture_root"])
    else:
        original_log, original_capture = fact.path.parent, root.path
    try:
        record = CaptureRecord.from_fact(row, original_log, original_capture)
        return reader.assess(retention_scope(original_log, original_capture), record,
                             present=present, verified_bytes=verified_bytes)
    except (KeyError, TypeError, ValueError, sqlite3.Error):
        return Availability("UNCERTAIN")


def audit_image_files(fact_path: Path, capture_root: Path, output_dir: Path, *,
                      trace_paths: Sequence[Path] = ()) -> dict[str, Any]:
    """Audit the existing single copied subtree and optional producer output records."""
    fact_path, capture_root = (Path(os.path.abspath(path)) for path in (fact_path, capture_root))
    if not capture_root.is_relative_to(fact_path.parent) or capture_root == fact_path.parent:
        raise ValueError("capture_root_must_be_a_log_subdirectory")
    return _audit_images([_FactInput(fact_path, None, [_CaptureRoot(capture_root)])], output_dir, trace_paths)


def audit_image_outputs(locations: Sequence[ImageOutputLocation], output_dir: Path, *,
                        trace_paths: Sequence[Path]) -> dict[str, Any]:
    """Match every supplied fact file and capture folder to the original path keys."""
    if not locations:
        raise ValueError("image_locations_required")
    facts: dict[PurePath, _FactInput] = {}
    for location in locations:
        original_fact = _source_path(location.original_fact)
        original_root = _source_path(location.original_capture_root)
        if type(original_fact) is not type(original_root) or original_fact == original_root:
            raise ValueError("incompatible_original_image_paths")
        path = Path(os.path.abspath(location.fact_path))
        fact = facts.setdefault(original_fact, _FactInput(path, original_fact, []))
        if path != fact.path or any(root.original == original_root for root in fact.roots):
            raise ValueError("duplicate_or_conflicting_image_location")
        base = original_fact.parent
        prefix = original_root.relative_to(base) if original_root.is_relative_to(base) else type(base)(original_root.name or "spot_images")
        fact.roots.append(_CaptureRoot(Path(os.path.abspath(location.capture_root)), original_root, prefix))
    if len({fact.path for fact in facts.values()}) != len(facts):
        raise ValueError("one_copied_image_fact_has_multiple_origins")
    return _audit_images(list(facts.values()), output_dir, trace_paths)


def _locate_image(db: sqlite3.Connection, fact: _FactInput, capture: str, relative: str) -> Path:
    if fact.original is None:
        return _image_path(relative, fact.path.parent, fact.roots[0].path)
    keys = db.execute("SELECT fact_key, jpeg_key FROM image_results WHERE capture_id=?", (capture,)).fetchone()
    if keys is None:
        raise ValueError("missing_image_output_result")
    if _destination_key(fact.original) != keys[0]:
        raise ValueError("image_fact_destination_mismatch")
    path = type(fact.original)(_relative_image_path(relative))
    for root in fact.roots:
        if path.is_relative_to(root.prefix):
            suffix = path.relative_to(root.prefix)
            if (len(suffix.parts) == 4 and re.fullmatch(r"\d{4}/\d{2}/\d{2}", suffix.parent.as_posix())
                    and _destination_key(root.original / suffix.parent) == keys[1]):
                return root.path.joinpath(*suffix.parts)
    raise ValueError("image_jpeg_destination_mismatch")


def _image_settings_manifest(db: sqlite3.Connection, fact: _FactInput, capture: str | None,
                             row_count: int, fact_digest: str,
                             history: ClosedImageHistory | None) -> tuple[str, dict[str, Any] | None]:
    path = fact.path.with_name(_IMAGE_MANIFEST_NAME)
    try:
        _reject_links(path)
        if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size > _IMAGE_MANIFEST_BYTE_LIMIT:
            return "mismatch", None
        with path.open("rb") as stream:
            raw = stream.read(_IMAGE_MANIFEST_BYTE_LIMIT + 1)
        if len(raw) > _IMAGE_MANIFEST_BYTE_LIMIT:
            return "mismatch", None
        pinned = snapshot_file(path)
        if pinned["sha256"] != hashlib.sha256(raw).hexdigest():
            return "changed", None
        manifest = parse_json_object(raw.decode("utf-8-sig"))
        settings = manifest.get("image_settings_identity")
        if settings is None or (isinstance(settings, dict) and settings.get("contract_version")
                                not in (None, IMAGE_PERSISTENCE_IDENTITY_VERSION)):
            return "missing", pinned
        digest = image_persistence_identity_digest(settings)
        origin = manifest.get("fact_path")
        if (digest is None or not isinstance(origin, str) or manifest.get("enabled") is not True
                or manifest.get("mode") != settings["settings"]["mode"]
                or type(manifest.get("row_count")) is not int
                or manifest["row_count"] != row_count or manifest.get("sha256") != fact_digest
                or not _trace_text(manifest.get("image_shutdown_id"))):
            return "mismatch", pinned
        manifest_origin = _source_path(origin)
        if history:
            if pinned["sha256"] != history.final_digest:
                return "changed", pinned
            # Trace bindings identify the logical destination even after rollover.
            manifest_origin = manifest_origin.with_name(SPOT_IMAGE_FACT_FILENAME)
        if settings["capture_id"] != capture:
            # A successful exact replay can be the final processed event even
            # though it adds no CSV row. Accept only a later, proven reuse in
            # the same trace scope and destination as the final physical row.
            if not history or capture is None:
                return "mismatch", pinned
            order = db.execute("SELECT r.producer, r.scope, r.fact_key, o.writer, o.segment, o.position, o.reused "
                               "FROM image_results r JOIN image_result_order o USING(capture_id) "
                               "WHERE r.capture_id=?", (settings["capture_id"],)).fetchone()
            physical = db.execute("SELECT r.producer, r.scope, r.fact_key, o.writer, o.segment, o.position "
                                  "FROM image_results r JOIN image_result_order o USING(capture_id) "
                                  "WHERE r.capture_id=?", (capture,)).fetchone()
            if (order is None or physical is None or not order[6] or order[:4] != physical[:4]
                    or order[4:6] <= physical[4:6]
                    or not db.execute("SELECT 1 FROM refs WHERE capture_id=?", (settings["capture_id"],)).fetchone()
                    or db.execute("SELECT 1 FROM image_result_order o JOIN image_results r USING(capture_id) "
                                  "WHERE r.producer=? AND r.scope=? AND r.fact_key=? AND o.writer=? "
                                  "AND (o.segment>? OR (o.segment=? AND o.position>?)) LIMIT 1",
                                  (*order[:5], order[4], order[5])).fetchone()):
                return "mismatch", pinned
            capture = settings["capture_id"]
        binding = db.execute("SELECT fact_key, settings_digest FROM image_bindings WHERE capture_id=?",
                             (capture,)).fetchone()
        if (binding is None or binding[1] is None):
            return "missing", pinned
        if ((fact.original is not None and fact.original != manifest_origin)
                or binding != (_destination_key(manifest_origin), digest)):
            return "mismatch", pinned
        return "verified", pinned
    except FileNotFoundError:
        return "missing", None
    except (OSError, ValueError, RecursionError):
        return "mismatch", None


def _audit_images(facts: list[_FactInput], output_dir: Path,
                  trace_paths: Sequence[Path]) -> dict[str, Any]:
    output_dir = Path(os.path.abspath(output_dir))
    _reject_links(output_dir.parent)
    legacy = facts[0].original is None
    log_root = facts[0].path.parent if legacy else None
    capture_roots = list(dict.fromkeys(root.path for fact in facts for root in fact.roots))
    for path in [*(fact.path.parent for fact in facts), *capture_roots]:
        if output_dir.is_relative_to(path):
            raise ValueError("output_must_be_outside_input_copy")
    for root in capture_roots:
        _reject_links(root)
        if not root.is_dir():
            raise ValueError("capture_directory_required")
    histories = [closed_history(fact.path) for fact in facts]
    fact_inputs = []
    for fact, history in zip(facts, histories, strict=True):
        if not history:
            fact_inputs.append(snapshot_file(fact.path))
            continue
        if fact.original is not None:
            origin = _source_path(history.manifest["fact_path"]).with_name(SPOT_IMAGE_FACT_FILENAME)
            if (fact.original != origin or _source_path(history.manifest["capture_root"])
                    not in {root.original for root in fact.roots}):
                raise ValueError("image_history_destination_mismatch")
        elif trace_paths:
            # A copied segmented ledger carries its original logical location
            # in the verified final receipt. Check each row's destination key
            # even when the caller uses the single-copy entry point.
            origin = _source_path(history.manifest["fact_path"]).with_name(SPOT_IMAGE_FACT_FILENAME)
            original_root = _source_path(history.manifest["capture_root"])
            base = origin.parent
            prefix = original_root.relative_to(base) if original_root.is_relative_to(base) else type(base)(original_root.name or "spot_images")
            fact.original = origin
            fact.roots = [replace(fact.roots[0], original=original_root, prefix=prefix)]
        snapshot = snapshot_file(history.catalog)
        snapshot["parts"] = history.part_pins()
        if history.archive_view:
            snapshot['archive_view'] = snapshot_file(history.archive_view[0])
        if (snapshot["sha256"] != history.digest or any(
                part["sha256"] != pin["sha256"]
                for part, pin in zip(history.parts, snapshot["parts"], strict=True))):
            raise ValueError("image_history_digest_mismatch")
        fact_inputs.append(snapshot)
    output_dir.mkdir()  # Exclusive creation: earlier evidence is never overwritten.
    issue_counts: Counter[str] = Counter()
    settings_rows: Counter[str] = Counter()
    settings_manifests: Counter[str] = Counter()
    manifest_inputs: list[dict[str, Any]] = []
    retention_absent: list[Path] = []
    summary: dict[str, Any] = {
        "scope": "copied_image_subtree_and_selected_fact" if legacy else "original_image_destinations_and_supplied_copies",
        "full_data_gate": "NOT_EVALUATED",
        "status": "FAIL",
        "fact_row_count": 0,
        "checked_file_count": 0,
        "orphan_file_count": 0,
        "inventory_file_count": 0,
        "tool_sha256": sha256_file(Path(__file__)),
        "availability_counts": {status: 0 for status in ("AVAILABLE", "EXPIRED", "MISSING", "UNCERTAIN")},
        "recreated_count": 0,
        "retention_inputs": [],
    }
    if legacy:
        summary["fact_sha256_before"] = fact_inputs[0]["sha256"]
        if histories[0]:
            summary["fact_inputs"] = fact_inputs
    else:
        summary["fact_inputs"] = [dict(snapshot, original_fact=str(fact.original), original_key=_destination_key(fact.original),
                                       image_roots=[{"original": str(root.original), "path": str(root.path)} for root in fact.roots])
                                  for fact, snapshot in zip(facts, fact_inputs, strict=True)]
    with tempfile.TemporaryDirectory(dir=output_dir) as index_dir, closing(sqlite3.connect(Path(index_dir) / "index.sqlite")) as db, ExitStack() as resources:
        db.execute("CREATE TABLE inventory (path TEXT PRIMARY KEY, record TEXT, seen_after INTEGER DEFAULT 0)")
        db.execute("CREATE TABLE refs (capture_id TEXT PRIMARY KEY, path TEXT UNIQUE)")
        db.execute("CREATE TABLE checked (path TEXT PRIMARY KEY)")
        trace_inputs = []
        if trace_paths:
            summary.update(trace_matched_fact_rows=0, image_trace_inputs=trace_inputs,
                           image_output_coverage_status="NOT_EVALUATED")
            db.executescript("""
                CREATE TABLE image_segments (producer TEXT, writer TEXT, segment INTEGER,
                                             PRIMARY KEY (producer, writer, segment));
                CREATE TABLE image_acquisitions (capture_id TEXT PRIMARY KEY, producer TEXT, scope TEXT,
                                                sequence INTEGER, UNIQUE (producer, scope, sequence));
                CREATE TABLE image_bindings (capture_id TEXT PRIMARY KEY, producer TEXT, scope TEXT,
                                            sequence INTEGER, generation INTEGER, fact_key TEXT, jpeg_key TEXT,
                                            settings_digest TEXT, build_known INTEGER);
                CREATE TABLE image_results (capture_id TEXT PRIMARY KEY, producer TEXT, scope TEXT,
                                           generation INTEGER, fact_key TEXT, jpeg_key TEXT, source TEXT, settings_digest TEXT);
                CREATE TABLE image_revisions (capture_id TEXT, sink TEXT, revision INTEGER, state TEXT,
                                             digest TEXT, fingerprint TEXT, PRIMARY KEY (capture_id, sink, revision));
                CREATE TABLE image_result_order (capture_id TEXT PRIMARY KEY, writer TEXT, segment INTEGER,
                                                 position INTEGER, reused INTEGER);
                CREATE TABLE image_summaries (producer TEXT, scope TEXT, accepted INTEGER, incomplete INTEGER,
                                             PRIMARY KEY (producer, scope));
                CREATE INDEX image_results_scope ON image_results (producer, scope);
            """)
        with (output_dir / "inventory-before.jsonl").open("x", encoding="utf-8") as inventory_file:
            for item in (entry for root in capture_roots for entry in _inventory(root, log_root)):
                encoded = json.dumps(item, ensure_ascii=False)
                inserted = db.execute("INSERT OR IGNORE INTO inventory (path, record) VALUES (?, ?)",
                                      (_path_key(item["path"]), encoded))
                if not inserted.rowcount:
                    continue
                inventory_file.write(encoded + "\n")
                issue_counts.update(item["issues"])
                if "sha256" in item:
                    summary["inventory_file_count"] += 1
        with (output_dir / "image-checks.jsonl").open("x", encoding="utf-8") as checks:
            def record(result: dict[str, Any]) -> None:
                issue_counts.update(result["issues"])
                checks.write(json.dumps(result, ensure_ascii=False) + "\n")

            if trace_paths:
                for path in trace_paths:
                    db.execute("SAVEPOINT trace_segment")
                    try:
                        snapshot, rejected = _index_image_trace(db, path.absolute())
                        trace_inputs.append(snapshot)
                        for _ in range(rejected):
                            record({"trace": str(path), "issues": ["recorded_image_admission_rejection"]})
                    except (OSError, ValueError, RecursionError) as error:
                        db.execute("ROLLBACK TO trace_segment")
                        if isinstance(error, FileNotFoundError):
                            code = "missing_image_trace_segment"
                        else:
                            code = str(error) if type(error) is ValueError else "image_trace_parse_or_read_failed"
                        record({"trace": str(path), "issues": [code]})
                    finally:
                        db.execute("RELEASE trace_segment")
                if db.execute("SELECT 1 FROM image_segments GROUP BY producer, writer "
                              "HAVING MIN(segment) != 1 OR MAX(segment) != COUNT(*)").fetchone():
                    record({"issues": ["missing_image_trace_segment"]})
                destinations = db.execute("SELECT COUNT(DISTINCT fact_key) FROM image_results").fetchone()[0]
                if not destinations:
                    record({"issues": ["missing_image_output_evidence"]})
                elif legacy and destinations != 1:
                    record({"issues": ["multiple_image_fact_destinations"]})
                elif not legacy:
                    supplied = {_destination_key(fact.original) for fact in facts}
                    for key, in db.execute("SELECT DISTINCT fact_key FROM image_results"):
                        if key not in supplied:
                            record({"original_fact_key": key, "issues": ["missing_image_fact_destination"]})
                if db.execute("SELECT 1 FROM image_summaries LIMIT 1").fetchone():
                    if db.execute("SELECT 1 FROM image_summaries s WHERE s.incomplete OR s.accepted != "
                                  "(SELECT count(*) FROM image_results r WHERE r.producer=s.producer AND r.scope=s.scope) "
                                  "UNION ALL SELECT 1 FROM image_results r WHERE NOT EXISTS "
                                  "(SELECT 1 FROM image_summaries s WHERE r.producer=s.producer AND r.scope=s.scope) "
                                  "LIMIT 1").fetchone():
                        summary["image_output_coverage_status"] = "INCOMPLETE"
                        record({"issues": ["image_output_coverage_unconfirmed"]})
                    else:
                        summary["image_output_coverage_status"] = "VERIFIED"

            for fact, pinned, history in zip(facts, fact_inputs, histories, strict=True):
                row_settings: Counter[str] = Counter()
                last_capture = None
                global_offset = 0
                retention_path = fact.path.with_name(RETENTION_FILENAME)
                reader = None
                legacy_origin = None
                if os.path.lexists(retention_path):
                    try:
                        receipt_pin = snapshot_file(retention_path)
                        reader = resources.enter_context(closing(RetentionReader(retention_path)))
                        summary["retention_inputs"].append(receipt_pin)
                        if history is None and fact.original is None:
                            final = fact.path.with_name(_IMAGE_MANIFEST_NAME)
                            if final.is_file():
                                manifest_pin = snapshot_file(final)
                                manifest = parse_json_object(final.read_text(encoding="utf-8-sig"))
                                if (manifest.get("image_shutdown_id") and manifest.get("sha256") == pinned["sha256"]
                                        and manifest.get("enabled") is True):
                                    legacy_origin = manifest
                                    manifest_inputs.append(manifest_pin)
                    except (OSError, ValueError, sqlite3.Error):
                        record({"fact_path": str(fact.path), "issues": ["retention_database_unconfirmed"]})
                        reader = None
                else:
                    retention_absent.append(retention_path)
                for index, path in enumerate(history.paths if history else (fact.path,)):
                    before_rows = summary["fact_row_count"]
                    materialized = history.materialized_part(index) if history and not path.exists() else nullcontext(path)
                    with materialized as read_path:
                        capture = _audit_fact_rows(db, replace(fact, path=path), log_root, trace_paths,
                                                   summary, record, row_settings,
                                                   part=history.parts[index] if history else None, global_offset=global_offset,
                                                   retention=reader, history=history, legacy_origin=legacy_origin,
                                                   read_path=read_path)
                    last_capture = capture or last_capture
                    rows = summary["fact_row_count"] - before_rows
                    global_offset += rows
                settings_rows.update(row_settings)
                if row_settings["verified"] or row_settings["unknown_build"] or row_settings["missing"]:
                    manifest_status, manifest_input = _image_settings_manifest(
                        db, fact, last_capture, rows, history.parts[-1]["sha256"] if history else pinned["sha256"],
                        history)
                    settings_manifests[manifest_status] += 1
                    if manifest_input is not None:
                        manifest_inputs.append(manifest_input)
                    if manifest_status in ("mismatch", "changed"):
                        record({"fact_path": str(fact.path), "issues": ["image_settings_manifest_" + manifest_status]})
            if trace_paths:
                for capture, in db.execute("SELECT capture_id FROM image_results "
                                           "WHERE capture_id NOT IN (SELECT capture_id FROM refs)"):
                    record({"capture_id": capture, "issues": ["missing_fact_row_for_image_output"]})
            for path_key, encoded in db.execute("SELECT path, record FROM inventory WHERE path NOT IN (SELECT path FROM refs)"):
                item = json.loads(encoded)
                relative = item["path"]
                result = {"path": relative, "issues": ["orphan_file"]}
                summary["orphan_file_count"] += 1
                if "sha256" in item:
                    path = Path(relative) if log_root is None else log_root / relative
                    inspected = inspect_image_file(path, item["sha256"], item["identity"][0])
                    result["actual"] = inspected
                    result["issues"].extend(inspected["issues"])
                    db.execute("INSERT OR IGNORE INTO checked VALUES (?)", (path_key,))
                record(result)
        summary["checked_file_count"] = db.execute("SELECT count(*) FROM checked").fetchone()[0]
        with (output_dir / "inventory-after.jsonl").open("x", encoding="utf-8") as inventory_file:
            for item in (entry for root in capture_roots for entry in _inventory(root, log_root)):
                encoded = json.dumps(item, ensure_ascii=False)
                path_key = _path_key(item["path"])
                prior = db.execute("SELECT record, seen_after FROM inventory WHERE path=?", (path_key,)).fetchone()
                if prior is None or json.loads(prior[0]) != json.loads(encoded):
                    issue_counts.update(["inventory_changed"])
                if prior is None or not prior[1]:
                    inventory_file.write(encoded + "\n")
                db.execute("UPDATE inventory SET seen_after=1 WHERE path=?", (path_key,))
            missing = db.execute("SELECT count(*) FROM inventory WHERE seen_after=0").fetchone()[0]
            issue_counts.update({"inventory_removed": missing})
    for fact, snapshot, history in zip(facts, fact_inputs, histories, strict=True):
        try:
            after = snapshot_file(history.catalog if history else fact.path)
            if history:
                after["parts"] = history.part_pins()
                if history.archive_view:
                    after['archive_view'] = snapshot_file(history.archive_view[0])
                history.confirm()
            elif closed_history(fact.path):
                raise ValueError("image_history_appeared")
            if legacy:
                summary["fact_sha256_after"] = after["sha256"]
            if after != snapshot:
                issue_counts.update(["fact_changed"])
        except (OSError, ValueError):
            issue_counts.update(["fact_changed"])
    for entry in trace_inputs:
        try:
            if snapshot_file(Path(entry["path"])) != entry:
                issue_counts.update(["image_trace_changed"])
        except (OSError, ValueError):
            issue_counts.update(["image_trace_changed"])
    for entry in manifest_inputs:
        try:
            if snapshot_file(Path(entry["path"])) != entry:
                issue_counts.update(["image_settings_manifest_changed"])
        except (OSError, ValueError):
            issue_counts.update(["image_settings_manifest_changed"])
    for entry in summary["retention_inputs"]:
        try:
            receipt_path = Path(entry["path"])
            if snapshot_file(receipt_path) != entry or any(os.path.lexists(str(receipt_path) + suffix)
                                                           for suffix in ("-journal", "-wal", "-shm")):
                issue_counts.update(["retention_database_changed"])
        except (OSError, ValueError):
            issue_counts.update(["retention_database_changed"])
    if any(os.path.lexists(path) for path in retention_absent):
        issue_counts.update(["retention_database_changed"])
    summary["issue_counts"] = {name: count for name, count in sorted(issue_counts.items()) if count}
    summary["status"] = "FAIL" if summary["issue_counts"] else "PASS"
    summary["image_trace_gate"] = ("VERIFIED" if summary["status"] == "PASS" else "FAIL") if trace_paths else "NOT_EVALUATED"
    if _IMAGE_SETTINGS_CONFLICTS.intersection(summary["issue_counts"]):
        settings_status = "FAIL"
    elif (trace_paths and summary["status"] == "PASS" and summary["image_output_coverage_status"] == "VERIFIED"
          and settings_rows["verified"] == summary["fact_row_count"] and settings_rows["verified"] > 0
          and settings_manifests["verified"] == len(facts)):
        settings_status = "VERIFIED"
    elif settings_rows["verified"] or settings_rows["missing"]:
        settings_status = "INCOMPLETE"
    else:
        settings_status = "NOT_EVALUATED"
    summary["settings_identity"] = {"status": settings_status, "row_counts": dict(settings_rows),
                                    "manifest_counts": dict(settings_manifests), "manifest_inputs": manifest_inputs}
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def _audit_fact_rows(db: sqlite3.Connection, fact: _FactInput, log_root: Path | None,
                     trace_paths: Sequence[Path], summary: dict[str, Any], record,
                     settings_counts: Counter[str], *, part: dict[str, Any] | None, global_offset: int,
                     retention: RetentionReader | None, history: ClosedImageHistory | None,
                     legacy_origin: dict | None, read_path: Path | None = None) -> str | None:
    last_capture = None
    low = high = ""
    row_count = 0
    with (read_path or fact.path).open(encoding="utf-8-sig", newline="") as handle, closing(_bounded_fact_rows(handle)) as reader:
        try:
            header = next(reader, [])
            required = {"spot_image_capture_id", "spot_image_path", "spot_image_sha256", "spot_image_size_bytes"}
            if (not required.issubset(header) or len(set(header)) != len(header)
                    or part is not None and header != SPOT_IMAGE_FACT_COLUMNS):
                record({"fact_path": str(fact.path), "issues": ["invalid_fact_header"]})
                return None
            for row_number, values in enumerate((row for row in reader if row or part is not None), start=2):
                summary["fact_row_count"] += 1
                row_count += 1
                result: dict[str, Any] = {"fact_path": str(fact.path), "row": row_number, "issues": []}
                if part is not None:
                    result["logical_row"] = global_offset + row_number
                try:
                    if len(values) != len(header):
                        raise ValueError("invalid_fact_row_width")
                    row = dict(zip(header, values, strict=True))
                    capture_id = row["spot_image_capture_id"].strip()
                    if part is not None:
                        if not _is_managed_capture_stem(row["spot_image_capture_id"]):
                            raise ValueError("invalid_segment_capture_id")
                        low = min(low, capture_id) if low else capture_id
                        high = max(high, capture_id)
                    last_capture = capture_id
                    result["capture_id"] = capture_id
                    expected_sha = row["spot_image_sha256"].strip()
                    size_text = row["spot_image_size_bytes"].strip()
                    if not capture_id or not _trace_digest(expected_sha) or not re.fullmatch("0|[1-9][0-9]*", size_text):
                        raise ValueError("invalid_fact_identity_hash_or_size")
                    path = _locate_image(db, fact, capture_id, row["spot_image_path"].strip())
                    relative = (path if log_root is None else path.relative_to(log_root)).as_posix()
                    path_key = _path_key(relative)
                    result["path"] = relative
                    try:
                        db.execute("INSERT INTO refs VALUES (?, ?)", (capture_id, path_key))
                    except sqlite3.IntegrityError:
                        result["issues"].append("duplicate_capture_id_or_path")
                    try:
                        path.lstat()
                        present = True
                    except FileNotFoundError:
                        present = False
                    # An expired date folder can itself be gone. Check the
                    # closest existing ancestor for a reparse point before
                    # consulting receipts about an absent file.
                    existing = path
                    while existing != existing.parent:
                        try:
                            existing.lstat()
                            break
                        except FileNotFoundError:
                            existing = existing.parent
                    _reject_links(existing)
                    if not present:
                        availability = _retention_availability(retention, fact, row, path, present=False,
                                                              verified_bytes=False, history=history, legacy_origin=legacy_origin)
                        if availability.status == "EXPIRED":
                            result["availability"] = "EXPIRED"
                            result["retention_receipt"] = availability.receipt
                            result["actual"] = {"status": "EXPIRED", "issues": []}
                            summary["availability_counts"]["EXPIRED"] += 1
                            if trace_paths:
                                result["issues"].extend(_match_image_trace(db, capture_id, header, row,
                                                                           expected_sha, settings_counts))
                                summary["trace_matched_fact_rows"] += not result["issues"]
                            result["status"] = "FAIL" if result["issues"] else "PASS"
                            record(result)
                            continue
                    inspected = inspect_image_file(path, expected_sha, int(size_text))
                    availability = _retention_availability(retention, fact, row, path, present=present,
                                                          verified_bytes=not inspected["issues"], history=history,
                                                          legacy_origin=legacy_origin)
                    result["availability"] = availability.status
                    summary["availability_counts"][availability.status] += 1
                    if availability.restoration:
                        result["restoration"] = availability.restoration
                        if availability.restoration == "RECREATED":
                            summary["recreated_count"] += 1
                        else:
                            result["issues"].append("retention_restoration_unconfirmed")
                    if availability.transition:
                        result["retention_transition"] = availability.transition
                        result["issues"].append("retention_transition_unconfirmed")
                    if availability.status == "UNCERTAIN":
                        result["issues"].append("retention_availability_unconfirmed")
                    result["actual"] = inspected
                    result["issues"].extend(inspected["issues"])
                    db.execute("INSERT OR IGNORE INTO checked VALUES (?)", (path_key,))
                    for field, actual in (("spot_image_width", "width"), ("spot_image_height", "height"), ("spot_image_mime", "mime")):
                        expected = row.get(field, "").strip()
                        if expected and str(inspected.get(actual)) != expected:
                            result["issues"].append(actual + "_mismatch")
                    baseline = db.execute("SELECT record FROM inventory WHERE path=?", (path_key,)).fetchone()
                    if baseline is None or json.loads(baseline[0]).get("sha256") != inspected.get("sha256"):
                        result["issues"].append("not_matching_initial_inventory")
                    if trace_paths:
                        result["issues"].extend(_match_image_trace(db, capture_id, header, row,
                                                                   inspected.get("sha256"), settings_counts))
                        summary["trace_matched_fact_rows"] += not result["issues"]
                except FileNotFoundError:
                    result["issues"].append("missing_file")
                except (OSError, ValueError) as error:
                    result["issues"].append(str(error) if isinstance(error, ValueError) else "file_read_failed")
                if "availability" not in result:
                    result["availability"] = "UNCERTAIN"
                    summary["availability_counts"]["UNCERTAIN"] += 1
                result["status"] = "FAIL" if result["issues"] else "PASS"
                record(result)
        except (csv.Error, UnicodeError):
            record({"fact_path": str(fact.path), "issues": ["fact_parse_failed"]})
    if part is not None and (row_count, low, high) != (part["rows"], part["smallest"], part["largest"]):
        record({"fact_path": str(fact.path), "issues": ["image_part_count_or_range_mismatch"]})
    return last_capture


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fact", required=True, type=Path)
    parser.add_argument("--capture-root", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--image-trace", action="append", type=Path, default=[],
                        help="Supply every segment of the original producer trace (repeatable).")
    args = parser.parse_args()
    try:
        result = audit_image_files(args.fact, args.capture_root, args.output_dir, trace_paths=args.image_trace)
    except (OSError, ValueError, csv.Error, UnicodeError) as error:
        print(json.dumps({"status": "FAIL", "error_type": type(error).__name__, "full_data_gate": "NOT_EVALUATED"}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
