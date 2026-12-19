"""Compare stored CSV, SPOT temperature facts, and SPOT image outputs offline."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.FacilityData.persistence_identity import (
    TEMPERATURE_PERSISTENCE_IDENTITY_ROW_KEY, TEMPERATURE_PERSISTENCE_IDENTITY_VERSION,
    temperature_persistence_identity_digest,
)
from backend.FacilityData.persistence_validation import validate_csv_persistence_trace
from scripts.persistence_audit_inputs import (
    fact_row_digest, parse_json_object, read_trace_segments, records_admission_rejection, reject_links,
    sha256_file, snapshot_file, trace_digest, trace_integer, trace_text,
)
from scripts.validate_spot_image_files import ImageOutputLocation, audit_image_files, audit_image_outputs, audit_image_trace


PERSISTENCE_OUTPUT_AUDIT_CONTRACT = "PERSISTENCE_OUTPUT_AUDIT_V1"
_AUDIT_COMPONENT_PATHS = (
    "scripts/persistence_audit_inputs.py",
    "scripts/persistence_trace_container.py",
    "scripts/validate_spot_image_files.py",
    "backend/FacilityData/persistence_identity.py",
    "backend/FacilityData/persistence_payload.py",
    "backend/FacilityData/persistence_validation.py",
    "backend/FacilityData/spot_image_history.py",
    "backend/FacilityData/spot_image_segments.py",
    "backend/FacilityData/spot_image_fact.py",
    "backend/FacilityData/spot_image_retention.py",
    "backend/FacilityData/metadata_publication.py",
)
_WRITTEN = {"DATA_WRITTEN_EVIDENCE_PENDING", "COMMITTED"}
_RECOVERABLE = {"RECOVERY_PENDING", "UNCERTAIN"}
_CSV_CONFLICTS = {
    "csv_config_interval_mismatch", "csv_config_contract_mismatch", "csv_destination_contract_mismatch",
    "csv_file_identity_mismatch", "csv_output_content_hash_mismatch", "csv_row_bytes_mismatch", "csv_row_truncated",
    "csv_file_end_size_mismatch", "csv_metadata_hash_mismatch", "overlapping_csv_row_locations",
    "csv_runtime_closeout_failed", "recorded_csv_write_failure", "csv_admissions_rejected",
}
_TRACE_SEGMENT_GAPS = {
    "invalid_trace_size_or_termination", "invalid_trace_record_count", "unsupported_trace_schema", "unpublished_trace_segment",
}
_IMAGE_TRACE_GAPS = {
    "image_output_coverage_unconfirmed", "missing_image_trace_segment", "missing_image_output_evidence",
    "missing_image_output_result", "missing_image_acquisition_or_binding", "missing_image_input",
    "image_fact_output_unconfirmed", "image_jpeg_output_unconfirmed",
} | _TRACE_SEGMENT_GAPS
_TEMPERATURE_TRACE_GAPS = {
    "missing_temperature_trace_boundary_or_segment", "incomplete_temperature_trace_detail",
    "unconfirmed_temperature_production", "unconfirmed_temperature_output", "missing_temperature_fact_evidence",
} | _TRACE_SEGMENT_GAPS


def _original_path(value: Any) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("invalid_original_temperature_path")
    windows = PureWindowsPath(value)
    path = windows if windows.drive else PurePosixPath(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("invalid_original_temperature_path")
    return windows.as_posix().lower() if windows.drive else path.as_posix()


def _binding(record: dict[str, Any]) -> tuple[str, int, str]:
    owner, generation = record.get("owner_instance_id"), record.get("config_generation")
    if not trace_text(owner) or not trace_integer(generation):
        raise ValueError("invalid_temperature_binding")
    return owner, generation, _original_path(record.get("fact_path"))


def _index_temperature_record(db: sqlite3.Connection, producer: str, position: str, record: dict[str, Any]) -> None:
    kind = record.get("kind")
    if kind == "temperature_disposition_range":
        first, last = record.get("first_producer_seq"), record.get("last_producer_seq")
        status = record.get("status")
        if (not trace_integer(first) or not trace_integer(last) or first > last
                or not trace_text(status) or status == "ACCEPTED"):
            raise ValueError("invalid_temperature_disposition_range")
        db.execute("INSERT INTO exclusions VALUES (?, ?)", (first, last))
        return
    if kind == "temperature_production":
        sequence, key = record.get("producer_seq"), record.get("observation_key")
        if (not trace_integer(sequence) or key != f"{producer}:{sequence}"
                or record.get("required_sinks") != ["temperature_fact"]):
            raise ValueError("invalid_temperature_production")
        settings = record.get("temperature_settings_identity")
        supported = settings is not None and not (isinstance(settings, dict) and settings.get("contract_version")
                                                   not in (None, TEMPERATURE_PERSISTENCE_IDENTITY_VERSION))
        digest = temperature_persistence_identity_digest(settings) if supported else None
        if supported and (digest is None or settings["observation_key"] != key):
            raise ValueError("invalid_temperature_settings_identity")
        db.execute("INSERT INTO productions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (key, sequence, position, *_binding(record), digest,
                    int(settings["build_git_commit"] is not None) if digest is not None else None))
        return
    if kind == "temperature_output_result":
        key, recovery, state = (record.get(field) for field in ("observation_key", "recovery", "state"))
        source, output, identity = (record.get(field) for field in (
            "source_payload_hash", "output_payload_hash", "file_identity"))
        if (not trace_text(key) or type(recovery) is not bool or not isinstance(state, str)
                or state not in _WRITTEN | _RECOVERABLE | {"FAILED"} or record.get("sink_id") != "temperature_fact"
                or (source is not None and not trace_digest(source))
                or (output is not None and not trace_digest(output))
                or (identity is not None and (not isinstance(identity, list) or len(identity) != 4
                                              or any(type(value) is not int for value in identity)))
                or (state in _WRITTEN and (source is None or output is None or identity is None))):
            raise ValueError("invalid_temperature_output_result")
        db.execute("INSERT INTO outputs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (key, position, *_binding(record), recovery, state, source, output, json.dumps(identity)))


def _read_temperature_trace(
    db: sqlite3.Connection, traces: Sequence[Path], inputs: list[dict[str, Any]], issues: set[str],
) -> dict[str, Any] | None:
    headers = set()
    scopes = set()
    markers = {}
    positions = {}
    for path in traces:
        try:
            for identity, records, snapshot in read_trace_segments(path.absolute()):
                producer, _, segment = identity
                if identity in headers:
                    raise ValueError("duplicate_temperature_trace_segment")
                headers.add(identity)
                for ordinal, record in enumerate(records):
                    kind, scope = record.get("kind"), record.get("scope_id")
                    if not trace_text(kind) or not kind.startswith("temperature_") or not trace_text(scope):
                        raise ValueError("invalid_temperature_trace_scope")
                    if records_admission_rejection(record, "temperature"):
                        issues.add("recorded_temperature_admission_rejection")
                    scopes.add(scope)
                    position = f"{segment:019}:{ordinal:04}"
                    if kind in ("temperature_producer_start", "temperature_producer_stop", "temperature_producer_summary"):
                        if kind in markers:
                            raise ValueError("duplicate_temperature_trace_boundary")
                        markers[kind], positions[kind] = record, position
                    _index_temperature_record(db, producer, position, record)
        except FileNotFoundError:
            issues.add("missing_temperature_trace_boundary_or_segment")
            continue
        except ValueError as error:
            code = str(error)
            if code not in _TRACE_SEGMENT_GAPS:
                raise
            issues.add(code)
            continue
        inputs.append(snapshot)
    if len({header[:2] for header in headers}) > 1 or len(scopes) > 1:
        raise ValueError("multiple_temperature_trace_scopes")
    if not headers:
        return None
    if max(header[2] for header in headers) != len(headers) or len(markers) != 3:
        issues.add("missing_temperature_trace_boundary_or_segment")
        return None
    start, stop, summary = (markers[f"temperature_producer_{kind}"] for kind in ("start", "stop", "summary"))
    after, final, accepted = start.get("after_producer_seq"), stop.get("final_producer_seq"), summary.get("accepted_count")
    if (not trace_integer(after, 0) or not trace_integer(final, 0) or not trace_integer(accepted, 0)
            or not after <= final or accepted > final - after
            or summary.get("producer_instance_id") != next(iter(headers))[0]
            or summary.get("last_producer_seq") != final or summary.get("production_after_seq") != after
            or not positions["temperature_producer_start"] < positions["temperature_producer_stop"] < positions["temperature_producer_summary"]
            or db.execute("SELECT 1 FROM productions WHERE position <= ? OR position >= ? LIMIT 1",
                          (positions["temperature_producer_start"], positions["temperature_producer_stop"])).fetchone()
            or db.execute("SELECT 1 FROM outputs WHERE position <= ? OR position >= ? LIMIT 1",
                          (positions["temperature_producer_start"], positions["temperature_producer_stop"])).fetchone()):
        raise ValueError("temperature_trace_boundary_mismatch")
    if summary.get("details_incomplete") is not False:
        issues.add("incomplete_temperature_trace_detail")
    previous, excluded = after, 0
    for first, last in db.execute("SELECT first, last FROM exclusions ORDER BY first"):
        if not previous < first <= last <= final:
            raise ValueError("temperature_disposition_overlap_or_outside_scope")
        excluded += last - first + 1
        previous = last
    unexcluded = final - after - excluded
    if accepted > unexcluded or (not issues and accepted != unexcluded):
        raise ValueError("temperature_disposition_count_mismatch")
    summary["scope_range"] = [after, final]
    return summary


def _temperature_file_issue(before: tuple, file: dict, sha256: str, output: str, identity: str) -> str | None:
    device, inode, size, _ = json.loads(identity)
    if size <= 0 or size > before[0] or (file["original_identity_checked"] and (device, inode) != (before[4], before[3])):
        return "temperature_fact_file_identity_or_size_mismatch"
    return "temperature_fact_output_hash_mismatch" if sha256 != output else None


def _match_temperature_attempts(
    db: sqlite3.Connection, key: str, before: tuple, file: dict, sha256: str, trace_complete: bool,
    production: tuple | None,
) -> str | None:
    file_destination = _original_path(file["original_path"])
    if production is None:
        if trace_complete:
            return "unexpected_temperature_fact_key"
        observed = db.execute(
            "SELECT destination, state, digest, identity FROM outputs WHERE key=? ORDER BY position DESC LIMIT 1", (key,),
        ).fetchone()
        if observed is not None and observed[0] == file_destination and observed[1] in _WRITTEN:
            issue = _temperature_file_issue(before, file, sha256, observed[2], observed[3])
            if issue is not None:
                return issue
        return "unconfirmed_temperature_production"
    at, owner, generation, destination = production
    if file_destination != destination:
        return "temperature_fact_destination_mismatch"
    state = source = output = identity = None
    for position, result_owner, result_generation, result_dest, recovery, next_state, next_source, output, identity in db.execute(
            "SELECT position, owner, generation, destination, recovery, state, source, digest, identity "
            "FROM outputs WHERE key=? ORDER BY position", (key,)):
        if (owner, generation, destination) != (result_owner, result_generation, result_dest) or position <= at:
            return "temperature_output_binding_mismatch"
        if (bool(recovery) != (state in _RECOVERABLE)
                or state in _WRITTEN | {"FAILED"}
                or (state is not None and (source is None or source != next_source))):
            return "temperature_recovery_sequence_mismatch"
        state, source = next_state, next_source
    if state not in _WRITTEN:
        return "unconfirmed_temperature_output"
    return _temperature_file_issue(before, file, sha256, output, identity)


def _temperature_row_settings_status(provenance: str, digest: str | None, build_known: bool) -> str:
    if TEMPERATURE_PERSISTENCE_IDENTITY_ROW_KEY not in provenance:
        return "missing" if digest is not None else "legacy"
    try:
        data = parse_json_object(provenance)
    except (ValueError, RecursionError):
        return "mismatch"
    actual = data.get(TEMPERATURE_PERSISTENCE_IDENTITY_ROW_KEY)
    if not trace_digest(actual) or (digest is not None and digest != actual):
        return "mismatch"
    if digest is None:
        return "missing"
    return "verified" if build_known else "unknown_build"


def _read_temperature_facts(
    db: sqlite3.Connection, files: Sequence[tuple[str, Path]], inputs: list[dict[str, Any]],
    issues: set[str], trace_complete: bool, settings_counts: Counter[str],
) -> int:
    destinations, copies = set(), set()
    checked = 0
    for original, path in files:
        path = path.absolute()
        destination = _original_path(original)
        try:
            snapshot = snapshot_file(path)
        except FileNotFoundError:
            issues.add("missing_temperature_fact_evidence")
            continue
        before = tuple(snapshot["identity"])
        if destination in destinations or before[3:] in copies:
            raise ValueError("duplicate_temperature_fact_destination_or_input")
        destinations.add(destination)
        copies.add(before[3:])
        inputs.append(snapshot)
        file = {"original_path": original, "original_identity_checked": destination == _original_path(str(path))}
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            header = next(reader, [])
            if "spot_observation_key" not in header or len(header) != len(set(header)):
                raise ValueError("invalid_temperature_fact_header")
            column = header.index("spot_observation_key")
            provenance_column = header.index("evidence_provenance_json") if "evidence_provenance_json" in header else None
            for row in reader:
                if len(row) != len(header) or not trace_text(row[column]):
                    raise ValueError("invalid_temperature_fact_row")
                key = row[column]
                if db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (key,)).rowcount != 1:
                    issues.add("duplicate_temperature_fact_key")
                    continue
                sha256 = fact_row_digest("SPOT_OBSERVATION_FACT_ROW_CONTENT_V1", header, row)
                production = db.execute("SELECT position, owner, generation, destination, settings_digest, build_known "
                                        "FROM productions WHERE key=?", (key,)).fetchone()
                issue = _match_temperature_attempts(db, key, before, file, sha256, trace_complete,
                                                     production[:4] if production is not None else None)
                if issue is not None:
                    issues.add(issue)
                else:
                    checked += 1
                    provenance = row[provenance_column] if provenance_column is not None else ""
                    settings_status = _temperature_row_settings_status(provenance, production[4], bool(production[5]))
                    settings_counts[settings_status] += 1
    return checked


def audit_temperature_outputs(files: Sequence[tuple[str, Path]], traces: Sequence[Path]) -> dict[str, Any]:
    """Check the supplied closed producer scope and original-path to copy bindings."""
    issues: set[str] = set()
    settings_counts: Counter[str] = Counter()
    inputs: list[dict[str, Any]] = []
    checked = 0
    accepted = None
    usable_trace = False
    try:
        with tempfile.TemporaryDirectory(prefix="sfl-temperature-audit-") as workspace, closing(
                sqlite3.connect(Path(workspace) / "index.sqlite")) as db:
            db.executescript("""
                PRAGMA cache_size=-1024;
                PRAGMA temp_store=FILE;
                CREATE TABLE productions (key TEXT PRIMARY KEY, sequence INTEGER UNIQUE, position TEXT,
                                          owner TEXT, generation INTEGER, destination TEXT,
                                          settings_digest TEXT, build_known INTEGER);
                CREATE TABLE exclusions (first INTEGER PRIMARY KEY, last INTEGER);
                CREATE TABLE outputs (key TEXT, position TEXT, owner TEXT, generation INTEGER, destination TEXT,
                                      recovery INTEGER, state TEXT, source TEXT, digest TEXT, identity TEXT,
                                      PRIMARY KEY (key, position));
                CREATE TABLE seen (key TEXT PRIMARY KEY);
            """)
            summary = _read_temperature_trace(db, traces, inputs, issues)
            usable_trace = bool(inputs)
            trace_complete = summary is not None and not issues
            if summary is not None:
                accepted = summary["accepted_count"]
            if usable_trace:
                if not files and accepted != 0:
                    issues.add("missing_temperature_fact_evidence")
                checked = _read_temperature_facts(db, files, inputs, issues, trace_complete, settings_counts)
            if settings_counts["mismatch"]:
                issues.add("temperature_settings_identity_row_mismatch")
            if db.execute("SELECT 1 FROM outputs WHERE state='FAILED' LIMIT 1").fetchone():
                issues.add("recorded_temperature_write_failure")
            if summary is not None and db.execute("SELECT 1 FROM productions WHERE sequence <= ? OR sequence > ? LIMIT 1",
                                                  summary["scope_range"]).fetchone():
                issues.add("temperature_production_outside_scope")
            if trace_complete and db.execute(
                "SELECT 1 FROM outputs WHERE NOT EXISTS (SELECT 1 FROM productions WHERE productions.key=outputs.key) "
                "OR outputs.key IN (SELECT key FROM productions p JOIN exclusions e ON p.sequence BETWEEN e.first AND e.last) LIMIT 1"
            ).fetchone():
                issues.add("temperature_output_without_acceptance")
            if trace_complete and "missing_temperature_fact_evidence" not in issues and db.execute(
                "SELECT 1 FROM productions p WHERE p.key NOT IN (SELECT key FROM seen) "
                "AND COALESCE((SELECT last FROM exclusions WHERE first <= p.sequence ORDER BY first DESC LIMIT 1), 0) < p.sequence LIMIT 1"
            ).fetchone():
                issues.add("missing_temperature_fact_row")
            if trace_complete and not issues and checked != accepted:
                issues.add("temperature_matched_count_mismatch")
    except (OSError, ValueError, csv.Error, sqlite3.Error, RecursionError) as error:
        code = str(error) if type(error) is ValueError else "temperature_audit_read_or_format_error"
        issues.add(code)
    for snapshot in inputs:
        try:
            if snapshot_file(Path(snapshot["path"])) != snapshot:
                issues.add("temperature_input_changed")
        except (OSError, ValueError):
            issues.add("temperature_input_changed")
    if issues - _TEMPERATURE_TRACE_GAPS:
        status = "FAIL"
    elif issues == {"unsupported_trace_schema"} and not usable_trace:
        status = "NOT_EVALUATED"
    elif issues:
        status = "INCOMPLETE"
    else:
        status = "VERIFIED" if checked else "NOT_EVALUATED"
    if issues.intersection({"invalid_temperature_settings_identity", "temperature_settings_identity_row_mismatch"}):
        settings_status = "FAIL"
    elif status == "VERIFIED" and checked and settings_counts["verified"] == checked:
        settings_status = "VERIFIED"
    elif settings_counts["verified"] or settings_counts["missing"]:
        settings_status = "INCOMPLETE"
    else:
        settings_status = "NOT_EVALUATED"
    return {"status": status, "scope": "supplied_temperature_producer_and_fact_rows", "accepted_count": accepted,
            "matched_rows": checked, "issues": sorted(issues), "inputs": inputs,
            "settings_identity": {"status": settings_status, "row_counts": dict(settings_counts)}}


def _image_verdict(result: dict[str, Any]) -> str:
    issues = set(result.get("issue_counts", ()))
    trace_status = result["image_trace_gate"]
    if ("unsupported_trace_schema" in issues and issues <= _IMAGE_TRACE_GAPS
            and not result.get("image_trace_inputs")):
        return "NOT_EVALUATED"
    if issues:
        return "INCOMPLETE" if issues <= _IMAGE_TRACE_GAPS else "FAIL"
    if trace_status == "VERIFIED" and result["image_output_coverage_status"] != "VERIFIED":
        return "INCOMPLETE"
    return trace_status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv-trace", action="append", type=Path, default=[])
    parser.add_argument("--csv-root", action="append", type=Path, default=[])
    parser.add_argument("--temperature-trace", action="append", type=Path, default=[])
    parser.add_argument("--temperature-fact", action="append", nargs=2, metavar=("ORIGINAL", "INPUT"), default=[])
    parser.add_argument("--image-trace", action="append", type=Path, default=[])
    parser.add_argument("--image-fact", type=Path)
    parser.add_argument("--image-root", type=Path)
    parser.add_argument("--image-location", action="append", nargs=4,
                        metavar=("ORIGINAL_FACT", "INPUT_FACT", "ORIGINAL_ROOT", "INPUT_ROOT"),
                        help="Bind an original image output location to its copied inputs (repeatable).")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output_dir = args.output_dir.absolute()
    if args.image_location:
        if args.image_fact is not None or args.image_root is not None:
            parser.error("--image-location cannot be combined with --image-fact or --image-root")
        locations = [ImageOutputLocation(fact, Path(copy), root, Path(images))
                     for fact, copy, root, images in args.image_location]
        image_roots = [path for item in locations for path in (item.fact_path.parent, item.capture_root)]
    else:
        if (args.image_fact is None) != (args.image_root is None):
            parser.error("provide --image-location or both --image-fact and --image-root")
        locations = []
        image_roots = [args.image_fact.parent, args.image_root] if args.image_fact is not None else []
    roots = [*args.csv_root, *image_roots, *(Path(path).parent for _, path in args.temperature_fact)]
    if any(output_dir.is_relative_to(root.resolve()) for root in roots):
        parser.error("output directory must be outside data input roots")
    try:
        reject_links(output_dir.parent)
        output_dir.mkdir()
        tool_path = Path(__file__)
        tool_sha256 = sha256_file(tool_path)
        source_root = tool_path.resolve().parents[1]
        component_hashes = {path: sha256_file(source_root / path) for path in _AUDIT_COMPONENT_PATHS}
        csv_result = validate_csv_persistence_trace(args.csv_trace, data_roots=args.csv_root)
        temperature_result = audit_temperature_outputs([(original, Path(path)) for original, path in args.temperature_fact],
                                                       args.temperature_trace)
        try:
            if locations:
                image_result = audit_image_outputs(locations, output_dir / "image", trace_paths=args.image_trace)
            elif args.image_fact is not None:
                image_result = audit_image_files(args.image_fact, args.image_root, output_dir / "image", trace_paths=args.image_trace)
            elif args.image_trace:
                image_result = audit_image_trace(args.image_trace)
            else:
                image_result = {"image_trace_gate": "NOT_EVALUATED"}
        except FileNotFoundError:
            image_result = audit_image_trace(args.image_trace)
        except (OSError, ValueError, csv.Error, sqlite3.Error) as error:
            image_result = {"image_trace_gate": "FAIL", "error_type": type(error).__name__}
        csv_identity = csv_result["csv_settings_identity"]
        settings_gates = {"csv": csv_identity["status"],
                          "temperature": temperature_result["settings_identity"]["status"],
                          "images": image_result.get("settings_identity", {}).get("status", "NOT_EVALUATED")}
        settings_values = set(settings_gates.values())
        if "FAIL" in settings_values:
            settings_status = "FAIL"
        elif settings_values == {"VERIFIED"}:
            settings_status = "VERIFIED"
        elif settings_values.intersection({"VERIFIED", "INCOMPLETE"}):
            settings_status = "INCOMPLETE"
        else:
            settings_status = "NOT_EVALUATED"
        csv_gate = ("FAIL" if csv_identity["status"] == "FAIL" or _CSV_CONFLICTS.intersection(csv_result["csv_integrity_issues"])
                    else csv_result["csv_integrity_status"])
        gates = {"csv": csv_gate, "temperature": temperature_result["status"], "images": _image_verdict(image_result)}
        status = "VERIFIED" if set(gates.values()) == {"VERIFIED"} else "FAIL" if "FAIL" in gates.values() else "INCOMPLETE"
        if (sha256_file(tool_path) != tool_sha256
                or any(sha256_file(source_root / path) != digest for path, digest in component_hashes.items())):
            raise ValueError("audit_tool_changed_during_run")
        result = {"status": status, "contract_version": PERSISTENCE_OUTPUT_AUDIT_CONTRACT,
                  "tool_sha256": tool_sha256, "validator_component_sha256": component_hashes,
                  "scope": "explicitly_supplied_storage_output_evidence",
                  "csv_settings_identity": csv_identity,
                  "settings_identity": {"status": settings_status, "gates": settings_gates},
                  "data_integrity_status": "NOT_EVALUATED", "gates": gates,
                  "csv": csv_result, "temperature": temperature_result, "images": image_result}
        (output_dir / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": status, "gates": gates}))
        return 0 if status == "VERIFIED" else 1
    except (OSError, ValueError) as error:
        print(json.dumps({"status": "INCOMPLETE", "error_type": type(error).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
