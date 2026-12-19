"""Exact source replay and disposable index regression tests."""
from contextlib import closing
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from backend.FacilityData import spot_image_index as index, spot_image_segments as segments
from backend.FacilityData.spot_image_fact import SPOT_IMAGE_FACT_COLUMNS
from scripts import spot_image_index_maintenance as maintenance
from scripts import test_spot_image_archive as archive_tests


class ImageIndexTests(unittest.TestCase):
    setUp = archive_tests.ImageArchiveTests.setUp
    capture = archive_tests.ImageArchiveTests.capture
    approve = archive_tests.ImageArchiveTests.approve
    archive = archive_tests.ImageArchiveTests.archive

    def build(self, name=None, *, allow_live=False, **kwargs):
        return maintenance.build_index_part(self.root, self.photos, name or self.part.name,
                       maintenance.IndexLimits(16*1024**2, 0, 8*1024**2,allow_live), **kwargs)

    def pointer(self, part=None):
        return self.root / index.INDEX_DIRECTORY / (part or self.part).name / 'current.json'

    def database(self, part=None):
        pointer = self.pointer(part)
        return pointer.parent / json.loads(pointer.read_bytes())['bundle'] / 'index.sqlite'

    def lookup(self, part, key):
        with closing(index.ImageIndexLookup(self.root,self.binding)) as reader:
            return reader.lookup(part,self.root/part.name,key)

    def test_sealed_exact_replay_skips_whole_csv_and_preserves_output(self):
        self.assertEqual(self.build()['status'], 'BUILT')
        self.assertEqual(self.build()['status'], 'VERIFIED_EXISTING')
        expected = next(segments._rows(self.root/self.part.name))
        self.assertEqual(self.lookup(self.part,self.capture_ids[1]), expected)
        observations = []
        with segments.image_segment_session(self.root,self.photos) as session:
            with patch.object(segments,'_rows',side_effect=AssertionError('unexpected scan')):
                fact = session.write_capture(**self.capture(1),on_output=lambda *args: observations.append(args))
            self.assertEqual(list(fact.values()), expected)
            self.assertEqual(session.writer.written_count, 0)
            session.write_capture(**self.capture(3))
        self.assertEqual(observations[-1][0:2], ('image_fact','ALREADY_COMMITTED'))
        self.assertEqual(observations[-1][3],self.part.stamp[:4])
        self.assertEqual(sum(p.rows for p in segments.closed_image_parts(self.root)),4)

    def test_missing_and_corrupt_database_fall_back_to_real_row(self):
        self.assertIsNone(self.lookup(self.part,self.capture_ids[1]))
        self.build()
        db = self.database()
        with db.open('r+b') as stream:
            stream.write(b'corrupt index')
        self.assertIsNone(self.lookup(self.part,self.capture_ids[1]))
        with segments.image_segment_session(self.root,self.photos) as session:
            session.write_capture(**self.capture(1))
            self.assertEqual(session.writer.written_count,0)
        self.assertEqual(self.build()['status'],'BUILT')
        self.assertIsNotNone(self.lookup(self.part,self.capture_ids[1]))
        self.assertIsNone(self.lookup(self.part,self.capture_ids[0]))

    def change_index(self, sql, params=()):
        db = self.database()
        with closing(sqlite3.connect(db)) as connection:
            connection.execute(sql,params)
            connection.commit()
        receipt_path = db.parent/'receipt.json'
        receipt = json.loads(receipt_path.read_bytes())
        receipt['database_sha256'] = hashlib.sha256(db.read_bytes()).hexdigest()
        receipt['database_bytes'] = db.stat().st_size
        receipt_path.write_bytes(segments._encoded(receipt))
        pointer = self.pointer()
        marker = json.loads(pointer.read_bytes())
        marker['receipt_sha256'] = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
        pointer.write_bytes(segments._encoded(marker))

    def test_wrong_offset_and_incorrect_negative_are_never_authoritative(self):
        self.build()
        for query in ('UPDATE captures SET offset=1','DELETE FROM captures'):
            self.change_index(query)
            self.assertIsNone(self.lookup(self.part,self.capture_ids[1]))
            with segments.image_segment_session(self.root,self.photos) as session:
                session.write_capture(**self.capture(1))
                self.assertEqual(session.writer.written_count,0)
            self.build(rebuild=True)

    def test_generation_wrong_id_conflict_and_source_mutation(self):
        self.build()
        self.change_index("UPDATE identity SET generation='other'")
        self.assertIsNone(self.lookup(self.part,self.capture_ids[1]))
        self.build(rebuild=True)
        with self.assertRaisesRegex(RuntimeError,'conflicts with stored fact'):
            with segments.image_segment_session(self.root,self.photos) as session:
                values = self.capture(1)
                values['source_url'] = 'http://127.0.0.1/conflict'
                session.write_capture(**values)
        source = self.root/self.part.name
        with source.open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaisesRegex(RuntimeError,'changed segment'):
            self.lookup(self.part,self.capture_ids[1])

    def test_interrupted_publication_keeps_previous_pointer_and_rejects_last(self):
        self.build()
        before = self.pointer().read_bytes()
        with patch.object(maintenance.os,'replace',side_effect=OSError('publication failure')):
            with self.assertRaisesRegex(OSError,'publication failure'):
                self.build(rebuild=True)
        self.assertEqual(self.pointer().read_bytes(),before)
        self.assertIsNotNone(self.lookup(self.part,self.capture_ids[1]))
        for name in (self.parts[-1].name,'../outside'):
            with self.assertRaisesRegex(ValueError,'active, last, empty or unknown part'):
                self.build(name)
        self.assertEqual(self.build(self.parts[0].name)['status'],'BUILT')

    def test_current_pointer_rebuild_during_owner_replay(self):
        self.build()
        with segments.image_segment_session(self.root,self.photos) as session:
            session.write_capture(**self.capture(1))
            with self.assertRaisesRegex(ValueError,'live capture index build disabled'):
                self.build(rebuild=True)
            self.assertEqual(self.build(rebuild=True,allow_live=True)['status'],'BUILT')
            # The old pinned reader is invalidated; the exact original row
            # is still found via the sequential path before any new append.
            session.write_capture(**self.capture(1))
            with patch.object(segments,'_rows',side_effect=AssertionError('unexpected scan')):
                session.write_capture(**self.capture(1))
            self.assertEqual(session.writer.written_count,0)

    def test_disk_reserve_and_interrupted_owner_refuse_publication(self):
        with self.assertRaisesRegex(ValueError,'insufficient disk reserve'):
            maintenance.build_index_part(self.root,self.photos,self.part.name,
                                         maintenance.IndexLimits(16*1024**2,2**63,8*1024**2))
        self.assertFalse(self.pointer().exists())
        with self.assertRaisesRegex(RuntimeError,'synthetic interruption'):
            with segments.image_segment_session(self.root,self.photos):
                raise RuntimeError('synthetic interruption')
        with self.assertRaisesRegex(ValueError,'interrupted capture owner'):
            self.build()
        self.assertFalse(self.pointer().exists())

    def test_offline_build_aborts_if_capture_owner_starts(self):
        def inject(database,path,part,identity,limits,check_owner):
            with segments.image_segment_session(self.root,self.photos) as session:
                with self.assertRaisesRegex(ValueError,'capture started during index build') as raised:
                    check_owner()
                session.write_capture(**self.capture(3))
            raise raised.exception
        with patch.object(maintenance,'_populate',side_effect=inject):
            with self.assertRaisesRegex(ValueError,'capture started during index build'):
                self.build()
        self.assertFalse(self.pointer().exists())
        self.part.check(self.root)
        self.assertEqual(sum(p.rows for p in segments.closed_image_parts(self.root)),4)

    @unittest.skipUnless(os.name == 'nt', 'native archive retirement is Windows-specific')
    def test_native_and_archived_replay_and_bounded_materialization(self):
        self.build()
        self.approve()
        self.archive()
        from scripts.spot_image_archive_native import retire_part
        with patch.dict(os.environ,{'SFL_IMAGE_ARCHIVE_ZSTD':str(self.zstd)}):
            retire_part(self.root,self.photos,self.part.name,self.zstd,
                        approval='synthetic-QA-only',limits=self.limits)
            self.assertFalse((self.root/self.part.name).exists())
            self.assertEqual(self.build(rebuild=True)['status'],'BUILT')
            with segments.image_segment_session(self.root,self.photos) as session:
                with patch.object(segments,'_rows',side_effect=AssertionError('unexpected scan')):
                    session.write_capture(**self.capture(1))
                    restored = session._archive_cache._path
                    session.write_capture(**self.capture(1))
                    self.assertEqual(session._archive_cache._path,restored)
                    self.assertTrue(restored.exists())
            self.assertFalse(restored.exists())

    def test_multiline_unicode_offsets_and_duplicate_refusal(self):
        source = self.root/'synthetic.csv'
        expected = []
        for n in range(3):
            key = f'spotimg_20261215T080000000000Z_{n:032x}'
            row = [key,'한글, "문구"\r\nsecond line'] + ['']*(len(SPOT_IMAGE_FACT_COLUMNS)-2)
            expected.append(row)
        def write(rows):
            with source.open('w',encoding='utf-8-sig',newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(SPOT_IMAGE_FACT_COLUMNS)
                writer.writerows(rows)
            return segments.ImagePart(source.name,segments._stamp(source),len(rows),
                                      hashlib.sha256(source.read_bytes()).hexdigest(),rows[0][0],rows[-1][0])
        part = write(expected)
        db = self.root/'synthetic.sqlite'
        limits = maintenance.IndexLimits(16*1024**2,0,8*1024**2)
        maintenance._populate(db,source,part,'generation',limits)
        with closing(sqlite3.connect(db)) as connection:
            for row in expected:
                extent = connection.execute('SELECT ordinal,offset,length FROM captures WHERE capture_id=?',
                                            (row[0],)).fetchone()
                self.assertEqual(index._read_record(source,*extent,row[0],part),row)
        duplicate = write([expected[0],expected[0],expected[2]])
        with self.assertRaises(sqlite3.IntegrityError):
            maintenance._populate(self.root/'duplicate.sqlite',source,duplicate,'generation',limits)

    def test_recent_incremental_and_full_selection(self):
        observed = {}
        limits = maintenance.IndexLimits(16*1024**2,0,8*1024**2)
        scan = lambda recent: maintenance.maintain_once(self.root,self.photos,limits,observed,recent)
        self.assertEqual(scan(1)['part'],self.part.name)
        self.assertEqual(scan(1)['status'],'NO_ELIGIBLE_CHANGE')
        with self.database().open('r+b') as stream:
            stream.write(b'broken')
        self.assertEqual(scan(1)['status'],'BUILT')
        self.assertEqual(scan(1)['status'],'NO_ELIGIBLE_CHANGE')
        self.assertEqual(scan(8)['status'],'NO_ELIGIBLE_CHANGE')
        self.assertEqual(scan(None)['part'],self.parts[0].name)
        self.assertEqual(scan(None)['status'],'NO_ELIGIBLE_CHANGE')


if __name__ == '__main__':
    unittest.main()
