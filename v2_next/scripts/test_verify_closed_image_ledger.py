import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from backend.FacilityData import spot_image_fact as facts, spot_image_segments as segments
from backend.FacilityData.shutdown_evidence import ShutdownEvidenceAttempt
from scripts import verify_closed_image_ledger as audit


BUILD = "8aaa2ef0b6be21babcac2b7685ff934e866b93bb"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def closed_fixture(root, snapshot, *, drained=True, code=0):
    sid = "synthetic-image-shutdown"
    manifest = facts.build_spot_image_fact_manifest(
        log_path=root, capture_root=snapshot.capture_root, enabled=True, mode="all",
        fact_filename=snapshot.fact_path.name,
        runtime_stats={"fact_manifest_state_ready": True, "fact_row_count": snapshot.row_count,
                       "fact_sha256": snapshot.sha256})
    manifest["image_shutdown_id"] = sid
    if snapshot.part_count:
        manifest["segments"] = {"file": "spot_image_fact.parts.json", "sha256": snapshot.catalog_sha256,
                                "count": snapshot.part_count, "total_rows": snapshot.total_rows}
    final = root / facts.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
    final.write_text(json.dumps(manifest), encoding="utf-8")
    image = {"shutdown_id": sid, "worker_alive": not drained, "writes_drained": drained,
             "integrity_unresolved": not drained, "unfinished_tasks": 0, "failure_count": 0,
             "retry_error_count": 0, "pending_recovery": 0, "pending_output_publication_count": 0}
    attempt = ShutdownEvidenceAttempt(root / "shutdown_evidence", entrypoint="control",
                                      identity={"git_commit": BUILD}, image=image)
    assert attempt.begin(), attempt.status()
    assert attempt.finish(image=image, stages={}, stage_exit_code=code), attempt.status()
    receipt = attempt.root / (attempt.attempt_id + ".final.json")
    return dict(manifest_sha256=sha(final), shutdown_receipt=receipt, shutdown_sha256=sha(receipt),
                build_commit=BUILD, max_image_bytes=8589934592)


class ClosedImageLedgerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "native"
        self.root.mkdir()
        self.photos = self.root / "spot_images"
        self.photos.mkdir()
        self.path = self.root / facts.SPOT_IMAGE_FACT_FILENAME
        jpeg = io.BytesIO()
        Image.new("RGB", (24, 24), (12, 34, 56)).save(jpeg, format="JPEG")
        self.jpeg = jpeg.getvalue()
        self.writer = facts.SpotImageCaptureWriter(self.root, self.photos, retention_days=0)
        self.writer.write_capture(**self.capture(1))
        self.snapshot = self.writer.manifest_snapshot("all")
        self.options = closed_fixture(self.root, self.snapshot)
        self.cold = self.enterContext(patch.object(audit, "assert_runtime_cold"))

    def capture(self, n):
        return dict(capture_id=f"spotimg_20261215T080000000000Z_{n:032x}",
                    captured_at=2000000000.0+n, image_bytes=self.jpeg, source_url="http://127.0.0.1/qa.jpg",
                    source="upstream", image_age_ms=0, link_checked_at=2000000000.0+n,
                    observation_snapshot={"spot_service_instance_id": "test", "spot_poll_seq": n,
                                          "spot_last_poll_completed_at": "2033-05-18T03:33:20Z"})

    def verify(self, **kwargs):
        return audit.verify_closed_image_ledger(self.root, **{**self.options, **kwargs})

    def test_legacy_in_place_with_no_catalog_or_lock_creation(self):
        original = self.path.read_bytes()
        result = self.verify()
        self.assertEqual((result["status"], result["image_rows"], result["image_files"]),
                         ("VERIFIED_CLOSED_IMAGE_LEDGER", 1, 1))
        self.assertEqual(result["jpeg_validation"], "NOT_EVALUATED")
        self.assertEqual(result["release_gate"], "HOLD")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse((self.root / "spot_image_fact.parts.lock").exists())
        self.assertFalse((self.root / "spot_image_fact.parts.json").exists())
        self.assertGreaterEqual(self.cold.call_count, 2)

    def test_direct_budget_pin_and_live_runtime_reject_before_preparation(self):
        for changed, reason in [({"max_image_bytes": self.path.stat().st_size - 1}, "image_total_byte_budget"),
                                ({"manifest_sha256": "0"*64}, "image_final_pin_or_format"),
                                ({"shutdown_sha256": "0"*64}, "shutdown_receipt_pin_mismatch"),
                                ({"build_commit": "0"*40}, "shutdown_image_binding")]:
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, reason):
                self.verify(prepare_legacy=True, **changed)
        self.cold.side_effect=ValueError("image_runtime_not_cold")
        with self.assertRaisesRegex(ValueError, "image_runtime_not_cold"):
            self.verify(prepare_legacy=True)
        self.assertFalse((self.root / "spot_image_fact.parts.lock").exists())

    def test_failed_or_undrained_shutdown_receipt_rejected(self):
        for drained, code, reason in [(False,0,"shutdown_image_not_drained"), (True,2,"shutdown_not_verified")]:
            with self.subTest(drained=drained, code=code):
                options=closed_fixture(self.root,self.snapshot,drained=drained,code=code)
                with self.assertRaisesRegex(ValueError,reason):
                    audit.verify_closed_image_ledger(self.root,prepare_legacy=True,**options)
        self.assertFalse((self.root / "spot_image_fact.parts.json").exists())

    def test_native_preparation_then_new_segment_and_closed_verification(self):
        original=self.path.read_bytes()
        result=self.verify(prepare_legacy=True)
        self.assertEqual(result["status"], "PREPARED_REQUIRES_NEW_RUNTIME_CLOSEOUT")
        self.assertTrue(segments.prepared_image_ledger(self.root))
        with self.assertRaises(ValueError):
            self.verify()  # legacy final receipt must not prove a segmented closeout
        with patch.object(segments,"STARTUP_SEGMENT_BYTES",1):
            writer=segments.QueuedImageWriter(self.root,self.photos,retention_days=0)
            writer.write_capture(**self.capture(2))
            writer.finish(writer.manifest_snapshot("all"),clean=True)
        self.assertIsNotNone(writer.receipt)
        self.options=closed_fixture(self.root,writer.receipt)
        result=self.verify()
        self.assertEqual((result["image_rows"],result["image_files"]),(2,2))
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(len(list(self.photos.rglob("*.jpg"))),2)
        part=self.root/"spot_image_fact.part-00000001.csv"
        content=part.read_bytes();part.write_bytes(content[:-2]+b"X\n")
        with self.assertRaises((ValueError,RuntimeError)):
            self.verify()

    def test_relocated_evidence_can_be_verified_but_not_adopted(self):
        copied=self.root.parent/"relocated";copied.mkdir()
        shutil.copyfile(self.path,copied/self.path.name)
        final=facts.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
        shutil.copyfile(self.root/final,copied/final)
        result=audit.verify_closed_image_ledger(copied,**self.options)
        self.assertFalse(result["native_root"])
        self.cold.assert_not_called()
        with self.assertRaisesRegex(ValueError,"image_prepare_requires_native_root"):
            audit.verify_closed_image_ledger(copied,prepare_legacy=True,**self.options)

    def test_cli_reads_relocated_evidence_and_reports_hold_on_budget_failure(self):
        copied=self.root.parent/"cli-copy";copied.mkdir()
        for name in (self.path.name,facts.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME):
            shutil.copyfile(self.root/name,copied/name)
        arguments=[sys.executable,"-B","-X","utf8","-m","scripts.verify_closed_image_ledger",
                   "--root",str(copied),"--manifest-sha256",self.options["manifest_sha256"],
                   "--shutdown-receipt",str(self.options["shutdown_receipt"]),
                   "--shutdown-sha256",self.options["shutdown_sha256"],"--build-commit",BUILD]
        cwd=Path(__file__).resolve().parents[1]
        valid=subprocess.run(arguments+["--max-image-bytes",str(self.path.stat().st_size)],cwd=cwd,
                             capture_output=True,text=True,encoding="utf-8",timeout=30)
        self.assertEqual(valid.returncode,0,valid.stderr)
        self.assertEqual(json.loads(valid.stdout.splitlines()[-1])["status"],"VERIFIED_CLOSED_IMAGE_LEDGER")
        rejected=subprocess.run(arguments+["--max-image-bytes","1"],cwd=cwd,
                                capture_output=True,text=True,encoding="utf-8",timeout=30)
        self.assertEqual(rejected.returncode,1)
        self.assertEqual(json.loads(rejected.stderr.splitlines()[-1])["error"],"image_total_byte_budget")


class RuntimeColdGuardTests(unittest.TestCase):
    def test_running_application_and_listener_refuse_native_preparation(self):
        import psutil
        with patch.object(psutil,"process_iter",return_value=[SimpleNamespace(info={"name":"SmartFactoryBackend.exe"})]):
            with self.assertRaisesRegex(ValueError,"image_runtime_not_cold"):
                audit.assert_runtime_cold()
        with patch.object(psutil,"process_iter",return_value=[]), patch.object(psutil,"net_connections",return_value=[
            SimpleNamespace(status=psutil.CONN_LISTEN,laddr=SimpleNamespace(port=8000))]):
            with self.assertRaisesRegex(ValueError,"image_runtime_listener_active"):
                audit.assert_runtime_cold()
        with patch.object(psutil,"process_iter",return_value=[]), patch.object(psutil,"net_connections",return_value=[]):
            audit.assert_runtime_cold()


if __name__ == "__main__":
    unittest.main()
