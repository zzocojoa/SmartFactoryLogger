"""Contracts for the isolated V2 trace writer and its V1 restore path."""

from pathlib import Path
from dataclasses import replace
import errno
from hashlib import sha256
import json
import os
import stat
import subprocess
import sys
from threading import Event, Lock
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from backend.FacilityData import persistence_trace
from backend.FacilityData.persistence_trace import (
    PersistenceTraceWriter, TRACE_PENDING_BYTE_LIMIT, create_persistence_trace_writer,
)
from backend.FacilityData.persistence_validation import validate_csv_persistence_trace
from backend.FacilityData.image_output_evidence import ImageOutputPublisher
from backend.FacilityData.temperature_output_evidence import TemperatureOutputPublisher
from scripts import persistence_trace_container as container
from scripts.persistence_trace_recovery import (
    capture_acknowledged_prefix, discover_unsealed_sessions, read_durable_checkpoint,
    restore_acknowledged_prefix, restore_checkpointed_prefix,
)


class PersistenceTraceContainerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sfl-trace-container-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 0.0

    def make(self, stream='csv', **kwargs):
        return container.TraceContainerWriter(self.root / stream, stream, clock=lambda: self.now,
                                              config_generation=7, **kwargs)

    @staticmethod
    def commit(writer, record):
        assert writer.append(record) is not None
        assert writer.flush(force=True), writer.snapshot()

    def test_application_selection_defers_owner_io_and_seals_all_streams(self):
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'legacy-v1'}):
            self.assertIs(type(create_persistence_trace_writer(self.root/'legacy', 'csv', stream='csv')),
                          PersistenceTraceWriter)
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            for stream in ('csv', 'temperature', 'image'):
                root = self.root / stream / 'new-run'
                owner = create_persistence_trace_writer(root, stream, stream=stream)
                self.assertEqual(owner.snapshot()['trace_format'], 'container-v2')
                self.assertEqual(owner._coalesce_small_frames, stream == 'temperature')
                self.assertFalse(root.exists())
                self.assertEqual(owner.append({'kind': 'start'}), 1)
                self.assertFalse(root.exists(), 'producer append must not create files')
                self.assertTrue(owner.flush(force=True))
                self.assertTrue(owner.seal())
                self.assertTrue(owner.release_resources())
                self.assertEqual(list(root.glob('*.open')), [])
                self.assertFalse((root/'.container-owner').exists())
                final, = root.glob('*.tracepack')
                self.assertEqual([seq for seq, _ in container.iter_sealed_frames(final)], [1])

    def test_stopped_unsealed_owner_is_fenced_and_keeps_original_bytes(self):
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            root = self.root / 'run'
            writer = create_persistence_trace_writer(root, 'image', stream='image')
            self.commit(writer, {'kind': 'first'})
            active, = root.glob('*.open')
            content = active.read_bytes()
            self.assertFalse(writer.release_resources())
            self.assertTrue(writer.snapshot()['manual_recovery_required'])
            self.assertIsNone(writer._held_handle)
            self.assertFalse(writer.seal())
            self.assertIsNone(writer.append({'kind': 'after_stop'}))
            other = create_persistence_trace_writer(root, 'image', stream='image')
            self.assertEqual(other.append({'kind': 'new_owner'}), 1)
            self.assertFalse(other.flush(force=True))
            self.assertTrue(other.snapshot()['manual_recovery_required'])
            self.assertEqual(other.snapshot()['committed_segment_seq'], 0)
            self.assertEqual(active.read_bytes(), content)

    def test_missing_volume_keeps_the_original_pending_segment_for_retry(self):
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            writer = create_persistence_trace_writer(self.root/'missing', 'image', stream='image')
            self.assertEqual(writer.append({'kind': 'first'}), 1)
            with patch.object(Path, 'lstat', side_effect=FileNotFoundError):
                self.assertFalse(writer.flush(force=True))
            state = writer.snapshot()
            self.assertEqual(state['committed_segment_seq'], 0)
            self.assertEqual(state['pending_records'], 1)
            self.assertFalse(state['manual_recovery_required'])
            self.assertIsNotNone(state['next_retry_monotonic'])

    def test_reparse_parent_is_rejected_before_creating_owner(self):
        parent = self.root / 'blocked-parent'
        parent.mkdir()
        actual_lstat = Path.lstat

        def lstat(path, *args, **kwargs):
            if path == parent:
                return SimpleNamespace(st_mode=stat.S_IFDIR,
                                       st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return actual_lstat(path, *args, **kwargs)

        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            writer = create_persistence_trace_writer(parent/'new', 'image', stream='image')
            self.assertEqual(writer.append({'kind': 'first'}), 1)
            with patch.object(Path, 'lstat', lstat):
                self.assertFalse(writer.flush(force=True))
            self.assertTrue(writer.snapshot()['manual_recovery_required'])
            self.assertFalse(writer.root.exists())

    def test_interrupted_application_discovery_and_durable_checkpoint_recovery(self):
        # Kill the fixture process without running Python close/finally hooks.
        script = """
import os, sys
from pathlib import Path
from backend.FacilityData.persistence_trace import create_persistence_trace_writer
base = Path(sys.argv[1])
owners = []
for stream in ('csv', 'temperature', 'image'):
    parent = base if stream == 'csv' else base / stream
    writer = create_persistence_trace_writer(parent / 'interrupted', stream, stream=stream,
                                              application_scope=True)
    owners.append(writer)
    for seq in (1, 2):
        assert writer.append({'kind': 'event', 'seq': seq}) == seq
        assert writer.flush(force=True), writer.snapshot()
    # Complete bytes may be visible after the last independent confirmation.
    assert writer.append({'kind': 'event', 'seq': 3}) == 3
    writer._publish(writer._segments[0])
    assert writer.snapshot()['committed_segment_seq'] == 2
assert 'scripts.persistence_trace_recovery' not in sys.modules
os._exit(23)
"""
        base = self.root / '.sfl_trace'
        env = dict(os.environ, SFL_PERSISTENCE_TRACE_FORMAT='container-v2')
        process = subprocess.run([sys.executable, '-B', '-c', script, str(base)], env=env,
                                 cwd=Path(__file__).resolve().parents[2], timeout=30,
                                 capture_output=True, text=True)
        self.assertEqual(process.returncode, 23, process.stderr)
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            for stream in ('csv', 'temperature', 'image'):
                scope = base/'container-v2'/stream/'interrupted'
                source, = scope.glob('*.open')
                marker = scope/'.container-owner'
                before = source.read_bytes(), marker.read_bytes()
                receipt = read_durable_checkpoint(source)
                self.assertEqual(receipt.last_sequence, 2)
                restored = restore_checkpointed_prefix(source, self.root/('restored-'+stream))
                self.assertEqual(restored.last_sequence, 2)
                self.assertGreater(restored.retained_tail_bytes, 0)
                parent = base if stream == 'csv' else base/stream
                new = create_persistence_trace_writer(parent/'fresh', stream, stream=stream,
                                                     application_scope=True)
                self.commit(new, {'kind': 'fresh'})
                prior = new.snapshot()['previous_recovery']
                self.assertEqual((prior['status'], prior['unsealed_count']), ('UNRESOLVED', 1))
                self.assertEqual(prior['sessions'][0]['session'], str(scope))
                self.assertTrue(new.seal())
                self.assertEqual((source.read_bytes(), marker.read_bytes()), before)

    def test_torn_checkpoint_preserves_the_previous_slot_and_missing_owner_is_discovered(self):
        base = self.root/'.sfl_trace'
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            owner = create_persistence_trace_writer(base/'image'/'interrupted', 'image', stream='image',
                                                   application_scope=True)
            for seq in (1, 2, 3):
                self.commit(owner, {'kind': 'event', 'seq': seq})
            source, = owner.root.glob('*.open')
            marker = owner.root/'.container-owner'
            self.assertEqual(read_durable_checkpoint(source).last_sequence, 3)
            self.assertFalse(owner.release_resources())
            # Deliberately tear the newest slot in this isolated fixture.
            with marker.open('r+b') as handle:
                handle.seek(2 * container.CHECKPOINT_SLOT_STRIDE)
                byte = handle.read(1)
                handle.seek(-1, 1)
                handle.write(bytes([byte[0] ^ 1]))
            self.assertEqual(read_durable_checkpoint(source).last_sequence, 2)
            restored = restore_checkpointed_prefix(source, self.root/'torn-restored')
            self.assertEqual(restored.last_sequence, 2)
            self.assertGreater(restored.retained_tail_bytes, 0)
            marker.unlink()
            inventory = discover_unsealed_sessions(base, 'image', base/'unused')
            self.assertEqual(inventory['unsealed_count'], 1)
            self.assertFalse(inventory['sessions'][0]['owner_marker'])
            with self.assertRaises(FileNotFoundError):
                read_durable_checkpoint(source)

    def test_checkpoint_write_failure_preserves_last_confirmed_slot(self):
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            writer = create_persistence_trace_writer(self.root/'run', 'temperature', stream='temperature')
            self.commit(writer, {'kind': 'first'})
            original_write = container._write_all

            def torn_write(handle, body):
                if Path(handle.name).name == '.container-owner' and len(body) == container.CHECKPOINT_SLOT_BYTES:
                    handle.write(body[:len(body)//2])
                    raise OSError('injected partial checkpoint')
                return original_write(handle, body)

            self.assertEqual(writer.append({'kind': 'second'}), 2)
            with patch.object(container, '_write_all', torn_write):
                self.assertFalse(writer.flush(force=True))
            state = writer.snapshot()
            self.assertEqual(state['committed_segment_seq'], 1)
            self.assertEqual(state['recovery_checkpoint_sequence'], 1)
            self.assertEqual(state['pending_records'], 1)
            self.assertTrue(state['manual_recovery_required'])
            self.assertFalse(writer.seal())
            self.assertFalse(writer.release_resources())
            source, = writer.root.glob('*.open')
            self.assertEqual(read_durable_checkpoint(source).last_sequence, 1)
            restored = restore_checkpointed_prefix(source, self.root/'previous-checkpoint')
            self.assertEqual(restored.last_sequence, 1)
            self.assertGreater(restored.retained_tail_bytes, 0)

    def test_durable_checkpoint_rollover_and_first_receipt_failure(self):
        owner = self.make('image', roll_seconds=1, durable_receipts=True, retain_open_handle=True)
        self.commit(owner, {'kind': 'first'})
        self.now = 1
        self.commit(owner, {'kind': 'second'})
        active, = owner.root.glob('*.open')
        sealed, = owner.root.glob('*.tracepack')
        self.assertEqual(read_durable_checkpoint(active).last_sequence, 2)
        self.assertEqual([seq for seq, _ in container.iter_sealed_frames(sealed)], [1])
        self.now = 2
        self.assertEqual(owner.append({'kind': 'third'}), 3)
        original_write = container._write_all

        # The prior pack is already sealed before the new slot is attempted.
        def fail_slot(handle, body):
            if Path(handle.name).name == '.container-owner':
                raise OSError('injected new-pack receipt failure')
            return original_write(handle, body)

        with patch.object(container, '_write_all', fail_slot):
            self.assertFalse(owner.flush(force=True))
        self.assertEqual(owner.snapshot()['committed_segment_seq'], 2)
        self.assertEqual(owner.snapshot()['pending_records'], 1)
        self.assertFalse(owner.release_resources())
        self.assertEqual([[seq for seq, _ in container.iter_sealed_frames(path)]
                          for path in sorted(owner.root.glob('*.tracepack'))], [[1], [2]])
        active, = owner.root.glob('*.open')
        with self.assertRaisesRegex(ValueError, 'durable_checkpoint_unavailable'):
            read_durable_checkpoint(active)

    def test_checkpoint_owner_close_failure_cannot_publish_a_normal_session_receipt(self):
        from scripts.persistence_trace_maintenance import capture_closed_trace_session
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            writer = create_persistence_trace_writer(self.root/'run', 'image', stream='image')
            self.commit(writer, {'kind': 'first'})
            owner_handle = writer._owner_handle
            self.addCleanup(owner_handle.close)

            class FailedClose:
                closed = False

                def close(self):
                    raise OSError('injected checkpoint owner close failure')

            writer._owner_handle = FailedClose()
            self.assertFalse(writer.seal())
            self.assertFalse(writer.release_resources())
            state = writer.snapshot()
            self.assertTrue(state['manual_recovery_required'])
            self.assertEqual(state['unresolved_access_handle_count'], 1)
            self.assertTrue((writer.root/'.container-owner').exists())
            with self.assertRaisesRegex(ValueError, 'archive_session_requires_normal_close'):
                capture_closed_trace_session(writer)
            owner_handle.close()

    def test_time_force_owner_and_three_independent_buffers(self):
        writers = {name: self.make(name) for name in ('csv', 'temperature', 'image')}
        for owner in writers.values():
            self.assertEqual(owner.append({'kind': 'start'}), 1)
            self.assertEqual(owner.storage_pressure_sample().pending_count, 1)
            self.assertFalse(owner.seal())
        with self.assertRaises(FileExistsError):
            self.make()
        self.now = .99
        self.assertTrue(writers['csv'].flush())
        self.assertEqual(writers['csv'].snapshot()['committed_segment_seq'], 0)
        self.assertTrue(writers['image'].flush(force=True))
        self.assertEqual(writers['image'].snapshot()['committed_segment_seq'], 1)
        self.assertEqual(writers['temperature'].snapshot()['committed_segment_seq'], 0)
        self.now = 1.0
        for owner in writers.values():
            self.assertTrue(owner.flush())
            self.assertEqual(owner.snapshot()['committed_segment_seq'], 1)
            self.assertTrue(owner.seal())
            self.assertIsNone(owner.append({'kind': 'after_close'}))
            self.assertEqual(len(list(owner.root.glob('*.tracepack'))), 1)

    def test_pending_and_record_bounds_stay_compatible(self):
        new = self.make()
        old = PersistenceTraceWriter(self.root / 'v1', 'csv', clock=lambda: self.now, config_generation=7)
        data = {'kind': 'synthetic', 'text': 'x'}
        for index in range(2001):
            self.assertEqual(new.append(data), old.append(data), index)
        for key in ('pending_segments', 'pending_records', 'pending_bytes', 'refused_count', 'admission_blocked_reason'):
            self.assertEqual(new.snapshot()[key], old.snapshot()[key], key)
        self.assertEqual(new.snapshot()['pending_segments'], 2)
        self.assertEqual(new.snapshot()['pending_records'], 2000)
        self.assertLessEqual(new.snapshot()['pending_bytes'], TRACE_PENDING_BYTE_LIMIT)
        for _ in range(2):
            self.assertTrue(new.flush())
        self.assertTrue(new.seal())
        size_limited = self.make('large')
        self.assertIsNone(size_limited.append({'value': 'x' * (1024**2 + 1)}))
        self.assertEqual(size_limited.snapshot()['pending_records'], 0)
        self.assertTrue(size_limited.seal())

    def test_time_and_byte_roll_leave_sealed_and_active_files(self):
        owner = self.make(roll_bytes=2600)
        self.commit(owner, {'kind': 'event', 'i': 1})
        not_sealed, = owner.root.glob('*.open')
        with self.assertRaisesRegex(ValueError, 'container_not_sealed'):
            list(container.iter_sealed_frames(not_sealed))
        self.now = 3599.99
        self.commit(owner, {'kind': 'event', 'i': 2})
        self.assertTrue(not_sealed.exists())
        self.now = 3600.0
        self.commit(owner, {'kind': 'event', 'i': 3})
        self.assertFalse(not_sealed.exists())
        rotated, = owner.root.glob('*.tracepack')
        self.assertEqual([seq for seq, _ in container.iter_sealed_frames(rotated)], [1, 2])
        self.commit(owner, {'kind': 'event', 'text': 'x' * 1500})
        self.commit(owner, {'kind': 'event', 'text': 'x' * 1500})
        self.assertTrue(owner.seal())
        files = sorted(owner.root.glob('*.tracepack'))
        self.assertEqual(len(files), 3)
        self.assertTrue(all(path.stat().st_size <= 2600 for path in files))
        self.assertEqual([seq for path in files for seq, _ in container.iter_sealed_frames(path)], list(range(1, 6)))

    def test_legacy_restore_preserves_original_bytes_and_verdict(self):
        new = self.make()
        old = PersistenceTraceWriter(self.root / 'v1', 'csv', clock=lambda: self.now, config_generation=7)
        old._instance_id = new._instance_id
        data = [{'kind': 'producer_start', 'after_producer_seq': 0},
                {'kind': 'producer_stop', 'final_producer_seq': 0},
                {'kind': 'admission_summary', 'produced_count': 0, 'accounted_count': 0,
                 'unaccounted_count': 0, 'accepted_count': 0, 'excluded_count': 0, 'rejected_count': 0,
                 'after_producer_seq': 0, 'last_producer_seq': 0, 'outcome_counts': {},
                 'details_incomplete': False}]
        for record in data:
            self.commit(old, record)
            self.commit(new, record)
        self.assertTrue(new.seal())
        final, = new.root.glob('*.tracepack')
        original = sorted(old.root.glob('*.trace.jsonl'))
        restored = []
        for sequence, payload in list(container.iter_sealed_frames(final)):
            self.assertEqual(payload, original[sequence - 1].read_bytes())
            path = self.root / original[sequence - 1].name
            path.write_bytes(payload)
            restored.append(path)
        self.assertEqual(validate_csv_persistence_trace(restored), validate_csv_persistence_trace(original))
        self.assertEqual(validate_csv_persistence_trace([final]), validate_csv_persistence_trace(original))
        duplicated = validate_csv_persistence_trace([final, original[0]])
        self.assertIn('duplicate_trace_segment_id', duplicated['issues'])
        # A cut-off body may yield an earlier provisional frame but may never close cleanly.
        broken = self.root / 'cutoff.tracepack'
        broken.write_bytes(final.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, 'container_incomplete'):
            list(container.iter_sealed_frames(broken))
        broken_result = validate_csv_persistence_trace([broken])
        self.assertEqual(broken_result['record_count'], 0)
        self.assertIn('container_incomplete', broken_result['issues'])

    def test_generation_audit_reads_all_logical_segments_from_a_pinned_pack(self):
        from scripts.persistence_generation_audit import _closed_csv_storage
        from scripts.persistence_audit_inputs import snapshot_file
        owner = self.make()
        csv_path = self.root/'data.csv'
        csv_path.write_bytes(b'Time\n2026-12-18T00:00:00Z\n')
        for generation in (0, 1):
            self.commit(owner, {'kind': 'csv_file_end', 'closed': True, 'sink_id': 'csv_v2',
                                'file_path': str(csv_path), 'config_generation': generation})
        self.assertTrue(owner.seal())
        pack, = owner.root.glob('*.tracepack')
        pinned = {path: snapshot_file(path) for path in (pack, csv_path)}
        self.assertEqual(_closed_csv_storage([pack], 'csv', pinned), {csv_path: {0, 1}})
        pinned[pack]['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'shutdown_csv_trace_producer_or_bytes_mismatch'):
            _closed_csv_storage([pack], 'csv', pinned)

    def test_fsync_and_readback_precede_commit_and_failed_body_is_preserved(self):
        owner = self.make('temperature', coalesce_small_frames=True, retain_open_handle=True)
        self.assertEqual(owner.append({'kind': 'synthetic'}), 1)
        order = []
        fsync = container.os.fsync
        confirm = container._confirm

        def sync_before_commit(fd):
            self.assertEqual(owner.snapshot()['committed_segment_seq'], 0)
            order.append('sync')
            fsync(fd)

        def confirm_before_commit(handle, parts):
            self.assertEqual(owner.snapshot()['committed_segment_seq'], 0)
            order.append('readback')
            confirm(handle, parts)

        with patch.object(container.os, 'fsync', sync_before_commit), patch.object(container, '_confirm', confirm_before_commit):
            self.assertTrue(owner.flush(force=True))
        self.assertEqual(order, ['sync', 'readback'])
        self.assertEqual(owner.snapshot()['committed_segment_seq'], 1)
        self.assertEqual(owner.append({'kind': 'synthetic'}), 2)
        with patch.object(container.os, 'fsync', side_effect=OSError('injected disk write failure')):
            self.assertFalse(owner.flush(force=True))
        state = owner.snapshot()
        self.assertEqual(state['committed_segment_seq'], 1)
        self.assertEqual(state['pending_recovery'], 1)
        self.assertTrue(state['manual_recovery_required'])
        self.assertIsNone(owner.append({'kind': 'later'}))
        self.assertFalse(owner.seal())
        self.assertTrue(list(owner.root.glob('*.open')))
        self.assertFalse(list(owner.root.glob('*.tracepack')))
        with self.assertRaisesRegex(OSError, 'container_requires_recovery'):
            self.make('temperature')

    def test_coalesced_frames_match_piecewise_bytes_and_stop_at_4096(self):
        with patch.object(persistence_trace, 'uuid4', return_value=UUID(int=1)):
            baseline = container.TraceContainerWriter(self.root / 'baseline', 'temperature')
            candidate = container.TraceContainerWriter(self.root / 'candidate', 'temperature',
                                                        coalesce_small_frames=True)
        # Use the same header identity so the complete files can be compared byte for byte.
        candidate._destination_key = baseline._destination_key
        write_all = container._write_all

        def commit_and_count(writer, record):
            sizes = []

            def count(handle, data):
                sizes.append(len(data))
                write_all(handle, data)

            with patch.object(container, '_write_all', count):
                self.commit(writer, record)
            return sizes

        frames = []
        for sequence, target in enumerate((4096, 4097, 4096), 1):
            segment_header = {'schema_version': 1, 'producer_instance_id': 'temperature',
                              'writer_instance_id': candidate._instance_id, 'segment_id': sequence}
            header_size = len(json.dumps(segment_header, sort_keys=True, separators=(',', ':')).encode()) + 1
            file_header_size = len(candidate._open_header(sequence)) if sequence == 1 else 0
            fixed_size = (header_size + file_header_size + container.FRAME.size + container.BOUNDARY.size
                          + len(b'{"payload":""}\n'))
            record = {'payload': 't' * (target - fixed_size)}
            original_writes = commit_and_count(baseline, record)
            self.assertEqual(sum(original_writes), target)
            self.assertGreater(len(original_writes), 1)
            self.assertEqual(commit_and_count(candidate, record), [target] if target <= 4096 else original_writes)
            frames.append(record)

        self.assertTrue(baseline.seal())
        self.assertTrue(candidate.seal())
        original, = baseline.root.glob('*.tracepack')
        packed, = candidate.root.glob('*.tracepack')
        self.assertEqual(packed.read_bytes(), original.read_bytes())
        self.assertEqual([(seq, json.loads(data.splitlines()[1])) for seq, data in container.iter_sealed_frames(packed)],
                         list(enumerate(frames, 1)))

    def test_existing_output_publishers_wait_for_durable_evidence(self):
        temperature = self.make('temperature', coalesce_small_frames=True,
                                retain_open_handle=True, durable_receipts=True)
        publisher = TemperatureOutputPublisher(temperature, Lock(), Event(), 'temperature-scope')
        fact = self.root / 'temperature.csv'
        fact.write_bytes(b'temperature\n500\n')
        digest = sha256(fact.read_bytes()).digest()
        intent = publisher.intent('temperature:1', 'writer', 7, fact)
        intent.claim(intent.key, intent.binding)
        source = intent.open_source()
        source.accept(intent)
        source.finish_data(intent, 'DATA_WRITTEN', digest, digest, temperature._file_identity(fact))
        self.assertTrue(source.publish(intent))
        self.assertTrue(source.publish(intent))
        publisher.acknowledge()
        self.assertEqual(publisher.snapshot()['committed_output_count'], 0)
        self.assertEqual(publisher.snapshot()['pending_output_evidence_count'], 1)
        confirm_temperature = temperature._confirm_publication

        def confirm_temperature_before_ack(segment, publication):
            publisher.acknowledge()
            self.assertEqual(publisher.snapshot()['committed_output_count'], 0)
            self.assertEqual(temperature.snapshot()['committed_segment_seq'], 0)
            confirm_temperature(segment, publication)

        with patch.object(temperature, '_confirm_publication', confirm_temperature_before_ack):
            self.assertTrue(temperature.flush(force=True))
        publisher.acknowledge()
        publisher.acknowledge()
        self.assertEqual(publisher.snapshot()['committed_output_count'], 1)
        source.close()
        self.assertTrue(temperature.seal())

        image = self.make('image', retain_open_handle=True, durable_receipts=True)
        images = ImageOutputPublisher(image, Lock(), Event(), 'image-scope')
        destinations = (('image_fact', 'original-fact'), ('image_jpeg', 'original-jpeg'))
        capture = images.intent('capture-1', 7, destinations)
        capture.claim(capture.capture_id, 7, destinations)
        images.accept(capture)
        attempt = images.attempt(capture, digest)
        for sink in ('image_fact', 'image_jpeg'):
            path = self.root / sink
            path.write_bytes(sink.encode())
            attempt.data(sink, 'DATA_WRITTEN', sha256(path.read_bytes()).digest(), image._file_identity(path))
        finished = attempt.finish()
        self.assertTrue(images.publish(finished))
        images.acknowledge()
        self.assertEqual(images.snapshot()['committed_output_count'], 0)
        self.assertEqual(images.snapshot()['expected_output_count'], 2)
        confirm_image = image._confirm_publication

        def confirm_image_before_ack(segment, publication):
            images.acknowledge()
            self.assertEqual(images.snapshot()['committed_output_count'], 0)
            self.assertEqual(image.snapshot()['committed_segment_seq'], 0)
            confirm_image(segment, publication)

        with patch.object(image, '_confirm_publication', confirm_image_before_ack):
            self.assertTrue(image.flush(force=True))
        images.acknowledge()
        images.acknowledge()
        self.assertEqual(images.snapshot()['committed_output_count'], 2)
        self.assertTrue(image.seal())

    def test_temperature_output_stays_pending_after_checkpoint_failure(self):
        owner = self.make('temperature', coalesce_small_frames=True,
                          retain_open_handle=True, durable_receipts=True)
        self.commit(owner, {'kind': 'start'})
        publisher = TemperatureOutputPublisher(owner, Lock(), Event(), 'temperature-scope')
        fact = self.root / 'temperature.csv'
        fact.write_bytes(b'temperature\n500\n')
        digest = sha256(fact.read_bytes()).digest()
        intent = publisher.intent('temperature:1', 'writer', 7, fact)
        intent.claim(intent.key, intent.binding)
        source = intent.open_source()
        source.accept(intent)
        source.finish_data(intent, 'DATA_WRITTEN', digest, digest, owner._file_identity(fact))
        self.assertTrue(source.publish(intent))
        original_write = container._write_all

        def fail_slot(handle, body):
            if Path(handle.name).name == '.container-owner':
                raise OSError('injected checkpoint failure')
            return original_write(handle, body)

        with patch.object(container, '_write_all', fail_slot):
            self.assertFalse(owner.flush(force=True))
        publisher.acknowledge()
        self.assertEqual(publisher.snapshot()['committed_output_count'], 0)
        self.assertEqual(publisher.snapshot()['pending_output_evidence_count'], 1)
        self.assertTrue(owner.snapshot()['manual_recovery_required'])
        self.assertEqual(owner.snapshot()['committed_segment_seq'], 1)
        source.close()
        self.assertFalse(owner.release_resources())

    def test_missing_active_file_blocks_additional_publication(self):
        owner = self.make()
        self.commit(owner, {'kind': 'first'})
        active, = owner.root.glob('*.open')
        preserved = self.root / 'moved.open'
        bytes_before = active.read_bytes()
        active.rename(preserved)
        self.assertEqual(owner.append({'kind': 'second'}), 2)
        self.assertFalse(owner.flush(force=True))
        self.assertTrue(owner.snapshot()['manual_recovery_required'])
        self.assertEqual(owner.snapshot()['committed_segment_seq'], 1)
        self.assertEqual(preserved.read_bytes(), bytes_before)
        self.assertFalse(list(owner.root.glob('*.open')))

    def test_open_failure_preserves_retry_and_reuses_the_same_head(self):
        owner = self.make()
        self.assertEqual(owner.append({'kind': 'first'}), 1)
        open_file = Path.open
        attempts = []

        def fail_first(path, mode='r', *args, **kwargs):
            if path.suffix == '.open' and mode == 'x+b':
                attempts.append(path)
                if len(attempts) == 1:
                    raise PermissionError('injected before write')
            return open_file(path, mode, *args, **kwargs)

        with patch.object(Path, 'open', fail_first):
            self.assertFalse(owner.flush(force=True))
            blocked = owner.snapshot()
            self.assertFalse(blocked['manual_recovery_required'])
            self.assertEqual(blocked['committed_segment_seq'], 0)
            self.assertEqual(blocked['current_storage_availability'], 'blocked')
            self.assertEqual(owner.append({'kind': 'second'}), 2)
            self.assertFalse(owner.flush(force=True))
            self.assertEqual(len(attempts), 1)
            self.now = blocked['next_retry_monotonic']
            self.assertTrue(owner.flush(force=True))
            self.assertTrue(owner.flush(force=True))
        self.assertEqual(attempts[0], attempts[1])
        self.assertTrue(owner.seal())
        final, = owner.root.glob('*.tracepack')
        self.assertEqual([seq for seq, _ in container.iter_sealed_frames(final)], [1, 2])

    def test_restore_preserves_uncertain_tail_and_repeats_without_rewriting(self):
        owner = self.make()
        self.commit(owner, {'kind': 'first'})
        checkpoint = capture_acknowledged_prefix(owner)
        self.commit(owner, {'kind': 'second'})
        source, = owner.root.glob('*.open')
        # Simulate a short, unacknowledged write after the two readable frames.
        with source.open('ab') as handle:
            handle.write(b'REC2short')
        original = source.read_bytes()
        dest = self.root / 'recovered'
        result = restore_acknowledged_prefix(source, checkpoint, dest)
        self.assertEqual((result.first_sequence, result.last_sequence), (1, 1))
        self.assertEqual(result.retained_tail_bytes, len(original) - checkpoint.byte_length)
        self.assertGreater(result.retained_tail_bytes, len(b'REC2short'))
        restored, = dest.glob('*.trace.jsonl')
        self.assertEqual(restored.name, f'{owner._instance_id}-00000001.trace.jsonl')
        self.assertEqual(validate_csv_persistence_trace([restored])['record_count'], 1)
        before = container.file_identity(restored)
        self.assertTrue(restore_acknowledged_prefix(source, checkpoint, dest).reused)
        self.assertEqual(container.file_identity(restored), before)
        self.assertEqual(source.read_bytes(), original)

        rollback = PersistenceTraceWriter(dest, 'new-owner-after-recovery')
        archived = restored.read_bytes()
        self.commit(rollback, {'kind': 'restart'})
        self.assertEqual(len(tuple(dest.glob('*.trace.jsonl'))), 2)
        self.assertEqual(restored.read_bytes(), archived)
        with self.assertRaisesRegex(ValueError, 'recovery_output_conflict'):
            restore_acknowledged_prefix(source, checkpoint, dest)

    def test_restore_rejects_wrong_checkpoint_or_corrupted_acknowledged_bytes(self):
        owner = self.make()
        self.commit(owner, {'kind': 'first', 'data': 'checked'})
        checkpoint = capture_acknowledged_prefix(owner)
        source, = owner.root.glob('*.open')
        dest = self.root / 'not-created'
        with self.assertRaisesRegex(ValueError, 'acknowledged_prefix_digest_or_boundary_mismatch'):
            restore_acknowledged_prefix(source, replace(checkpoint, sha256='0' * 64), dest)
        self.assertFalse(dest.exists())

        original = source.read_bytes()
        source.write_bytes(original.replace(b'checked', b'damaged'))
        with self.assertRaisesRegex(ValueError, 'container_invalid_commit'):
            restore_acknowledged_prefix(source, checkpoint, dest)
        self.assertFalse(dest.exists())
        self.assertEqual(source.read_bytes(), original.replace(b'checked', b'damaged'))

    def test_short_write_disk_full_readback_and_roll_failure_hold_acknowledgement(self):
        for name in ('short-write', 'disk-full', 'readback', 'roll'):
            with self.subTest(name=name):
                self.now = 0.0
                owner = self.make(name, roll_seconds=1, coalesce_small_frames=True)
                self.commit(owner, {'kind': 'first'})
                checkpoint = capture_acknowledged_prefix(owner)
                source, = owner.root.glob('*.open')
                self.assertEqual(owner.append({'kind': 'second'}), 2)
                if name == 'short-write':
                    write_all = container._write_all

                    def stop_during_write(handle, data):
                        self.assertIsInstance(data, bytearray)
                        short_handle = Mock()
                        short_handle.write.side_effect = lambda chunk: handle.write(chunk[:5])
                        write_all(short_handle, data)
                    patcher = patch.object(container, '_write_all', stop_during_write)
                elif name == 'disk-full':
                    patcher = patch.object(container, '_write_all', side_effect=OSError(errno.ENOSPC, 'injected disk full'))
                elif name == 'readback':
                    patcher = patch.object(container, '_confirm', side_effect=container._TraceContentUncertain('injected readback mismatch'))
                else:
                    self.now = 1.0
                    patcher = patch.object(Path, 'rename', side_effect=PermissionError('injected roll publication failure'))
                with patcher:
                    self.assertFalse(owner.flush(force=True))
                self.assertEqual(owner.snapshot()['committed_segment_seq'], 1)
                self.assertTrue(owner.snapshot()['manual_recovery_required'])
                self.assertFalse(owner.seal())
                self.assertFalse(list(owner.root.glob('*.tracepack')))
                original = source.read_bytes()
                output = self.root / (name + '-recovered')
                recovery = restore_acknowledged_prefix(source, checkpoint, output)
                self.assertEqual(recovery.last_sequence, 1)
                self.assertEqual(recovery.retained_tail_bytes, len(original) - checkpoint.byte_length)
                self.assertEqual(source.read_bytes(), original)

    def test_lost_unsynced_tail_and_interrupted_restore_publication(self):
        owner = self.make()
        self.commit(owner, {'kind': 'durable first'})
        receipt = capture_acknowledged_prefix(owner)
        self.commit(owner, {'kind': 'later frame'})
        source, = owner.root.glob('*.open')
        original = source.read_bytes()
        simulated = self.root / 'power-cut-simulation'
        simulated.mkdir()
        survivor = simulated / source.name
        survivor.write_bytes(original[:receipt.byte_length])
        dest = self.root / 'restored'

        rename = Path.rename

        def interrupt(path, target):
            if target == dest:
                raise PermissionError('interrupted before directory publication')
            return rename(path, target)

        with patch.object(Path, 'rename', interrupt):
            with self.assertRaises(PermissionError):
                restore_acknowledged_prefix(survivor, receipt, dest)
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.root.glob('.trace-restore-*')))
        restored = restore_acknowledged_prefix(survivor, receipt, dest)
        self.assertEqual((restored.last_sequence, restored.retained_tail_bytes), (1, 0))
        self.assertTrue(restore_acknowledged_prefix(survivor, receipt, dest).reused)

        survivor.write_bytes(original[:receipt.byte_length - 1])
        with self.assertRaisesRegex(ValueError, 'acknowledged_prefix_missing_bytes'):
            restore_acknowledged_prefix(survivor, receipt, self.root / 'must-not-exist')
        self.assertFalse((self.root / 'must-not-exist').exists())
        self.assertEqual(source.read_bytes(), original)

    def test_reuses_handle_until_seal_and_reopens_only_after_roll(self):
        owner = self.make(retain_open_handle=True, roll_seconds=1)
        real_open = Path.open
        opened = []

        def count_active_opens(path, mode='r', *args, **kwargs):
            if path.suffix == '.open':
                opened.append(mode)
            return real_open(path, mode, *args, **kwargs)

        with patch.object(Path, 'open', count_active_opens):
            self.commit(owner, {'kind': 'first'})
            first = owner._held_handle
            self.addCleanup(first.close)
            self.commit(owner, {'kind': 'second'})
            self.assertIs(owner._held_handle, first)
            self.assertFalse(first.closed)
            self.now = 1
            self.commit(owner, {'kind': 'third'})
            second = owner._held_handle
            self.addCleanup(second.close)
            self.assertTrue(first.closed)
            self.assertIsNot(first, second)
            self.assertTrue(owner.seal())
            self.assertTrue(second.closed)
            self.assertIsNone(owner._held_handle)
        self.assertEqual(opened, ['x+b', 'x+b'])
        files = sorted(owner.root.glob('*.tracepack'))
        self.assertEqual([[seq for seq, _ in container.iter_sealed_frames(path)] for path in files], [[1, 2], [3]])

    def test_held_handle_detects_external_append_before_writing(self):
        owner = self.make(retain_open_handle=True)
        self.commit(owner, {'kind': 'first'})
        held = owner._held_handle
        self.addCleanup(held.close)
        active, = owner.root.glob('*.open')
        with active.open('ab', buffering=0) as external:
            external.write(b'partial external write')
        changed = active.read_bytes()
        self.assertEqual(owner.append({'kind': 'second'}), 2)
        self.assertFalse(owner.flush(force=True))
        self.assertEqual(owner.snapshot()['committed_segment_seq'], 1)
        self.assertTrue(owner.snapshot()['manual_recovery_required'])
        self.assertTrue(held.closed)
        self.assertFalse(owner.seal())
        self.assertEqual(active.read_bytes(), changed)

    def test_held_handle_released_when_owner_marker_is_lost(self):
        owner = self.make(retain_open_handle=True)
        self.commit(owner, {'kind': 'first'})
        held = owner._held_handle
        self.addCleanup(held.close)
        owner._owner_path.unlink()
        self.assertFalse(owner.seal())
        self.assertTrue(held.closed)
        self.assertTrue(owner.snapshot()['manual_recovery_required'])
        self.assertEqual(len(list(owner.root.glob('*.open'))), 1)
        self.assertEqual(list(owner.root.glob('*.tracepack')), [])

    def test_held_handle_close_failure_blocks_sealing(self):
        owner = self.make(retain_open_handle=True)
        self.commit(owner, {'kind': 'first'})
        held = owner._held_handle
        self.addCleanup(held.close)

        class FailingClose:
            def __getattr__(self, name):
                return getattr(held, name)

            def close(self):
                raise OSError('injected close failure')

        owner._held_handle = FailingClose()
        self.assertFalse(owner.seal())
        snapshot = owner.snapshot()
        self.assertTrue(snapshot['manual_recovery_required'])
        self.assertEqual(snapshot['unresolved_access_handle_count'], 1)
        self.assertEqual(snapshot['committed_segment_seq'], 1)
        self.assertEqual(list(owner.root.glob('*.tracepack')), [])

    def test_held_handle_is_released_when_directory_probe_needs_recovery(self):
        owner = self.make(retain_open_handle=True)
        self.commit(owner, {'kind': 'first'})
        held = owner._held_handle
        self.addCleanup(held.close)
        self.now = 2
        with patch.object(persistence_trace, '_probe_storage_directory', side_effect=RuntimeError('uncertain probe cleanup')):
            owner.probe_storage()
        self.assertTrue(held.closed)
        self.assertTrue(owner.snapshot()['manual_recovery_required'])
        self.assertFalse(owner.seal())

    def test_held_handle_is_released_even_when_readback_or_rename_fails(self):
        for fault in ('readback', 'rename'):
            with self.subTest(fault=fault):
                self.now = 0
                owner = self.make(fault, retain_open_handle=True, roll_seconds=1)
                self.commit(owner, {'kind': 'first'})
                held = owner._held_handle
                self.addCleanup(held.close)
                receipt = capture_acknowledged_prefix(owner)
                source, = owner.root.glob('*.open')
                self.assertEqual(owner.append({'kind': 'second'}), 2)
                if fault == 'readback':
                    injection = patch.object(container, '_confirm', side_effect=container._TraceContentUncertain('injected held-file readback failure'))
                else:
                    self.now = 1
                    injection = patch.object(Path, 'rename', side_effect=PermissionError('injected held-file rename failure'))
                with injection:
                    self.assertFalse(owner.flush(force=True))
                self.assertTrue(held.closed)
                self.assertIsNone(owner._held_handle)
                self.assertEqual(owner.snapshot()['committed_segment_seq'], 1)
                self.assertTrue(owner.snapshot()['manual_recovery_required'])
                self.assertEqual(restore_acknowledged_prefix(source, receipt, self.root / (fault + '-receipt')).last_sequence, 1)
