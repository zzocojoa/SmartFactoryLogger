"""Review one shutdown attempt against a separately captured process wait result."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.persistence_audit_inputs import parse_json_object, snapshot_file, trace_digest


_CONTROL_STAGES = (
    "spot_poll_loop_stopped", "spot_diagnostic_journal_stopped", "spot_observation_fact_drained",
    "spot_image_capture_drained", "plc_service_stopped", "logger_service_stopped",
    "comm_metrics_logger_service_stopped", "memory_service_stopped", "config_sync_agent_stopped",
    "config_watch_service_stopped",
)
_IMAGE_COUNTS = (
    "unfinished_tasks", "pending_recovery", "pending_output_publication_count", "pending_payload_bytes",
    "historical_failures", "new_failures_during_drain", "failure_count",
)


def _read(path: Path, inputs: list[dict[str, Any]]) -> tuple[bytes, str]:
    snapshot = snapshot_file(path.absolute())
    inputs.append(snapshot)
    body = path.read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    if digest != snapshot["sha256"]:
        raise ValueError("closeout_input_changed")
    return body, digest


def _receipt(path: Path, inputs: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    body, digest = _read(path, inputs)
    sidecar, _ = _read(path.with_name(path.name + ".sha256"), inputs)
    if sidecar.strip() != digest.encode("ascii"):
        raise ValueError("shutdown_receipt_hash_mismatch")
    return parse_json_object(body.decode("utf-8")), digest


def _attempt(final_path: Path, inputs: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    name = re.fullmatch(r"([0-9a-f]{32})\.final\.json", final_path.name)
    if name is None:
        raise ValueError("shutdown_final_filename_invalid")
    attempt_id = name[1]
    begin, begin_digest = _receipt(final_path.with_name(f"{attempt_id}.begin.json"), inputs)
    final, final_digest = _receipt(final_path, inputs)
    identity = final.get("identity")
    if (begin.get("phase") != "begin" or final.get("phase") != "final"
            or type(final.get("schema_version")) is not int or final["schema_version"] != 1
            or type(begin.get("schema_version")) is not int or begin["schema_version"] != 1
            or begin.get("attempt_id") != attempt_id or final.get("attempt_id") != attempt_id
            or final.get("begin_sha256") != begin_digest or final.get("before_verified") is not True
            or final.get("entrypoint") not in ("control", "lifespan") or begin.get("entrypoint") != final["entrypoint"]
            or not isinstance(identity, dict) or begin.get("identity") != identity
            or type(identity.get("backend_process_id")) is not int or identity["backend_process_id"] <= 0
            or any(not isinstance(identity.get(key), str) or not identity[key]
                   for key in ("backend_session_id", "backend_generation_id"))
            or not isinstance(final.get("image_shutdown_id"), str) or not final["image_shutdown_id"]
            or begin.get("image_shutdown_id") != final["image_shutdown_id"]
            or any(item.get(key) is not False for item in (begin, final)
                   for key in ("process_exit_observed", "installation_clearance"))):
        raise ValueError("shutdown_attempt_binding_mismatch")
    return final, final_digest


def _stage_result(final: dict[str, Any]) -> tuple[str, str | None]:
    code, image, stages = (final.get(key) for key in ("stage_exit_code", "image_capture", "stages"))
    if type(code) is not int or not isinstance(image, dict) or not isinstance(stages, dict):
        return "INCOMPLETE", "shutdown_stage_evidence_missing"
    if image.get("shutdown_id") != final["image_shutdown_id"]:
        return "FAIL", "shutdown_image_binding_mismatch"
    if code:
        return "FAIL", "shutdown_stages_nonzero"
    if final["entrypoint"] == "control":
        if any(type(stages.get(key)) is not bool for key in _CONTROL_STAGES):
            return "INCOMPLETE", "shutdown_stage_evidence_missing"
        clean = all(stages[key] for key in _CONTROL_STAGES)
    else:
        if not isinstance(stages.get("failed_stages"), list) or type(stages.get("primary_error")) is not bool:
            return "INCOMPLETE", "shutdown_stage_evidence_missing"
        clean = not stages["failed_stages"] and not stages["primary_error"]
    flags = {"writes_drained": True, "worker_alive": False, "integrity_unresolved": False}
    if (any(type(image.get(key)) is not bool for key in flags)
            or any(type(image.get(key)) is not int for key in _IMAGE_COUNTS)):
        return "INCOMPLETE", "shutdown_image_evidence_missing"
    if not clean or any(image[key] is not value for key, value in flags.items()) or any(image[key] for key in _IMAGE_COUNTS):
        return "FAIL", "shutdown_clean_stage_conflicts_with_evidence"
    return "VERIFIED", None


def _process_result(proof: dict[str, Any], final: dict[str, Any], final_digest: str) -> tuple[str, str | None]:
    if proof.get("schema") != "sfl-shutdown-process-exit-v1" or type(proof.get("exit_code")) is not int:
        return "INCOMPLETE", "process_exit_contract_missing"
    if proof.get("attempt_id") != final["attempt_id"] or proof.get("final_sha256") != final_digest:
        return "FAIL", "process_exit_attempt_mismatch"
    identity = final["identity"]
    if type(proof.get("pid")) is not int or proof["pid"] != identity["backend_process_id"] or proof.get("identity") != identity:
        return "FAIL", "process_exit_identity_mismatch"
    if proof["exit_code"] != 0:
        return "FAIL", "process_exit_nonzero"
    return "VERIFIED", None


def audit_shutdown_attempt(final_path: Path, *, process_exit_path: Path | None = None,
                           process_exit_sha256: str | None = None) -> dict[str, Any]:
    """Review the supplied attempt; a caller must pin the independent observer's bytes."""
    inputs: list[dict[str, Any]] = []
    result: dict[str, Any] = {"scope": "shutdown_attempt_and_pinned_process_wait", "status": "INCOMPLETE",
                              "stages_status": "NOT_EVALUATED", "process_exit_status": "NOT_EVALUATED",
                              "generation_manifest_status": "NOT_EVALUATED", "inputs": inputs, "issues": []}
    issues = result["issues"]
    try:
        final, digest = _attempt(final_path, inputs)
        result.update(attempt_id=final["attempt_id"], image_shutdown_id=final["image_shutdown_id"],
                      final_sha256=digest, stage_exit_code=final.get("stage_exit_code"),
                      image_capture=final.get("image_capture"), stages=final.get("stages"))
        result["stages_status"], issue = _stage_result(final)
        if issue:
            issues.append(issue)
        if process_exit_path is not None:
            if not trace_digest(process_exit_sha256):
                result["process_exit_status"] = "INCOMPLETE"
                issues.append("process_exit_pin_required")
            else:
                body, process_digest = _read(process_exit_path, inputs)
                if process_digest != process_exit_sha256:
                    raise ValueError("process_exit_sha256_mismatch")
                proof = parse_json_object(body.decode("utf-8"))
                result["process_exit_status"], issue = _process_result(proof, final, digest)
                result["observed_process_exit_code"] = proof.get("exit_code")
                if issue:
                    issues.append(issue)
                if "storage" in proof and issue in (None, "process_exit_nonzero"):
                    from scripts.persistence_generation_audit import audit_generation_storage

                    result["scope"] = "shutdown_attempt_process_wait_and_generation_storage"
                    result["generation_manifest_status"] = "INCOMPLETE"
                    try:
                        storage = audit_generation_storage(
                            proof["storage"], inputs, image_shutdown_id=final["image_shutdown_id"])
                    except (ValueError, RecursionError):
                        result["generation_manifest_status"] = "FAIL"
                        raise
                    result["generation_storage"] = storage
                    result["generation_manifest_status"] = storage["status"]
                    issues.extend(storage["issues"])
        statuses = {result["stages_status"], result["process_exit_status"]}
        if result["generation_manifest_status"] != "NOT_EVALUATED":
            statuses.add(result["generation_manifest_status"])
        result["status"] = "VERIFIED" if statuses == {"VERIFIED"} else "FAIL" if "FAIL" in statuses else "INCOMPLETE"
    except OSError:
        issues.append("shutdown_input_unavailable")
        if result["stages_status"] == "FAIL":
            result["status"] = "FAIL"
    except (ValueError, RecursionError) as error:
        result["status"] = "FAIL"
        issues.append(str(error) if type(error) is ValueError else "shutdown_input_format_error")
    for snapshot in inputs:
        try:
            unchanged = snapshot_file(Path(snapshot["path"])) == snapshot
        except (OSError, ValueError):
            unchanged = False
        if not unchanged:
            result["status"] = "FAIL"
            issues.append("shutdown_input_changed")
    result["issues"] = sorted(set(issues))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--final-receipt", required=True, type=Path)
    parser.add_argument("--process-exit", nargs=2, metavar=("PATH", "SHA256"))
    args = parser.parse_args()
    path, digest = args.process_exit or (None, None)
    result = audit_shutdown_attempt(args.final_receipt, process_exit_path=Path(path) if path is not None else None,
                                    process_exit_sha256=digest)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
