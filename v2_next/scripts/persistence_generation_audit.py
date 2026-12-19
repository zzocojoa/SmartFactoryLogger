"""Compare generation closeout metadata against native storage pinned by the exit observer."""

import csv
from pathlib import Path, PurePosixPath
from typing import Any

from backend.FacilityData.spot_observation_fact import is_spot_observation_fact_filename
from backend.FacilityData.spot_image_history import closed_history, expects_history
from backend.FacilityData.spot_image_segments import _CATALOG
from scripts.persistence_audit_inputs import parse_json_object, read_trace_segments, snapshot_file, trace_digest, trace_integer


def _observed_files(root: Path, files: Any, inputs: list[dict[str, Any]]) -> dict[Path, dict[str, Any]]:
    if not isinstance(files, dict) or not files:
        raise ValueError("shutdown_storage_file_pins_missing")
    pinned = {}
    for name, expected in files.items():
        if not isinstance(name, str) or any(character in name for character in "\\:\x00") or not trace_digest(expected):
            raise ValueError("invalid_shutdown_storage_file_pin")
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError("shutdown_storage_path_outside_root")
        path = root.joinpath(*relative.parts)
        if path in pinned:
            raise ValueError("duplicate_shutdown_storage_file_pin")
        snapshot = snapshot_file(path)
        inputs.append(snapshot)
        if snapshot["sha256"] != expected:
            raise ValueError("shutdown_storage_file_sha256_mismatch")
        pinned[path] = snapshot
    return pinned


def _closed_csv_storage(traces: list[Path], producer: str, pinned: dict[Path, dict[str, Any]]) -> dict[Path, set[int]]:
    if len(traces) != len(set(traces)):
        raise ValueError("duplicate_shutdown_csv_trace")
    closed: dict[Path, set[int]] = {}
    for trace in traces:
        for identity, records, snapshot in read_trace_segments(trace):
            if identity[0] != producer or snapshot != pinned[trace]:
                raise ValueError("shutdown_csv_trace_producer_or_bytes_mismatch")
            for record in records:
                if record.get("kind") != "csv_file_end" or record.get("closed") is not True:
                    continue
                name = record.get("file_path")
                if not isinstance(name, str) or Path(name) not in pinned:
                    raise FileNotFoundError("shutdown_csv_file_unobserved")
                if record.get("sink_id") == "csv_v2":
                    generation = record.get("config_generation")
                    if not trace_integer(generation, minimum=0):
                        raise ValueError("invalid_shutdown_csv_generation")
                    closed.setdefault(Path(name), set()).add(generation)
    return closed


def _manifest_status(path: Path, manifest: Any, pinned: dict[Path, dict[str, Any]]) -> str:
    if not isinstance(manifest, dict) or manifest.get("enabled") is not True or path not in pinned:
        return "INCOMPLETE"
    expected_hash, expected_rows = manifest.get("sha256"), manifest.get("row_count")
    if not trace_digest(expected_hash) or type(expected_rows) is not int or expected_rows < 0:
        return "INCOMPLETE"
    if expected_hash != pinned[path]["sha256"]:
        return "FAIL"
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, [])
            if not header:
                return "FAIL"
            rows = 0
            for row in reader:
                if len(row) != len(header):
                    return "FAIL"
                rows += 1
    except (csv.Error, UnicodeError):
        return "FAIL"
    return "VERIFIED" if rows == expected_rows else "FAIL"


def _segmented_image_status(root: Path, manifest: dict[str, Any], pinned: dict[Path, dict[str, Any]],
                            initial_manifest: dict[str, Any] | None = None) -> str:
    """Only the shutdown receipt plus pinned native bytes can confirm the full history."""
    catalog = root / _CATALOG
    if catalog not in pinned:
        return "INCOMPLETE"
    try:
        history = closed_history(catalog)
        final = root / "spot_image_fact_manifest.final.json"
        if not history or final not in pinned:
            return "INCOMPLETE"
        if (manifest != history.manifest or manifest["fact_path"] != str(history.paths[-1])
                or history.digest != pinned[catalog]["sha256"] or history.final_digest != pinned[final]["sha256"]):
            return "FAIL"
        if initial_manifest is not None:
            history.confirm_manifest(initial_manifest)
        archives = {ref.part.name: ref for ref in history.archives}
        for path, part in zip(history.paths, history.parts, strict=True):
            ref = archives.get(part['name'])
            if ref is None:
                if path not in pinned:
                    return "INCOMPLETE"
                if part["sha256"] != pinned[path]["sha256"]:
                    return "FAIL"
            else:
                archive_pins = [(ref.archive, ref.archive_sha256), (ref.receipt, ref.receipt_sha256)]
                if ref.retirement:
                    archive_pins.append((ref.retirement[0], ref.retirement[2]))
                for physical, digest in archive_pins:
                    if physical not in pinned:
                        return 'INCOMPLETE'
                    if pinned[physical]['sha256'] != digest:
                        return 'FAIL'
        if history.archive_view:
            filename, _, digest = history.archive_view
            if filename not in pinned:
                return 'INCOMPLETE'
            if pinned[filename]['sha256'] != digest:
                return 'FAIL'
        for _ in history.rows():
            pass
    except (ValueError, OSError):
        return "FAIL"
    return "VERIFIED"


def _compare_sidecar(
    csv_path: Path,
    generations: set[int],
    pinned: dict[Path, dict[str, Any]],
    image_shutdown_id: str,
) -> dict[str, Any]:
    sidecar = csv_path.with_suffix(".metadata.json")
    item: dict[str, Any] = {"csv_file": str(csv_path), "config_generations": sorted(generations),
                            "temperature": "INCOMPLETE", "image": "INCOMPLETE"}
    if sidecar not in pinned:
        return item
    metadata = parse_json_object(sidecar.read_text(encoding="utf-8"))
    temp = metadata.get("spot_observation_fact_manifest")
    image = metadata.get("spot_image_fact_manifest")
    image_path = csv_path.with_name("spot_image_fact.csv")
    if isinstance(temp, dict) and isinstance(temp.get("path"), str):
        name = temp["path"]
        item["temperature"] = (_manifest_status(csv_path.with_name(name), temp, pinned)
                               if is_spot_observation_fact_filename(name) else "FAIL")
    standalone = csv_path.with_name("spot_image_fact_manifest.final.json")
    segmented = (csv_path.with_name(_CATALOG) in pinned or csv_path.with_name(_CATALOG).exists()
                 or expects_history(metadata) or csv_path.with_name("spot_image_fact.parts.lock").exists()
                 or any(csv_path.parent.glob("spot_image_fact.part-*")))
    if standalone in pinned:
        manifest = parse_json_object(standalone.read_text(encoding="utf-8"))
        if segmented or "segments" in manifest:
            item["image_evidence"] = "shutdown_segments"
            item["image"] = (_segmented_image_status(csv_path.parent, manifest, pinned, image if isinstance(image, dict) else None)
                             if manifest.get("image_shutdown_id") == image_shutdown_id else "FAIL")
            return item
        name = manifest.get("fact_path")
        valid_path = isinstance(name, str) and Path(name) == image_path
        if "image_shutdown_id" in manifest:
            # The sidecar's startup snapshot can predate a later image append.
            # Only the final manifest from this shutdown may supersede it.
            item["image_evidence"] = "shutdown_manifest"
            item["image"] = (_manifest_status(image_path, manifest, pinned)
                             if valid_path and manifest["image_shutdown_id"] == image_shutdown_id else "FAIL")
            return item
        item["final_image"] = _manifest_status(image_path, manifest, pinned) if valid_path else "FAIL"
    if not segmented and isinstance(image, dict) and isinstance(image.get("fact_path"), str):
        item["image"] = (_manifest_status(image_path, image, pinned)
                         if Path(image["fact_path"]) == image_path else "FAIL")
    return item


def audit_generation_storage(storage: Any, inputs: list[dict[str, Any]], *, image_shutdown_id: str) -> dict[str, Any]:
    """Use an authenticated observation of the exited process's native files and trace."""
    if not isinstance(storage, dict):
        raise ValueError("invalid_shutdown_storage_observation")
    root, producer, trace_names = (storage.get(key) for key in ("root", "csv_producer_id", "csv_traces"))
    if (not isinstance(root, str) or not Path(root).is_absolute() or ".." in Path(root).parts
            or not isinstance(producer, str) or not producer or not isinstance(trace_names, list)
            or not trace_names or any(not isinstance(name, str) for name in trace_names)):
        raise ValueError("invalid_shutdown_storage_observation")
    root = Path(root)
    pinned = _observed_files(root, storage.get("files"), inputs)
    if any(name not in storage["files"] for name in trace_names):
        raise FileNotFoundError("shutdown_trace_unpinned")
    traces = [root / name for name in trace_names]
    closed = _closed_csv_storage(traces, producer, pinned)

    from backend.FacilityData.persistence_validation import validate_csv_persistence_trace

    csv_result = validate_csv_persistence_trace(traces, data_roots=[root])
    pending = [str(path.relative_to(root)) for path in pinned if any(".failed.jsonl" in part for part in path.parts)]
    items = [_compare_sidecar(path, closed[path], pinned, image_shutdown_id) for path in sorted(closed)]
    verdicts = [status for item in items for key, status in item.items() if key in ("temperature", "image", "final_image")]
    issues = []
    if "FAIL" in verdicts:
        issues.append("shutdown_generation_manifest_mismatch")
    if not items or "INCOMPLETE" in verdicts:
        issues.append("shutdown_generation_manifest_unconfirmed")
    if csv_result["csv_integrity_status"] != "VERIFIED" or csv_result["runtime_closeout_status"] != "VERIFIED":
        issues.append("shutdown_generation_csv_unconfirmed")
    if pending:
        issues.append("shutdown_temperature_recovery_retained")
    status = "FAIL" if "FAIL" in verdicts else "INCOMPLETE" if issues else "VERIFIED"
    return {"status": status, "issues": issues, "csv": csv_result, "generations": items, "retained_recovery_files": pending}
