"""Checks for the isolated Windows trace-pack archive and catalog."""

from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from shutil import which
import os
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import persistence_trace_maintenance as maintenance
from scripts.persistence_trace_container import TraceContainerWriter


ZSTD = which('zstd.exe')


@unittest.skipUnless(os.name == 'nt' and ZSTD, 'Windows and Zstandard CLI required')
class TracePackMaintenanceTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix='sfl-trace-maintenance-')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.destination = self.root / 'archive'
        self.destination.mkdir()
        self.catalog = self.root / 'trace_catalog.sqlite'
        self.options = {'minimum_age_seconds': 0, 'bytes_per_second': 2**20, 'reserve_bytes': 0}
        self.zstd = Path(ZSTD)

    def pack(self, producer='csv'):
        writer = TraceContainerWriter(self.root / producer, producer, retain_open_handle=True)
        writer.append({'kind': 'synthetic_record', 'record': 1})
        self.assertTrue(writer.flush(force=True))
        self.addCleanup(writer._held_handle.close)
        return writer

    def archive(self, source):
        return maintenance.archive_trace_pack(source, self.destination, self.zstd, **self.options)

    def archive_session(self):
        clock = [0]
        writer = TraceContainerWriter(self.root / 'session', 'csv', clock=lambda: clock[0], roll_seconds=10,
                                      retain_open_handle=True)
        self.addCleanup(writer._release_held_handle)
        for number, stamp in enumerate((0, 1, 11, 12, 22, 23), 1):
            clock[0] = stamp
            self.assertEqual(writer.append({'kind': 'synthetic_record', 'record': number}), number)
            self.assertTrue(writer.flush(force=True))
        with self.assertRaisesRegex(ValueError, 'archive_session_requires_normal_close'):
            maintenance.capture_closed_trace_session(writer)
        self.assertTrue(writer.seal())
        session = maintenance.capture_closed_trace_session(writer)
        self.assertEqual([(x.first_sequence, x.last_sequence) for x in session.packs], [(1, 2), (3, 4), (5, 6)])
        for pack in session.packs:
            self.archive(Path(pack.source_path))
        return session

    def test_retry_and_rebuild_do_not_depend_on_original_or_prior_index(self):
        writer = self.pack()
        self.assertTrue(writer.seal())
        source, = writer.root.glob('*.tracepack')
        before = source.read_bytes()
        first, published = self.archive(source)
        self.assertTrue(published)
        self.assertEqual(self.archive(source), (first, False))
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(maintenance.rebuild_catalog(self.destination, self.catalog, self.zstd), 1)
        source.rename(source.with_suffix('.saved'))
        rebuilt = self.root / 'replacement.sqlite'
        self.assertEqual(maintenance.rebuild_catalog(self.destination, rebuilt, self.zstd), 1)
        with closing(sqlite3.connect(rebuilt)) as connection:
            row = connection.execute('SELECT source_path, first_sequence, last_sequence, source_sha256 FROM trace_pack').fetchone()
        self.assertEqual(row, (first.source_path, 1, 1, first.source_sha256))

    def test_active_file_retention_and_disk_reserve_prevent_publication(self):
        writer = self.pack()
        active, = writer.root.glob('*.open')
        with self.assertRaisesRegex(ValueError, 'archive_requires_sealed_pack'):
            self.archive(active)
        self.assertTrue(writer.seal())
        source, = writer.root.glob('*.tracepack')
        self.options['minimum_age_seconds'] = 86400
        with self.assertRaisesRegex(ValueError, 'archive_source_within_local_retention'):
            self.archive(source)
        self.options['minimum_age_seconds'] = 0
        with patch.object(maintenance, 'disk_usage', return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(OSError, 'archive_insufficient_space'):
                self.archive(source)
        self.assertTrue(source.is_file())
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_publication_failure_retries_without_touching_source(self):
        writer = self.pack()
        self.assertTrue(writer.seal())
        source, = writer.root.glob('*.tracepack')
        before = source.read_bytes()
        with patch.object(Path, 'rename', side_effect=PermissionError('injected publication failure')):
            with self.assertRaises(PermissionError):
                self.archive(source)
        self.assertEqual(list(self.destination.iterdir()), [])
        self.assertEqual(source.read_bytes(), before)
        self.assertTrue(self.archive(source)[1])

    def test_bad_archive_blocks_rebuild_without_forgetting_previous_rows(self):
        writer = self.pack()
        self.assertTrue(writer.seal())
        source, = writer.root.glob('*.tracepack')
        receipt, _ = self.archive(source)
        self.assertEqual(maintenance.rebuild_catalog(self.destination, self.catalog, self.zstd), 1)
        compressed = self.destination / source.name / 'tracepack.zst'
        compressed.write_bytes(compressed.read_bytes()[:-4])
        with self.assertRaises(ValueError):
            maintenance.rebuild_catalog(self.destination, self.catalog, self.zstd)
        with closing(sqlite3.connect(self.catalog)) as connection:
            row = connection.execute('SELECT source_sha256 FROM trace_pack').fetchone()
        self.assertEqual(row, (receipt.source_sha256,))
        self.assertTrue(source.is_file())

    def test_restore_verifies_original_bytes_and_refuses_to_overwrite(self):
        writer = self.pack()
        self.assertTrue(writer.seal())
        source, = writer.root.glob('*.tracepack')
        self.archive(source)
        bundle = self.destination / source.name
        restore_root = self.root / 'restored'
        restore_root.mkdir()
        restored = maintenance.restore_trace_pack(bundle, restore_root, self.zstd)
        self.assertEqual(restored.read_bytes(), source.read_bytes())
        self.assertEqual(maintenance.restore_trace_pack(bundle, restore_root, self.zstd), restored)
        restored.write_bytes(b'different file')
        with self.assertRaises(ValueError):
            maintenance.restore_trace_pack(bundle, restore_root, self.zstd)
        self.assertEqual(restored.read_bytes(), b'different file')
        self.assertEqual(list(restore_root.iterdir()), [restored])

    def test_restore_closed_session_preserves_cross_pack_order_and_is_idempotent(self):
        session = self.archive_session()
        originals = [Path(pack.source_path).read_bytes() for pack in session.packs]
        receipt = self.root / 'independent-closeout.json'
        maintenance.save_closed_session_receipt(session, receipt)
        maintenance.save_closed_session_receipt(session, receipt)
        other = replace(session, packs=(replace(session.packs[0], source_sha256='a' * 64), *session.packs[1:]))
        with self.assertRaisesRegex(ValueError, 'archive_session_receipt_conflict'):
            maintenance.save_closed_session_receipt(other, receipt)
        (self.root / 'session').rename(self.root / 'parked-originals')
        destination = self.root / 'whole-session'
        reopened = maintenance.read_closed_session_receipt(receipt)
        self.assertEqual(reopened, session)
        paths = maintenance.restore_trace_session(reopened, self.destination, destination, self.zstd)
        self.assertEqual([path.read_bytes() for path in paths], originals)
        self.assertEqual(maintenance.restore_trace_session(session, self.destination, destination, self.zstd), paths)
        extra = destination / 'unrelated.txt'
        extra.write_text('leave intact')
        with self.assertRaisesRegex(ValueError, 'archive_session_destination_differs'):
            maintenance.restore_trace_session(session, self.destination, destination, self.zstd)
        self.assertEqual(extra.read_text(), 'leave intact')

    def test_missing_duplicate_or_changed_packs_cannot_publish_partial_session(self):
        session = self.archive_session()
        first, middle, last = session.packs
        destination = self.root / 'whole-session'
        for packs, error in (
            ((first, last), 'archive_session_sequence_gap'),
            ((first, middle, middle, last), 'archive_session_duplicate_or_out_of_order'),
            ((first, middle), 'archive_session_missing_tail'),
            ((first, replace(middle, source_sha256='0' * 64), last), 'archive_session_receipt_mismatch'),
        ):
            with self.subTest(error=error):
                with self.assertRaisesRegex(ValueError, error):
                    maintenance.restore_trace_session(replace(session, packs=packs), self.destination, destination, self.zstd)
                self.assertFalse(destination.exists())
        bundle = self.destination / Path(middle.source_path).name
        saved = bundle.with_suffix('.held')
        bundle.rename(saved)
        with self.assertRaisesRegex(ValueError, 'archive_session_missing_pack'):
            maintenance.restore_trace_session(session, self.destination, destination, self.zstd)
        self.assertFalse(destination.exists())
        saved.rename(bundle)
        with patch.object(Path, 'rename', side_effect=PermissionError('injected complete-session publication failure')):
            with self.assertRaises(PermissionError):
                maintenance.restore_trace_session(session, self.destination, destination, self.zstd)
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.root.glob('.restore-session-*')), [])
        self.assertEqual(len(maintenance.restore_trace_session(session, self.destination, destination, self.zstd)), 3)

    def test_concurrent_session_restore_reuses_only_verified_winner(self):
        session = self.archive_session()
        destination = self.root / 'whole-session'
        gate = Barrier(2)
        original_rename = Path.rename

        def race(path, target):
            if target == destination:
                gate.wait(10)
            return original_rename(path, target)

        with patch.object(Path, 'rename', race), ThreadPoolExecutor(max_workers=2) as tasks:
            calls = [tasks.submit(maintenance.restore_trace_session, session, self.destination, destination, self.zstd)
                     for _ in range(2)]
            first, second = (job.result(timeout=20) for job in calls)
        self.assertEqual(first, second)
        self.assertEqual([path.read_bytes() for path in first], [Path(pack.source_path).read_bytes() for pack in session.packs])
