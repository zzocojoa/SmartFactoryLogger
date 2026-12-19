"""Archive protocol tests using the real segmented writer and synthetic captures."""
import io
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys
import time
import unittest
from unittest.mock import patch

from PIL import Image

from backend.FacilityData import spot_image_fact as image, spot_image_segments as segments
from backend.FacilityData.spot_image_history import closed_history
from backend.FacilityData.spot_image_retention import review_closed_captures, protect_reviewed_capture
from scripts import spot_image_archive as archive


class ImageArchiveTests(unittest.TestCase):
    def setUp(self):
        zstd = os.environ.get('SFL_TEST_ZSTD') or shutil.which('zstd')
        self.assertIsNotNone(zstd, 'test requires the real zstd executable')
        self.zstd = Path(zstd)
        self.limits = archive.ArchiveLimits(0, 16 * 1024**2, 0)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.photos = self.root / 'spot_images'
        self.base = self.root / image.SPOT_IMAGE_FACT_FILENAME
        self.enterContext(patch.object(segments, 'STARTUP_SEGMENT_BYTES', 1))
        self.capture_ids = []
        for n in range(3):
            writer = segments.QueuedImageWriter(self.root, self.photos)
            fact = writer.write_capture(**self.capture(n))
            self.capture_ids.append(fact['spot_image_capture_id'])
            writer.finish(writer.manifest_snapshot('all'), clean=True)
            self.receipt = writer.receipt
        self.parts = segments.closed_image_parts(self.root)
        self.part = self.parts[1]
        manifest = image.build_spot_image_fact_manifest(
            log_path=self.root, capture_root=self.photos, enabled=True, mode='all',
            fact_filename=self.receipt.fact_path.name, health=None,
            runtime_stats={'fact_manifest_state_ready': True, 'fact_row_count': self.receipt.row_count,
                           'fact_sha256': self.receipt.sha256})
        manifest.update(image_shutdown_id='synthetic-closeout', segments=writer.metadata(self.receipt.row_count)['segments'])
        self.final = self.root / image.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
        with segments.confirmed_catalog(self.receipt):
            self.final.write_text(json.dumps(manifest), encoding='utf8')
        self.history = closed_history(self.base)
        self.binding = segments._binding(self.root, self.photos)
        self.bundle = self.root / archive.ARCHIVE_DIRECTORY / self.part.name

    def capture(self, n):
        buf = io.BytesIO()
        Image.new('RGB', (8, 8), (2, 3, 4)).save(buf, format='JPEG')
        return dict(image_bytes=buf.getvalue(), captured_at=1797321600.0+n,
                    capture_id=f'spotimg_20261215T080000000000Z_{n:032x}',
                    source_url='http://127.0.0.1/mock.jpg', source='upstream', image_age_ms=None,
                    link_checked_at=None, observation_snapshot=None)

    def approve(self):
        review_closed_captures(self.root, self.photos, {self.capture_ids[1]: 'ordinary'}, reviewer='synthetic-QA')

    def archive(self, name=None, limits=None):
        return archive.archive_part(self.root, self.photos, name or self.part.name, self.zstd, limits or self.limits)

    def test_real_compression_restore_idempotence_and_existing_history(self):
        self.approve()
        source = self.root / self.part.name
        original = source.read_bytes()
        old_catalog, old_final = self.history.catalog.read_bytes(), self.final.read_bytes()
        receipt, created = self.archive()
        self.assertTrue(created)
        self.assertEqual(self.archive(), (receipt, False))
        destination = Path(self.enterContext(tempfile.TemporaryDirectory())) / self.part.name
        archive.restore_part(self.bundle, destination, self.part, self.binding, self.zstd, self.limits)
        self.assertEqual(destination.read_bytes(), original)
        self.assertEqual(list(segments._rows(destination)), list(segments._rows(source)))
        self.assertEqual((self.history.catalog.read_bytes(), self.final.read_bytes()), (old_catalog, old_final))
        self.assertEqual(len(list(self.history.rows())), 3)
        self.assertEqual(source.read_bytes(), original)
        with self.assertRaises(ValueError):
            archive.restore_part(self.bundle, destination, self.part, self.binding, self.zstd, self.limits)

    def test_unreviewed_protected_active_legacy_and_young_parts_refused(self):
        with self.assertRaisesRegex(ValueError, 'quality review'):
            self.archive()
        self.approve()
        with self.assertRaisesRegex(ValueError, 'retry interval'):
            self.archive(limits=archive.ArchiveLimits(86400, 16*1024**2, 0))
        for name in (self.parts[0].name, self.parts[-1].name, '..\\outside.csv'):
            with self.assertRaisesRegex(ValueError, 'active, legacy, or unknown'):
                self.archive(name)
        protect_reviewed_capture(self.root, self.photos, self.capture_ids[1], reviewer='synthetic-QA')
        with self.assertRaisesRegex(ValueError, 'unreviewed or protected'):
            self.archive()
        self.assertFalse(self.bundle.exists())

    def test_disk_full_and_publication_failure_preserve_source(self):
        self.approve()
        with self.assertRaisesRegex(ValueError, 'insufficient disk reserve'):
            self.archive(limits=archive.ArchiveLimits(0, 16*1024**2, 2**63))
        with patch.object(Path, 'rename', side_effect=OSError('simulated publication failure')):
            with self.assertRaisesRegex(OSError, 'simulated publication failure'):
                self.archive()
        self.assertFalse(self.bundle.exists())
        self.assertEqual(len(list(self.history.rows())), 3)
        self.assertTrue(self.archive()[1])

    def test_bad_bundle_and_receipt_cannot_restore_or_replace_source(self):
        self.approve()
        self.archive()
        compressed = self.bundle / 'part.csv.zst'
        compressed.write_bytes(compressed.read_bytes()[:-1])
        destination = Path(self.enterContext(tempfile.TemporaryDirectory())) / self.part.name
        with self.assertRaises(ValueError):
            archive.restore_part(self.bundle, destination, self.part, self.binding, self.zstd, self.limits)
        self.assertFalse(destination.exists())
        with self.assertRaises(ValueError):
            self.archive()
        self.assertEqual(len(list(self.history.rows())), 3)

    def test_live_owner_replays_sealed_capture_without_duplicate_during_archive(self):
        self.approve()
        with segments.image_segment_session(self.root, self.photos) as session:
            receipt, created = self.archive()
            self.assertTrue(created)
            session.write_capture(**self.capture(1))
            self.assertEqual(session.writer.written_count, 0)
            session.write_capture(**self.capture(3))
        self.assertEqual(sum(part.rows for part in segments.closed_image_parts(self.root)), 4)
        self.assertEqual(archive.verify_bundle(self.bundle, self.part, self.binding, self.zstd, self.limits), receipt)

    def test_automatic_scan_reconsiders_review_but_not_already_verified_copy(self):
        observed = {}
        def scan():
            return archive.maintain_once(self.root, self.photos, self.zstd, self.limits, observed)
        self.assertEqual(scan()['status'], 'REVIEW_HOLD')
        self.assertEqual(scan()['status'], 'NO_ELIGIBLE_CHANGE')
        self.approve()
        self.assertEqual(scan()['status'], 'COPIED')
        self.assertEqual(scan()['status'], 'NO_ELIGIBLE_CHANGE')
        self.assertTrue((self.root / self.part.name).exists())

    def test_interrupted_capture_catalog_is_not_a_live_archive_source(self):
        self.approve()
        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
            with segments.image_segment_session(self.root, self.photos):
                raise RuntimeError('interrupted')
        with self.assertRaisesRegex(ValueError, 'interrupted capture owner'):
            self.archive()
        self.assertFalse(self.bundle.exists())

    def test_real_worker_interruption_and_competing_worker_preserve_source(self):
        import psutil

        self.approve()
        code = """import json,sys;from pathlib import Path
sys.path[:0]=json.loads(sys.argv[1])
from scripts.spot_image_archive import archive_part, ArchiveLimits
archive_part(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4],Path(sys.argv[5]),ArchiveLimits(0,1,0))
"""
        process = subprocess.Popen([sys.executable,'-I','-B','-c',code,json.dumps(sys.path),str(self.root),
                                    str(self.photos),self.part.name,str(self.zstd)],
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        archive_root = self.root / archive.ARCHIVE_DIRECTORY
        children = []
        try:
            deadline = time.monotonic()+10
            while time.monotonic() < deadline and not list(archive_root.glob('.staged-*')):
                self.assertIsNone(process.poll())
                time.sleep(.03)
            self.assertTrue(list(archive_root.glob('.staged-*')))
            while time.monotonic() < deadline and not children:
                self.assertIsNone(process.poll())
                children = psutil.Process(process.pid).children(recursive=True)
                if not children:
                    time.sleep(.03)
            self.assertTrue(children, 'real compression worker was not started')
            with self.assertRaises(OSError):
                self.archive()
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)
            _, alive = psutil.wait_procs(children, timeout=5)
            for child in alive:
                child.terminate()
            psutil.wait_procs(alive, timeout=5)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(len(list(self.history.rows())), 3)
        self.assertTrue(self.archive()[1])

    def test_archived_audit_copy_preserves_logical_rows_and_legacy_export(self):
        from scripts.spot_image_archive_view import create_archive_view
        from scripts.validate_spot_image_files import audit_image_files
        from scripts.validate_csv_v2_shadow import validate_spot_image_fact_manifest

        self.approve()
        self.archive()
        output = Path(self.enterContext(tempfile.TemporaryDirectory()))
        view = output / 'archived-copy'
        create_archive_view(self.root, view, {self.part.name}, self.zstd, self.limits)
        self.assertFalse((view / self.part.name).exists())
        self.assertTrue((self.root / self.part.name).exists())
        shutil.copytree(self.photos, view / self.photos.name)
        with patch.dict(os.environ, {'SFL_IMAGE_ARCHIVE_ZSTD': str(self.zstd)}):
            history = closed_history(view / self.base.name)
            self.assertEqual(list(history.rows()), list(self.history.rows()))
            self.assertEqual(history.digest, self.history.digest)
            result = audit_image_files(view / self.base.name, view / self.photos.name, output / 'audit')
            self.assertEqual(result['status'], 'PASS', result['issue_counts'])
            self.assertEqual(result['fact_row_count'], 3)
            meta = view / 'synthetic.metadata.json'
            errors, summary = validate_spot_image_fact_manifest({}, meta, view / self.base.name, view / self.final.name)
            self.assertFalse(errors, errors)
            self.assertEqual(summary['spot_image_fact_actual_row_count'], '3')
            legacy = output / self.base.name
            self.assertEqual(segments.export_legacy_image_facts(view, legacy), 3)
            self.assertEqual(list(segments._rows(legacy)), list(self.history.rows()))
            with self.assertRaises(RuntimeError):
                with segments.image_segment_session(view, view / self.photos.name):
                    pass
            compressed = view / archive.ARCHIVE_DIRECTORY / self.part.name / 'part.csv.zst'
            compressed.write_bytes(compressed.read_bytes()[:-1])
            with self.assertRaises(ValueError):
                closed_history(view / self.base.name)

    @unittest.skipUnless(os.name == 'nt', 'native retirement needs Windows handle disposition')
    def test_authorized_synthetic_retirement_keeps_historical_replay_identity(self):
        from scripts.spot_image_archive_native import retire_part

        self.approve()
        self.archive()
        before_rows = list(self.history.rows())
        before_catalog = self.history.catalog.read_bytes()
        with patch.dict(os.environ, {'SFL_IMAGE_ARCHIVE_ZSTD': str(self.zstd)}):
            retired = retire_part(self.root, self.photos, self.part.name, self.zstd,
                                  approval='synthetic test only', limits=self.limits)
            self.assertFalse((self.root / self.part.name).exists())
            self.assertTrue(retired.retirement[0].exists())
            self.assertEqual(self.history.catalog.read_bytes(), before_catalog)
            history = closed_history(self.base)
            self.assertEqual(list(history.rows()), before_rows)
            outputs = []
            with segments.image_segment_session(self.root, self.photos) as session:
                fact = session.write_capture(**self.capture(1), on_output=lambda *args: outputs.append(args))
                self.assertEqual(fact['spot_image_capture_id'], self.capture_ids[1])
                self.assertEqual(session.writer.written_count, 0)
                self.assertEqual(outputs[-1][0:2], ('image_fact', 'ALREADY_COMMITTED'))
                self.assertEqual(outputs[-1][3], self.part.stamp[:4])
                session.write_capture(**self.capture(3))
            self.assertEqual(sum(part.rows for part in segments.closed_image_parts(self.root)), 4)
            out = Path(self.enterContext(tempfile.TemporaryDirectory())) / self.base.name
            self.assertEqual(segments.export_legacy_image_facts(self.root, out), 4)
            self.assertEqual(list(segments._rows(out))[:3], before_rows)

    @unittest.skipUnless(os.name == 'nt', 'native retirement needs Windows handle disposition')
    def test_interrupted_retirement_requires_explicit_reconciliation(self):
        from scripts import spot_image_archive_native as native

        self.approve()
        self.archive()
        source = self.root / self.part.name
        with patch.dict(os.environ, {'SFL_IMAGE_ARCHIVE_ZSTD': str(self.zstd)}):
            options = dict(approval='synthetic recovery test', limits=self.limits)
            with patch.object(native.MetadataFile, 'delete_on_close', side_effect=OSError('before disposition')):
                with self.assertRaisesRegex(OSError, 'before disposition'):
                    native.retire_part(self.root, self.photos, self.part.name, self.zstd, **options)
            self.assertTrue(source.exists())
            with self.assertRaises(ValueError):
                segments.closed_image_parts(self.root)
            with self.assertRaises(ValueError):
                native.recover_retirement(self.root, self.photos, self.part.name, self.zstd,
                                          approval='another approval', limits=self.limits)
            self.assertEqual(native.recover_retirement(self.root, self.photos, self.part.name, self.zstd, **options),
                             'SOURCE_PRESERVED')
            self.assertTrue(source.exists())
            publish = native._publish_marker
            def interrupt_after_disposition(path, body, *, expected=None):
                if expected is not None:
                    raise OSError('after disposition')
                return publish(path, body, expected=expected)
            with patch.object(native, '_publish_marker', side_effect=interrupt_after_disposition):
                with self.assertRaisesRegex(OSError, 'after disposition'):
                    native.retire_part(self.root, self.photos, self.part.name, self.zstd, **options)
            self.assertFalse(source.exists())
            with self.assertRaises(ValueError):
                closed_history(self.base)
            self.assertEqual(native.recover_retirement(self.root, self.photos, self.part.name, self.zstd, **options),
                             'ARCHIVE_CONFIRMED')
            self.assertEqual(len(list(closed_history(self.base).rows())), 3)

    @unittest.skipUnless(os.name == 'nt', 'field input locks and native retirement require Windows')
    def test_field_consumers_bind_archived_physical_inputs_and_logical_history(self):
        from scripts.spot_image_archive_native import retire_part
        from scripts import validate_spot_image_files as validator
        from scripts.persistence_generation_audit import _segmented_image_status

        self.approve()
        self.archive()
        field_scripts = Path(__file__).parent / 'field-v1028'
        self.enterContext(patch.object(sys, 'path', [str(field_scripts), *sys.path]))
        import field_csv_inputs as inputs
        import field_closed_data_qa as qa

        with patch.dict(os.environ, {'SFL_IMAGE_ARCHIVE_ZSTD': str(self.zstd)}):
            retire_part(self.root, self.photos, self.part.name, self.zstd,
                        approval='synthetic field pin test', limits=self.limits)
            root = Path(self.enterContext(tempfile.TemporaryDirectory()))
            copy = root / 'copy'
            shutil.copytree(self.root, copy)
            history = closed_history(copy / self.base.name)
            ref, = history.archives
            roles = dict(v2='Factory_Integrated_Log_v2_20261218_000000.csv',
                         metadata='Factory_Integrated_Log_v2_20261218_000000.metadata.json',
                         observation='spot_observation_fact.csv', image_catalog=history.catalog.name,
                         image_final=self.final.name, image_retention='spot_image_retention.sqlite',
                         image_part_00000000=history.parts[0]['name'], image_part_00000002=history.parts[2]['name'],
                         image_archive_00000001=ref.archive.relative_to(copy).as_posix(),
                         image_archive_receipt_00000001=ref.receipt.relative_to(copy).as_posix(),
                         image_archive_retirement_00000001=ref.retirement[0].relative_to(copy).as_posix())
            (copy / roles['v2']).write_text('sample_seq\n1\n')
            (copy / roles['observation']).write_text('key\nA\n')
            (copy / roles['metadata']).write_text(json.dumps(dict(schema_metadata={'v1_csv_enabled':False},
                                                                  spot_image_fact_manifest=history.manifest)))
            def file_fact(path):
                with path.open('rb') as stream:
                    return inputs.file_fact(stream)
            pins = {name: file_fact(copy / name) for name in roles.values()}
            fixture_exe = root / 'validator.exe'
            fixture_exe.write_bytes(b'field binding only')
            bound = inputs.CsvInputs(copy, root/'work', roles, pins, fixture_exe,
                                     executable_sha256=file_fact(fixture_exe)['sha256'])
            with bound:
                self.assertEqual(bound.image_history.digest, self.history.digest)
                self.assertEqual(bound.receipt['image_history_format'], 'segmented-v1-zstd')
                image_pins = {p.relative_to(copy).as_posix(): file_fact(p) for p in (copy/self.photos.name).rglob('*.jpg')}
                output = root / 'audit'
                summary = validator.audit_image_files(copy/self.base.name, copy/self.photos.name, output)
                self.assertEqual(summary['status'], 'PASS', summary['issue_counts'])
                self.assertEqual(summary['availability_counts']['AVAILABLE'], len(image_pins),
                                 (summary['availability_counts'], list(image_pins)))
                qa.verify_image_outputs(output, image_pins, history.digest, history=history, fact_pins=pins,
                                        source_sha256=hashlib.sha256(Path(validator.__file__).read_bytes()).hexdigest())
                bound.recheck()
            self.assertEqual(bound.receipt['input_binding_status'], 'PASS')
            # The source itself still uses its original manifest destination.
            native = closed_history(self.base)
            native_pins = {p: file_fact(p) for p in (native.catalog, self.final, *native.physical_paths)}
            self.assertEqual(_segmented_image_status(self.root, native.manifest, native_pins), 'VERIFIED')
            native_pins.pop(native.archives[0].receipt)
            self.assertEqual(_segmented_image_status(self.root, native.manifest, native_pins), 'INCOMPLETE')


if __name__ == '__main__':
    unittest.main()
