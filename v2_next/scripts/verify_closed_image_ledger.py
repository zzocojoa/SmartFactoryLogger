"""Bounded, in-place image-ledger verification and explicit offline legacy preparation.

The pinned shutdown receipt proves the application's drain observation, not an
OS process exit. Native storage also requires a cold runtime check and a read
lease. Relocated evidence can be verified but cannot be prepared for operation.
JPEG contents and the remaining persistence chains require their own audits.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from backend.FacilityData.shutdown_evidence import read_receipt
from backend.FacilityData.spot_image_fact import (
    SPOT_IMAGE_FACT_FILENAME, SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME, SpotImageManifestSnapshot,
)
from backend.FacilityData.spot_image_history import _read, closed_history
from backend.FacilityData.spot_image_segments import (
    _CATALOG, _SealedFiles, _inspect, _load, _ordered_part, _stamp, _validation_ids,
    prepare_legacy_image_parts,
)
from scripts.persistence_audit_inputs import reject_links, trace_digest, trace_integer


def require(condition: object, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def assert_runtime_cold() -> None:
    """Fail closed on a live installed backend/frontend or its dashboard listener."""
    import psutil

    try:
        for process in psutil.process_iter(["name"]):
            name = (process.info.get("name") or "").lower().removesuffix(".exe")
            require(name not in {"smartfactorybackend", "smart-factory"}, "image_runtime_not_cold")
        require(not any(item.status == psutil.CONN_LISTEN and item.laddr.port == 8000
                        for item in psutil.net_connections(kind="tcp") if item.laddr),
                "image_runtime_listener_active")
    except psutil.Error as exc:
        raise ValueError("image_runtime_observation_failed") from exc


def _pinned_receipt(path: Path, digest: str) -> dict[str, Any]:
    require(trace_digest(digest), "invalid_shutdown_receipt_pin")
    # Bound the original routine's small metadata reads, including its sidecar.
    sidecar = path.with_name(path.name + ".sha256")
    reject_links(path)
    reject_links(sidecar)
    require(path.stat().st_size <= 4 * 1024**2 and sidecar.stat().st_size <= 128,
            "shutdown_receipt_budget")
    payload, actual = _read(path, 4 * 1024**2)
    require(actual == digest and read_receipt(path) == payload, "shutdown_receipt_pin_mismatch")
    return payload


def _closed_receipt(path: Path, digest: str, build: str, manifest: dict[str, Any]) -> None:
    receipt = _pinned_receipt(path, digest)
    attempt = receipt.get("attempt_id")
    require(isinstance(attempt, str) and re.fullmatch("[0-9a-f]{32}", attempt)
            and path.name == attempt + ".final.json", "shutdown_receipt_attempt")
    begin = _pinned_receipt(path.with_name(attempt + ".begin.json"), receipt.get("begin_sha256"))
    require(type(receipt.get("schema_version")) is int and type(begin.get("schema_version")) is int
            and receipt["schema_version"] == begin["schema_version"] == 1
            and receipt.get("phase") == "final" and begin.get("phase") == "begin"
            and all(receipt.get(key) == begin.get(key) for key in
                    ("attempt_id", "entrypoint", "identity", "image_shutdown_id"))
            and receipt.get("entrypoint") in {"control", "lifespan"}
            and receipt.get("before_verified") is True
            and type(receipt.get("stage_exit_code")) is int and receipt["stage_exit_code"] == 0,
            "shutdown_not_verified")
    identity = receipt.get("identity")
    image = receipt.get("image_capture")
    require(isinstance(identity, dict) and identity.get("git_commit") == build
            and isinstance(image, dict) and isinstance(receipt.get("image_shutdown_id"), str)
            and bool(receipt["image_shutdown_id"])
            and image.get("shutdown_id") == receipt["image_shutdown_id"] == manifest.get("image_shutdown_id"),
            "shutdown_image_binding")
    require(image.get("writes_drained") is True and image.get("worker_alive") is False
            and image.get("integrity_unresolved") is False
            and all(type(image.get(key)) is int and image[key] == 0 for key in
                    ("unfinished_tasks", "failure_count", "retry_error_count", "pending_recovery",
                     "pending_output_publication_count")), "shutdown_image_not_drained")


def _origin(value: Any) -> PureWindowsPath | PurePosixPath:
    require(isinstance(value, str) and bool(value) and "\x00" not in value, "invalid_manifest_path")
    origin = PureWindowsPath(value) if PureWindowsPath(value).drive else PurePosixPath(value)
    require(origin.is_absolute() and ".." not in origin.parts, "invalid_manifest_path")
    return origin


def verify_closed_image_ledger(root: Path, *, manifest_sha256: str, shutdown_receipt: Path,
                               shutdown_sha256: str, build_commit: str, max_image_bytes: int,
                               prepare_legacy: bool = False) -> dict[str, Any]:
    require(trace_digest(manifest_sha256) and isinstance(build_commit, str)
            and re.fullmatch("[0-9a-f]{40}", build_commit) and trace_integer(max_image_bytes),
            "invalid_image_verification_request")
    root = root.absolute()
    reject_links(root)
    require(root.is_dir(), "image_root_not_directory")
    final = root / SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
    reject_links(final)
    initial_final = _stamp(final)
    manifest, digest = _read(final, 65536)
    require(digest == manifest_sha256 and manifest.get("enabled") is True
            and manifest.get("mode") in {"all", "event", "interval"}
            and trace_digest(manifest.get("sha256")) and trace_integer(manifest.get("row_count"), 0),
            "image_final_pin_or_format")
    origin = _origin(manifest["fact_path"])
    capture_origin = _origin(manifest["capture_root"])
    native = os.path.normcase(str(origin.parent)) == os.path.normcase(str(root.resolve()))
    require(not prepare_legacy or native, "image_prepare_requires_native_root")
    if native:
        assert_runtime_cold()
    with _SealedFiles() as leases:
        leases.protect(final)
        require(_stamp(final) == initial_final, "image_final_changed")
        shutdown_receipt = shutdown_receipt.absolute()
        require(re.fullmatch(r"[0-9a-f]{32}\.final\.json", shutdown_receipt.name), "shutdown_receipt_attempt")
        begin = shutdown_receipt.with_name(shutdown_receipt.name.replace(".final.json", ".begin.json"))
        for proof in (shutdown_receipt, begin):
            for item in (proof, proof.with_name(proof.name + ".sha256")):
                reject_links(item)
                leases.protect(item)
        _closed_receipt(shutdown_receipt, shutdown_sha256, build_commit, manifest)
        catalog = root / _CATALOG
        history = closed_history(catalog if "segments" in manifest else root / SPOT_IMAGE_FACT_FILENAME)
        if history is not None:
            require(not prepare_legacy and history.manifest == manifest and history.final_digest == digest,
                    "image_segmented_final_mismatch")
            total = sum(part['stamp'][2] for part in history.parts)
            require(total <= max_image_bytes, "image_total_byte_budget")
            leases.protect(catalog)
            for part_path in history.physical_paths:
                reject_links(part_path)
                leases.protect(part_path)
            history.confirm()
            for _ in history.rows():
                pass
            rows, files = history.count, len(history.parts)
            status = "VERIFIED_CLOSED_IMAGE_LEDGER"
        else:
            require("segments" not in manifest and origin.name == SPOT_IMAGE_FACT_FILENAME,
                    "image_legacy_final_binding")
            ledger = root / SPOT_IMAGE_FACT_FILENAME
            reject_links(ledger)
            leases.protect(ledger)
            stamp = _stamp(ledger)
            total = stamp[2]
            require(0 < total <= max_image_bytes, "image_total_byte_budget")
            capture_root = Path(str(capture_origin)) if native else root
            receipt = SpotImageManifestSnapshot(ledger, capture_root, manifest["mode"],
                                                manifest["row_count"], manifest["sha256"], stamp[:4])
            if prepare_legacy:
                reject_links(capture_root)
                require(capture_root.is_dir(), "image_capture_root_missing")
                assert_runtime_cold()
                part = prepare_legacy_image_parts(root, capture_root, receipt)
                parts, pending = _load(root, capture_root)
                require(parts == [part] and pending is None, "image_prepared_catalog_mismatch")
                status = "PREPARED_REQUIRES_NEW_RUNTIME_CLOSEOUT"
            else:
                part = _ordered_part(ledger, receipt)
                if part is None:
                    with _validation_ids() as seen:
                        part = _inspect(ledger, receipt.row_count, receipt.sha256, seen)
                status = "VERIFIED_CLOSED_IMAGE_LEDGER"
            require(part.stamp == stamp and _stamp(ledger) == stamp, "image_legacy_changed")
            rows, files = part.rows, 1
        require(_stamp(final) == initial_final, "image_final_changed")
        if native:
            assert_runtime_cold()
    return {"status": status, "image_rows": rows, "image_files": files, "image_bytes": total,
            "final_sha256": digest, "native_root": native, "jpeg_validation": "NOT_EVALUATED",
            "release_gate": "HOLD"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--shutdown-receipt", type=Path, required=True)
    parser.add_argument("--shutdown-sha256", required=True)
    parser.add_argument("--build-commit", required=True)
    parser.add_argument("--max-image-bytes", type=int, required=True)
    parser.add_argument("--prepare-legacy", action="store_true",
                        help="Explicitly create a catalog on verified native cold storage")
    args = parser.parse_args()
    try:
        result = verify_closed_image_ledger(**vars(args))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "HOLD", "error": str(exc), "release_gate": "HOLD"}), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
