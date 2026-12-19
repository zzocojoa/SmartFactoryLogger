"""Cross-part image consumers on the same synthetic history and real file bytes."""
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from backend.FacilityData import spot_image_fact as image, spot_image_segments as segments
from backend.FacilityData.spot_image_history import closed_history
from backend.FacilityData.spot_image_linkage_fact import (
    _collect_matches, build_spot_image_linkage_report, validate_spot_image_linkage_outputs,
    write_spot_image_linkage_artifacts, write_spot_image_linkage_fact,
)
from scripts.infer_spot_image_linkage_for_csv import infer_spot_image_linkage_from_csv
from scripts.validate_csv_v2_shadow import validate_spot_image_fact_manifest, validate_spot_image_linkage_fact_manifest
from scripts.validate_spot_image_files import audit_image_files


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.reader(stream))


def write_rows(path, values):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        csv.writer(stream).writerows(values)


class ImageLedgerConsumerTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        # Model an original, canonical ledger destination before copying its evidence.
        self.root = Path(directory).resolve()
        self.single = self.root/'single'
        self.split = self.root/'split'
        self.single.mkdir(); self.split.mkdir()
        stream = io.BytesIO()
        Image.new('RGB', (18, 17), (22, 31, 78)).save(stream, format='JPEG')
        self.jpeg = stream.getvalue()
        old = image.SpotImageCaptureWriter(self.split, self.split/'spot_images', retention_days=0)
        old.write_capture(**self.capture(1))
        segments.prepare_legacy_image_parts(self.split, self.split/'spot_images', old.manifest_snapshot('all'))
        with patch.object(segments, '_utc_storage_day', return_value='2026-12-18') as clock:
            writer = segments.QueuedImageWriter(self.split, self.split/'spot_images')
            for n, day in ((3, '2026-12-18'), (2, '2026-12-19'), (4, '2026-12-20'), (1, '2026-12-21')):
                clock.return_value = day
                writer.write_capture(**self.capture(n))
            writer.finish(writer.manifest_snapshot('all'), clean=True)
        self.write_final(self.split, writer.receipt, writer.metadata(writer.receipt.row_count)['segments'])
        writer = image.SpotImageCaptureWriter(self.single, self.single/'spot_images', retention_days=0)
        for n in (1, 3, 2, 4, 1):
            writer.write_capture(**self.capture(n))
        self.write_final(self.single, writer.manifest_snapshot('all'))
        self.source = self.root/'source.csv'
        write_rows(self.source, [['sample_seq', 'timestamp_utc', 'spot_observation_key', 'spot_image_capture_id_nearest'],
                                *[[n, '2026-12-18T08:00:00Z', f'svc:{n}', self.capture(n)['capture_id']]
                                  for n in (1, 2, 4, 5)]])

    def capture(self, n):
        return dict(capture_id=f'spotimg_20261218T080000000000Z_{n:032x}', image_bytes=self.jpeg,
                    captured_at=1797580800.0+n, source='upstream', source_url='http://127.0.0.1/synthetic',
                    image_age_ms=0., link_checked_at=1797580800.0+n,
                    observation_snapshot={'spot_service_instance_id': 'svc', 'spot_poll_seq': 2 if n == 3 else n,
                                          'spot_last_poll_completed_at': '2026-12-18T08:00:00Z'})

    @staticmethod
    def write_final(folder, receipt, summary=None):
        manifest=image.build_spot_image_fact_manifest(log_path=folder, capture_root=folder/'spot_images', enabled=True,
            mode='all', fact_filename=receipt.fact_path.name, health=None,
            runtime_stats={'fact_manifest_state_ready': True, 'fact_row_count': receipt.row_count,
                           'fact_sha256': receipt.sha256})
        manifest['image_shutdown_id'] = 'synthetic-shutdown'
        if summary is not None:
            manifest['segments'] = summary
        (folder/image.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME).write_text(json.dumps(manifest), encoding='utf8')

    def catalog(self, folder):
        return folder/segments._CATALOG

    def final(self, folder):
        return folder/image.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME

    def copy_split(self, label):
        folder = self.root/label
        shutil.copytree(self.split, folder)
        return folder

    def repin_catalog(self, folder, mutate):
        data=json.loads(self.catalog(folder).read_text(encoding='utf8'))
        final=json.loads(self.final(folder).read_text(encoding='utf8'))
        mutate(data['body'], final)
        data['checksum']=hashlib.sha256(segments._encoded(data['body'])).hexdigest()
        self.catalog(folder).write_bytes(segments._encoded(data))
        final['segments']['sha256']=digest(self.catalog(folder))
        self.final(folder).write_text(json.dumps(final), encoding='utf8')

    def test_identical_values_global_row_numbers_linkage_and_image_audit(self):
        history=closed_history(self.catalog(self.split))
        self.assertEqual([part['rows'] for part in history.parts], [2, 1, 1])
        self.assertEqual(list(history.rows()), rows(self.single/image.SPOT_IMAGE_FACT_FILENAME)[1:])
        results=[]
        for label, folder in (('legacy', self.single), ('segmented', self.split)):
            path=folder/image.SPOT_IMAGE_FACT_FILENAME
            fact=self.root/f'{label}-link.csv'; report=self.root/f'{label}-report.json'
            inferred, generated=write_spot_image_linkage_artifacts(source_csv_path=self.source, spot_image_fact_path=path,
                                                 fact_output_path=fact, report_output_path=report)
            failures, summary=validate_spot_image_linkage_outputs(source_csv_path=self.source, spot_image_fact_path=path,
                                                   linkage_fact_path=fact, linkage_report_path=report)
            self.assertEqual(failures, [])
            manifest_errors, manifest_summary=validate_spot_image_fact_manifest({}, self.source.with_suffix('.metadata.json'),
                                                                 path, self.final(folder))
            self.assertEqual(manifest_errors, [])
            self.assertEqual(manifest_summary['spot_image_fact_actual_row_count'], '4')
            output=self.root/f'{label}-audit'
            audit=audit_image_files(path, folder/'spot_images', output)
            self.assertEqual((audit['status'], audit['fact_row_count'], audit['checked_file_count']), ('PASS', 4, 4))
            if label == 'segmented':
                self.assertEqual(generated['spot_image_fact']['sha256'], history.digest)
                checks=[json.loads(line) for line in (output/'image-checks.jsonl').read_text(encoding='utf8').splitlines()]
                self.assertEqual([row['logical_row'] for row in checks], [2,3,4,5])
            results.append(inferred)
        self.assertEqual(results[0], results[1])
        self.assertEqual([row['linkage_status'] for row in results[1]], ['matched', 'ambiguous', 'matched', 'no_image_fact'])
        self.assertEqual(results[1][2]['image_fact_row_number'], '5')
        self.assertEqual(results[1][1]['match_count'], '2')

    def test_wrong_counts_or_linkage_status_cannot_pass_rehashed_report(self):
        fact=self.root/'link.csv'; report=self.root/'report.json'
        inferred,_=write_spot_image_linkage_artifacts(source_csv_path=self.source, spot_image_fact_path=self.catalog(self.split),
                                           fact_output_path=fact, report_output_path=report)
        row=inferred[0]
        row.update(linkage_status='no_image_fact', unmatched_reason='no_matching_spot_image_fact', realtime_pointer_status='not_applicable')
        for key in tuple(row):
            if key.startswith('matched_') or key=='image_fact_row_number':
                row[key]=''
        write_spot_image_linkage_fact(fact, inferred)
        report.write_text(json.dumps(build_spot_image_linkage_report(source_csv_path=self.source,
                            spot_image_fact_path=self.catalog(self.split), linkage_fact_path=fact, facts=inferred)), encoding='utf8')
        failures,_=validate_spot_image_linkage_outputs(source_csv_path=self.source, spot_image_fact_path=self.catalog(self.split),
                                                linkage_fact_path=fact, linkage_report_path=report)
        self.assertTrue(any('linkage_status' in error for error in failures), failures)

    def test_bounded_match_index_counts_every_duplicate_and_ignores_unrequested_rows(self):
        source=[{'spot_observation_key':'svc:1'}]
        def generated():
            for n in range(100000):
                yield n+2, {'spot_image_linked_observation_key': 'svc:1' if n%2 else 'unused', 'spot_image_capture_id': str(n)}
        found,count=_collect_matches(source,generated())
        self.assertEqual((count, len(found), found['svc:1'].count, found['svc:1'].first), (100000,1,50000,None))

    def test_missing_part_compressed_pending_and_metadata_binding_fail_closed(self):
        for label in ('missing', 'compressed', 'pending', 'modified'):
            with self.subTest(label=label):
                folder=self.copy_split(label); middle=folder/segments._name(1)
                if label=='missing': middle.unlink()
                elif label=='compressed': middle.rename(middle.with_suffix('.csv.zst'))
                elif label=='pending': self.repin_catalog(folder, lambda body, final: body.update(pending=segments._name(2)))
                else: middle.write_bytes(middle.read_bytes().replace(b'upstream', b'UPSTREAM', 1))
                with self.assertRaises(ValueError):
                    audit_image_files(folder/image.SPOT_IMAGE_FACT_FILENAME, folder/'spot_images', self.root/f'{label}-out')
                errors,_=validate_spot_image_fact_manifest({},self.source.with_suffix('.metadata.json'),
                                                     folder/image.SPOT_IMAGE_FACT_FILENAME,self.final(folder))
                self.assertTrue(errors)
        wrong=json.loads(self.final(self.split).read_text(encoding='utf8'))
        wrong.pop('image_shutdown_id'); wrong['capture_root']=str(self.root/'other-camera')
        metadata={'spot_image_fact_manifest':wrong}
        sidecar=self.source.with_suffix('.metadata.json'); sidecar.write_text(json.dumps(metadata),encoding='utf8')
        errors,_=validate_spot_image_fact_manifest(metadata,sidecar,self.catalog(self.split),self.final(self.split))
        self.assertTrue(errors)
        with self.assertRaises(ValueError):
            infer_spot_image_linkage_from_csv(input_path=self.source,spot_image_fact_path=self.catalog(self.split),
                                             fact_output_path=self.root/'wrong.csv',report_output_path=self.root/'wrong.json')

    def test_rehashed_wrong_range_and_duplicate_middle_capture_detected(self):
        for label in ('range','duplicate'):
            with self.subTest(label=label):
                folder=self.copy_split(label)
                if label=='range':
                    self.repin_catalog(folder, lambda body, final: body['parts'][1].update(smallest=self.capture(1)['capture_id']))
                else:
                    last=folder/segments._name(2); previous=rows(folder/segments._name(1))
                    write_rows(last, previous)
                    def duplicate(body, final):
                        part=body['parts'][-1]
                        part.update(sha256=digest(last), smallest=previous[1][0], largest=previous[1][0])
                        part['stamp'][2]=last.stat().st_size
                        final['sha256']=part['sha256']
                    self.repin_catalog(folder,duplicate)
                result=audit_image_files(self.catalog(folder),folder/'spot_images',self.root/f'{label}-audit')
                self.assertEqual(result['status'],'FAIL')
                errors,_=validate_spot_image_fact_manifest({},self.source.with_suffix('.metadata.json'),
                                                         self.catalog(folder),self.final(folder))
                self.assertTrue(errors)

    @unittest.skipUnless(sys.platform == 'win32', 'native Windows field input lease')
    def test_captured_part_roles_bind_current_consumers_and_reject_old_tools(self):
        field=Path(__file__).resolve().parents[2]/'scripts'/'field-v1028'
        with patch.object(sys,'path',[str(field),*sys.path]):
            import field_csv_inputs as inputs
            import field_closed_data_qa as qa
        folder=self.copy_split('capture-copy')
        v2=folder/'Factory_Integrated_Log_v2_20261218_080000.csv'
        shutil.copy2(self.source,v2)
        meta=v2.with_suffix('.metadata.json')
        meta.write_text(json.dumps({'schema_metadata':{'v1_csv_enabled':False},
                                    'spot_image_fact_manifest':json.loads(self.final(folder).read_text(encoding='utf8'))}),encoding='utf8')
        observation=folder/'spot_observation_fact.csv'; observation.write_text('sample\n',encoding='utf8')
        roles={'v2':v2.name,'metadata':meta.name,'observation':observation.name,
               'image_final':self.final(folder).name,'image_catalog':self.catalog(folder).name,
               **{f'image_part_{n:08d}':segments._name(n) for n in range(3)}}
        expected={name:{'bytes':(folder/name).stat().st_size,'sha256':digest(folder/name)} for name in roles.values()}
        # Current source validator is pinned explicitly for the synthetic test.
        tool=Path(__file__).resolve().parents[2]/'scripts'/'validate_csv_v2_shadow.py'
        with self.assertRaisesRegex(ValueError,'requires-current-validator'):
            with inputs.CsvInputs(folder,self.root/'old-tool',roles,expected,tool): self.fail()
        bound=inputs.CsvInputs(folder,self.root/'current-tool',roles,expected,tool,executable_sha256=digest(tool))
        with bound:
            self.assertEqual(bound.image_fact_path,self.catalog(folder))
            self.assertIn(str(self.catalog(folder)),bound.command())
            err,summary=validate_spot_image_fact_manifest(json.loads(meta.read_text(encoding='utf8')),meta,
                                                          bound.image_fact_path,self.final(folder))
            self.assertEqual(err,[])
            out=self.root/'csv-output';out.mkdir()
            stdout=out/'stdout.log';stdout.write_text(''.join(f'{k}={v}\n' for k,v in summary.items()),encoding='utf8')
            receipt={'outputs':{'stdout.log':{'bytes':stdout.stat().st_size,'sha256':digest(stdout)}}}
            qa.verify_segmented_csv_output(out,receipt,bound.image_history)
            capture=folder/'spot_images'
            photos={p.relative_to(folder).as_posix():{'bytes':p.stat().st_size,'sha256':digest(p)} for p in capture.rglob('*.jpg')}
            audit=self.root/'current-images';audit_image_files(bound.image_fact_path,capture,audit)
            image_tool=tool.with_name('validate_spot_image_files.py')
            evidence=qa.verify_image_outputs(audit,photos,bound.image_history.digest,history=bound.image_history,
                                             fact_pins=expected,source_sha256=digest(image_tool))
            self.assertEqual(evidence['summary']['fact_row_count'],4)
            payload=json.loads((audit/'summary.json').read_text(encoding='utf8'))
            payload['fact_inputs'][0]['parts'].pop(1)
            (audit/'summary.json').write_text(json.dumps(payload),encoding='utf8')
            with self.assertRaisesRegex(ValueError,'image-summary-part-inventory'):
                qa.verify_image_outputs(audit,photos,bound.image_history.digest,history=bound.image_history,
                                        fact_pins=expected,source_sha256=digest(image_tool))
        self.assertEqual(bound.receipt['input_binding_status'],'PASS')
