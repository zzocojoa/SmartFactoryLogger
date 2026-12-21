"""Native retention receipt transitions using only temporary synthetic captures."""
import io
import hashlib
import json
import os
import sqlite3
import subprocess
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from backend.FacilityData import spot_image_fact as image, spot_image_retention as retention
from backend.FacilityData.spot_image_history import closed_history
from backend.FacilityData import spot_image_segments as segments
from scripts.validate_spot_image_files import audit_image_files


@unittest.skipUnless(os.name == "nt", "Retention uses the Windows protected delete handle")
class ImageRetentionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.photos = self.root / "spot_images"
        self.photos.mkdir()
        self.database = self.root / retention.RETENTION_FILENAME
        buffer = io.BytesIO()
        Image.new("RGB", (16, 16), "blue").save(buffer, "JPEG")
        self.jpeg = buffer.getvalue()
        self.writer = image.SpotImageCaptureWriter(self.root, self.photos, retention_days=0)
        self.facts = [self.writer.write_capture(**self.capture(i)) for i in range(4)]
        self.paths = [self.root / row['spot_image_path'] for row in self.facts]
        stale = time.time() - 10 * 86400
        for path in self.paths[:3]:
            os.utime(path, (stale, stale))
        self.finalize(self.writer.manifest_snapshot("all"))

    def capture(self, index):
        return dict(image_bytes=self.jpeg, captured_at=1797580800.0, source="upstream",
                    source_url="http://127.0.0.1/fixture", image_age_ms=0., link_checked_at=None,
                    observation_snapshot=None, capture_id=f"spotimg_20261218T080000000000Z_{index:032x}")

    def finalize(self, snapshot, summary=None):
        manifest = image.build_spot_image_fact_manifest(log_path=self.root, capture_root=self.photos, enabled=True,
                   mode="all", fact_filename=snapshot.fact_path.name, health=None,
                   runtime_stats={"fact_manifest_state_ready": True, "fact_row_count": snapshot.row_count,
                                  "fact_sha256": snapshot.sha256})
        manifest["image_shutdown_id"] = "test-retention-shutdown"
        if summary is not None:
            manifest["segments"] = summary
        (self.root / image.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME).write_text(json.dumps(manifest), encoding="utf8")

    def review(self, ordinary, protected=()):
        policy = {self.facts[i]['spot_image_capture_id']: 'ordinary' for i in ordinary}
        policy.update({self.facts[i]['spot_image_capture_id']: 'protected' for i in protected})
        return retention.review_closed_captures(self.root, self.photos, policy, reviewer="synthetic-QA")

    def expire(self, index, guard=None):
        return retention.expire_reviewed_capture(self.root, self.photos, self.paths[index],
            cutoff_ns=time.time_ns() - 7 * 86400 * 10**9, retention_days=7, generation=3, guard=guard)

    def assess(self, index):
        reader = retention.RetentionReader(self.database)
        try:
            record = retention.CaptureRecord.from_fact(self.facts[index], self.root, self.photos)
            path = self.paths[index]
            return reader.assess(retention.retention_scope(self.root, self.photos), record,
                                 present=path.exists(), verified_bytes=path.is_file() and path.read_bytes() == self.jpeg)
        finally:
            reader.close()

    def audit(self, label):
        output = Path(self.enterContext(tempfile.TemporaryDirectory())) / label
        result = audit_image_files(self.root/image.SPOT_IMAGE_FACT_FILENAME, self.photos, output)
        rows = [json.loads(line) for line in (output/'image-checks.jsonl').read_text(encoding='utf8').splitlines()]
        return result, rows

    def test_reviewed_expiry_protected_fresh_and_unclassified(self):
        old_fact = self.writer.fact_path.read_bytes()
        self.assertFalse(self.expire(0))
        self.assertEqual(self.review((0, 3), (1,)), 3)
        self.assertEqual(self.review((0, 3), (1,)), 3)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM decisions').fetchone()[0],3)
        self.assertTrue(self.expire(0))
        self.assertFalse(self.expire(1))
        self.assertFalse(self.expire(2))
        self.assertFalse(self.expire(3))
        result, rows = self.audit('expired')
        self.assertEqual(result['status'], 'PASS', result)
        self.assertEqual(result['availability_counts'], {'AVAILABLE':3,'EXPIRED':1,'MISSING':0,'UNCERTAIN':0})
        self.assertEqual(rows[0]['retention_receipt']['generation'], 3)
        self.assertEqual(rows[0]['retention_receipt']['retention_days'], 7)
        self.assertEqual(rows[0]['retention_receipt']['identity'][2], len(self.jpeg))
        self.assertEqual(self.writer.fact_path.read_bytes(), old_fact)

    def test_expiry_uses_exact_windows_tick_and_preserves_boundary(self):
        # The same Windows clock tick rounds 56 ns into the future via float seconds.
        tick = 1_797_800_000_000_000_200
        cutoff = tick - 7 * 86400 * 10**9
        self.assertGreater(int((tick / 10**9 - 7 * 86400) * 10**9), cutoff)
        for path, stamp in zip(self.paths[:3], (cutoff - 100, cutoff, cutoff + 100)):
            os.utime(path, ns=(stamp, stamp))
            self.assertEqual(path.stat().st_mtime_ns, stamp)
        with patch.object(image.time, 'time_ns', return_value=tick - 100):
            self.review((0, 1, 2))
        self.writer.retention_days = 7
        self.writer.last_cleanup_at = 0
        with patch.object(image.time, 'time_ns', return_value=tick), patch.object(
                image.time, 'perf_counter', return_value=0.0):
            self.writer._cleanup_retention(tick / 10**9)
        self.assertFalse(self.paths[0].exists())
        self.assertTrue(self.paths[1].exists())
        self.assertTrue(self.paths[2].exists())
        self.assertEqual(self.assess(0).status, 'EXPIRED')

    def test_live_owner_without_review_does_not_traverse_image_tree(self):
        self.writer.retention_days = 7
        self.writer.last_cleanup_at = 0
        self.writer.retention_guard = lambda generation: nullcontext(True)
        with patch.object(image.os, 'scandir', side_effect=AssertionError('unreviewed tree traversed')):
            self.writer._cleanup_retention(time.time())
        self.assertIsNone(self.writer._retention_scan)
        self.assertTrue(all(path.is_file() for path in self.paths))

    def test_review_command_records_only_explicit_classification(self):
        from scripts.review_spot_image_retention import main
        document = self.root/'review.json'
        capture = self.facts[0]['spot_image_capture_id']
        document.write_text(json.dumps({'reviewer':'synthetic-QA','classifications':{capture:'ordinary'}}),encoding='utf8')
        args = ['review_spot_image_retention','--log-root',str(self.root),'--capture-root',str(self.photos),'--review',str(document)]
        with patch.object(sys,'argv',args):
            self.assertEqual(main(),0)
        self.assertTrue(all(path.is_file() for path in self.paths))
        document.write_text('{"reviewer":"synthetic-QA","classifications":{'+json.dumps(capture)+':"ordinary",'+json.dumps(capture)+':"protected"}}',encoding='utf8')
        with patch.object(sys,'argv',args):
            self.assertEqual(main(),1)
        self.assertTrue(self.expire(0))
        self.assertFalse(self.expire(1))

    def test_interruption_before_and_after_disposition(self):
        self.review((0, 1))
        with patch.object(retention.MetadataFile, 'delete_on_close', side_effect=OSError('injected disposition failure')):
            with self.assertRaises(OSError):
                self.expire(0)
        self.assertTrue(self.paths[0].exists())
        self.assertEqual(self.assess(0).status, 'AVAILABLE')
        self.paths[0].unlink()
        self.assertEqual(self.assess(0).status, 'UNCERTAIN')
        original = retention._event
        def fail_completion(db, scope, record, operation, kind, when, details):
            if kind == 'DELETE_COMPLETE':
                raise OSError('after deletion, before receipt commit')
            return original(db, scope, record, operation, kind, when, details)
        with patch.object(retention, '_event', side_effect=fail_completion):
            with self.assertRaises(OSError):
                self.expire(1)
        self.assertFalse(self.paths[1].exists())
        self.assertEqual(self.assess(1).status, 'UNCERTAIN')
        result, rows = self.audit('pending')
        self.assertEqual(result['availability_counts']['UNCERTAIN'], 2)
        self.assertEqual(result['status'], 'FAIL')

    def test_review_change_guard_and_wrong_bytes_never_remove_file(self):
        self.review((0, 1, 2))
        self.review((), (0,))
        self.assertFalse(self.expire(0))
        self.assertFalse(self.expire(1, guard=lambda: nullcontext(False)))
        before = self.paths[2].stat()
        body = bytearray(self.jpeg); body[-2] ^= 1
        self.paths[2].write_bytes(body)
        os.utime(self.paths[2], ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertFalse(self.expire(2))
        self.assertTrue(all(path.is_file() for path in self.paths))
        self.assertEqual(self.assess(2).status, 'UNCERTAIN')

    def test_protection_between_intent_and_disposition_is_respected(self):
        self.review((0,))
        original = retention._transaction
        committed = False

        @contextmanager
        def protect_after_intent(db):
            nonlocal committed
            with original(db):
                yield
            if not committed:
                committed = True
                retention.protect_reviewed_capture(self.root, self.photos, self.paths[0].stem,
                                                     reviewer='synthetic-quality-review')

        with patch.object(retention, '_transaction', side_effect=protect_after_intent):
            self.assertFalse(self.expire(0))
        self.assertTrue(committed and self.paths[0].is_file())
        self.assertEqual(self.assess(0).status,'AVAILABLE')
        self.assertEqual(self.assess(0).transition,'DELETE_INTENT')

    def test_replay_then_manual_deletion_is_not_expired(self):
        old_fact = self.writer.fact_path.read_bytes()
        self.review((0,))
        self.assertTrue(self.expire(0))
        restored = self.writer.write_capture(**self.capture(0))
        self.assertEqual(restored, self.facts[0])
        self.assertEqual(self.assess(0).restoration, 'RECREATED')
        self.assertEqual(self.writer.fact_path.read_bytes(), old_fact)
        self.assertTrue(self.paths[0].is_file())
        self.paths[0].unlink()
        self.assertEqual(self.assess(0).status, 'MISSING')
        result, _ = self.audit('manual')
        self.assertEqual(result['availability_counts']['MISSING'], 1)
        self.assertEqual(result['availability_counts']['EXPIRED'], 0)
        with self.assertRaisesRegex(RuntimeError, 'conflicts'):
            self.writer.write_capture(**{**self.capture(0), 'image_bytes':self.jpeg + b'x'})
        self.assertFalse(self.paths[0].exists())

    def test_observed_external_recreation_invalidates_old_expiry(self):
        self.review((0,))
        self.assertTrue(self.expire(0))
        self.paths[0].write_bytes(self.jpeg)
        self.assertEqual(self.assess(0).restoration, 'UNCONFIRMED')
        self.assertEqual(self.writer.write_capture(**self.capture(0)), self.facts[0])
        self.assertEqual(self.assess(0).restoration, 'RECREATED')
        self.paths[0].unlink()
        self.assertEqual(self.assess(0).status, 'MISSING')

    def test_replay_does_not_replace_file_created_after_intent(self):
        self.review((0,))
        self.assertTrue(self.expire(0))
        before = self.writer.fact_path.read_bytes()
        original = retention.MetadataFile.rename_to
        def concurrent_create(owner, destination):
            destination.write_bytes(b'concurrent unexpected image')
            return original(owner, destination)
        with patch.object(retention.MetadataFile, 'rename_to', concurrent_create):
            with self.assertRaises(OSError):
                self.writer.write_capture(**self.capture(0))
        self.assertEqual(self.paths[0].read_bytes(), b'concurrent unexpected image')
        self.assertEqual(self.assess(0).status, 'UNCERTAIN')
        self.assertEqual(self.writer.fact_path.read_bytes(), before)

    def test_restoration_retry_uses_only_exact_pending_payload(self):
        self.review((0, 1))
        self.assertTrue(self.expire(0))
        self.assertTrue(self.expire(1))
        pending = self.paths[0].with_name(f'.{self.paths[0].stem}.restore.pending')
        pending.write_bytes(self.jpeg)
        self.assertEqual(self.writer.write_capture(**self.capture(0)),self.facts[0])
        self.assertFalse(pending.exists())
        self.assertEqual(self.assess(0).restoration,'RECREATED')
        partial = self.paths[1].with_name(f'.{self.paths[1].stem}.restore.pending')
        partial.write_bytes(b'partially written JPEG')
        with self.assertRaises(retention.RetentionRestorationUncertain):
            self.writer.write_capture(**self.capture(1))
        self.assertTrue(self.writer.probe_manual_recovery_required())
        self.assertEqual(partial.read_bytes(),b'partially written JPEG')
        self.assertFalse(self.paths[1].exists())
        self.assertEqual(self.assess(1).status,'UNCERTAIN')

    def test_changed_pending_bytes_cannot_be_published_or_removed(self):
        self.review((0,))
        self.assertTrue(self.expire(0))
        original_open = retention.MetadataFile.open
        corrupted = bytearray(self.jpeg); corrupted[-2] ^= 1
        def change_pending(owner):
            before = owner.path.stat()
            owner.path.write_bytes(corrupted)
            os.utime(owner.path,ns=(before.st_atime_ns,before.st_mtime_ns))
            return original_open(owner)
        with patch.object(retention.MetadataFile,'open',change_pending):
            with self.assertRaises(retention.RetentionRestorationUncertain):
                self.writer.write_capture(**self.capture(0))
        pending = self.paths[0].with_name(f'.{self.paths[0].stem}.restore.pending')
        self.assertEqual(pending.read_bytes(), bytes(corrupted))
        self.assertFalse(self.paths[0].exists())
        self.assertEqual(self.assess(0).status, 'UNCERTAIN')

    def test_junction_escape_cannot_delete_reviewed_capture(self):
        self.review((0,))
        day = self.paths[0].parent
        outside = self.root / 'outside'
        day.rename(outside)
        result = subprocess.run(['cmd.exe','/d','/c','mklink','/J',str(day),str(outside)],
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode('mbcs', errors='replace'))
        try:
            with self.assertRaises(ValueError):
                self.expire(0)
            self.assertEqual((outside/self.paths[0].name).read_bytes(), self.jpeg)
        finally:
            day.rmdir()

    def test_hardlink_and_receipt_tampering(self):
        self.review((0, 1))
        alias = self.root / 'outside.jpg'
        os.link(self.paths[0], alias)
        self.assertFalse(self.expire(0))
        self.assertTrue(alias.is_file() and self.paths[0].is_file())
        self.assertTrue(self.expire(1))
        self.assertEqual(self.assess(1).status, 'EXPIRED')
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE events SET details='{}' WHERE kind='DELETE_COMPLETE'")
        self.assertEqual(self.assess(1).status, 'UNCERTAIN')

    def test_named_stream_is_preserved(self):
        self.review((0,))
        with open(str(self.paths[0]) + ':operator-note', 'wb') as stream:
            stream.write(b'operator annotation')
        stale = time.time() - 10 * 86400
        os.utime(self.paths[0], (stale, stale))
        self.assertFalse(self.expire(0))
        self.assertTrue(self.paths[0].is_file())

    def test_segmented_closed_review_and_expiry_across_parts(self):
        segments.prepare_legacy_image_parts(self.root,self.photos,self.writer.manifest_snapshot('all'))
        with patch.object(segments, '_utc_storage_day', return_value='2026-12-19'):
            writer = segments.QueuedImageWriter(self.root,self.photos)
            writer.write_capture(**self.capture(4))
            writer.finish(writer.manifest_snapshot('all'), clean=True)
        self.finalize(writer.receipt,writer.metadata(writer.receipt.row_count)['segments'])
        history = closed_history(self.root/image.SPOT_IMAGE_FACT_FILENAME)
        self.assertEqual(history.count, 5)
        self.review((0,))
        self.assertTrue(self.expire(0))
        result, _ = self.audit('segmented')
        self.assertEqual(result['status'],'PASS', result)
        self.assertEqual(result['availability_counts']['EXPIRED'],1)
        self.assertEqual(result['fact_row_count'],5)
        self.assertEqual(result['checked_file_count'],4)
        # A relocated closed copy retains the original destination identity.
        copied_root = Path(self.enterContext(tempfile.TemporaryDirectory()))/'copy'
        shutil.copytree(self.root,copied_root)
        copied = closed_history(copied_root/segments._CATALOG)
        audit_root = copied_root.parent/'audit'
        summary = audit_image_files(copied.catalog,copied_root/'spot_images',audit_root)
        self.assertEqual(summary['status'],'PASS', summary)
        def pin(path):
            return {'bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        pins = {path.name:pin(path) for path in (*copied.paths, copied.catalog, copied_root/retention.RETENTION_FILENAME)}
        expected = {path.relative_to(copied_root).as_posix():pin(path) for path in (copied_root/'spot_images').rglob('*.jpg')}
        field = Path(__file__).resolve().parents[2]/'scripts'/'field-v1028'
        with patch.object(sys,'path',[str(field),*sys.path]):
            import field_closed_data_qa as qa
            import field_csv_inputs as inputs
        validator = field.parent/'validate_spot_image_files.py'
        proof = qa.verify_image_outputs(audit_root, expected, copied.digest, history=copied,
                                       fact_pins=pins, source_sha256=pin(validator)['sha256'])
        self.assertEqual(proof['summary']['availability_counts']['EXPIRED'],1)
        source = copied_root/'Factory_Integrated_Log_v2_20261218_080000.csv'
        source.write_text('sample_seq\n1\n',encoding='utf8')
        metadata = source.with_suffix('.metadata.json')
        metadata.write_text(json.dumps({'schema_metadata':{'v1_csv_enabled':False},
                                        'spot_image_fact_manifest':copied.manifest}),encoding='utf8')
        observation = copied_root/'spot_observation_fact.csv'
        observation.write_text('sample\n',encoding='utf8')
        final = copied_root/image.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
        roles = {'v2':source.name,'metadata':metadata.name,'observation':observation.name,
                 'image_final':final.name,'image_catalog':copied.catalog.name,
                 'image_retention':retention.RETENTION_FILENAME,
                 **{f'image_part_{n:08d}':path.name for n,path in enumerate(copied.paths)}}
        pinned = {name:pin(copied_root/name) for name in roles.values()}
        csv_tool = field.parent/'validate_csv_v2_shadow.py'
        bound = inputs.CsvInputs(copied_root,copied_root.parent/'consumer-work',roles,pinned,csv_tool,
                                executable_sha256=pin(csv_tool)['sha256'])
        with bound:
            self.assertEqual(bound.paths['image_retention'],copied_root/retention.RETENTION_FILENAME)
            locked = audit_image_files(bound.image_fact_path,copied_root/'spot_images',copied_root.parent/'locked-audit')
            self.assertEqual(locked['availability_counts'],summary['availability_counts'])
            bound.recheck()
        self.assertEqual(bound.receipt['input_binding_status'],'PASS')
        pins.pop(retention.RETENTION_FILENAME)
        with self.assertRaisesRegex(ValueError,'unbound-image-retention-input'):
            qa.verify_image_outputs(audit_root,expected,copied.digest,history=copied,
                                    fact_pins=pins,source_sha256=pin(validator)['sha256'])


if __name__ == '__main__':
    unittest.main()
