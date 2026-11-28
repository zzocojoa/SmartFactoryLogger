"""Actual image/fact close points and independent canonical content checks."""
from contextlib import contextmanager
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import tracemalloc
import unittest
from unittest.mock import patch

from PIL import Image

from backend.FacilityData.image_output_content import (
    IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES, image_fact_payload_digest, image_output_decode_requirement,
    image_source_payload_digest,
)
from backend.FacilityData.image_output_evidence import ImageOutputPublisher
from backend.FacilityData.persistence_trace import PersistenceTraceWriter
from backend.FacilityData.spot_image_fact import SPOT_IMAGE_FACT_COLUMNS, SpotImageCaptureWriter


class ImageOutputDataReceiptTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.writer = SpotImageCaptureWriter(log_path=self.root, capture_root=self.root / 'images', retention_days=0)
        buffer = io.BytesIO()
        Image.new('RGB', (2, 2), (10, 20, 30)).save(buffer, format='JPEG')
        self.body = buffer.getvalue()
        self.arguments = {'image_bytes': self.body, 'captured_at': 1793836800.,
            'source_url': 'http://image-boundary.invalid/image.jpg', 'source': 'upstream',
            'image_age_ms': 0., 'link_checked_at': None, 'observation_snapshot': None,
            'capture_id': 'spotimg_20261105T000000000000Z_' + 'a' * 32}

    @staticmethod
    def canonical(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                                         separators=(',', ':')).encode('utf-8')).digest()

    def test_image_source_hash_covers_original_full_envelope_without_modifying_snapshot(self):
        snapshot = {'poll': 7, 'nested': ['한😀\x00', {'future': True}]}
        arguments = {'capture_id': self.arguments['capture_id'], 'captured_at': self.arguments['captured_at'],
            'image_digest': hashlib.sha256(self.body).digest(), 'source_url': self.arguments['source_url'],
            'source': 'upstream', 'image_age_ms': 0., 'link_checked_at': None, 'observation_snapshot': snapshot}
        expected = {'contract_version': 'SPOT_IMAGE_CAPTURE_ENVELOPE_V1',
            'capture_id': arguments['capture_id'], 'captured_at': arguments['captured_at'],
            'image_sha256': arguments['image_digest'].hex(), 'source_url': arguments['source_url'],
            'source': 'upstream', 'image_age_ms': 0., 'link_checked_at': None, 'observation_snapshot': snapshot}
        before = json.dumps(snapshot)
        self.assertEqual(image_source_payload_digest(**arguments), self.canonical(expected))
        self.assertNotEqual(image_source_payload_digest(**arguments), image_source_payload_digest(
            **{**arguments, 'image_digest': hashlib.sha256(b'other original JPEG').digest()}))
        self.assertEqual(json.dumps(snapshot), before)

    def test_output_hash_scratch_survives_the_existing_full_retained_decode_bound(self):
        for text_bytes in (0, 1, 204827, 204828, 204829, 2**20, 2**63):
            demand = image_output_decode_requirement(text_bytes)
            self.assertEqual(demand, 2 * text_bytes + 204828)
            for retained in (0, text_bytes, 2 * text_bytes):
                loan = min(204828, max(0, demand - retained))
                self.assertEqual(loan, 204828)
                self.assertLessEqual(retained + loan, demand)
        self.assertEqual(image_output_decode_requirement(0), 204828)
        for invalid in (-1, 1.5, True, None):
            with self.assertRaises(ValueError):
                image_output_decode_requirement(invalid)

    def test_image_fact_hash_covers_contract_columns_final_strings_and_large_escapes(self):
        columns = ['id', 'unicode', 'missing']
        for length in (0, 2047, 2048, 2049, 8193):
            row = {'id': 'same-original-id', 'unicode': ('\x00😀"\\' * length), 'not-a-column': 'ignored'}
            expected = {'contract_version': 'SPOT_IMAGE_FACT_ROW_CONTENT_V1',
                        'columns': columns, 'values': [row.get(column, '') for column in columns]}
            self.assertEqual(image_fact_payload_digest(columns, row), self.canonical(expected))
        self.assertNotEqual(image_fact_payload_digest(columns, row), image_fact_payload_digest(list(reversed(columns)), row))

    def test_large_row_and_original_envelope_hash_without_an_aggregate_json_copy(self):
        row = {'value': ('\x00' * 4095 + '😀') * 256}
        columns = ['value']
        expected = self.canonical({'contract_version': 'SPOT_IMAGE_FACT_ROW_CONTENT_V1',
                                   'columns': columns, 'values': [row['value']]})
        tracemalloc.start()
        try:
            actual = image_fact_payload_digest(columns, row)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(actual, expected)
        self.assertLessEqual(peak, 262144, 'image row hash made an aggregate content copy')
        arguments = {'capture_id': self.arguments['capture_id'], 'captured_at': self.arguments['captured_at'],
            'image_digest': hashlib.sha256(self.body).digest(), 'source_url': self.arguments['source_url'],
            'source': 'upstream', 'image_age_ms': 0., 'link_checked_at': None, 'observation_snapshot': row}
        expected_source = self.canonical({'contract_version': 'SPOT_IMAGE_CAPTURE_ENVELOPE_V1',
            'capture_id': arguments['capture_id'], 'captured_at': arguments['captured_at'],
            'image_sha256': arguments['image_digest'].hex(), 'source_url': arguments['source_url'],
            'source': 'upstream', 'image_age_ms': 0., 'link_checked_at': None, 'observation_snapshot': row})
        tracemalloc.start()
        try:
            actual_source = image_source_payload_digest(**arguments)
            _, peak_source = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(actual_source, expected_source)
        self.assertLessEqual(peak_source, 262144, 'image source hash made an aggregate envelope copy')

    def test_legacy_writer_without_output_observer_keeps_original_hash_work(self):
        from backend.FacilityData import spot_image_fact as image_module

        with patch.object(image_module, 'image_fact_payload_digest', side_effect=AssertionError('unrequested output hash')):
            fact = self.writer.write_capture(**self.arguments)
        self.assertEqual(fact['spot_image_capture_id'], self.arguments['capture_id'])
        self.assertEqual(self.writer.written_count, 1)

    def test_real_writer_reports_two_closed_outputs_with_exact_content_and_reserved_hash_scratch(self):
        receipts, active = [], []

        @contextmanager
        def reserve(size, reason, sink, path, generation):
            active.append((size, reason))
            try:
                yield
            finally:
                active.pop()

        self.writer.payload_reservation = reserve

        def observe(sink, state, digest, identity):
            path = next(self.root.rglob('*.jpg')) if sink == 'image_jpeg' else self.writer.fact_path
            info = path.stat()
            self.assertEqual(identity, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
            if sink == 'image_jpeg':
                self.assertEqual(digest, hashlib.sha256(path.read_bytes()).digest())
                self.assertFalse(self.writer.fact_path.exists())
            else:
                self.assertTrue(any(size >= IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES
                                    and reason == 'image_fact_output_hash_byte_limit' for size, reason in active))
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    row, = csv.DictReader(handle)
                self.assertEqual(digest, self.canonical({'contract_version': 'SPOT_IMAGE_FACT_ROW_CONTENT_V1',
                    'columns': SPOT_IMAGE_FACT_COLUMNS, 'values': [row[column] for column in SPOT_IMAGE_FACT_COLUMNS]}))
            receipts.append((sink, state, digest, identity))

        self.writer.write_capture(**self.arguments, on_output=observe)
        self.assertEqual([(sink, state) for sink, state, _, _ in receipts],
                         [('image_jpeg', 'DATA_WRITTEN'), ('image_fact', 'DATA_WRITTEN')])
        self.assertFalse(active)

    def test_fact_only_failure_preserves_the_actual_jpeg_receipt_and_same_id_reuses_data(self):
        receipts = []
        with patch.object(self.writer, '_append_fact', side_effect=OSError('fact-only write failure')):
            with self.assertRaises(OSError):
                self.writer.write_capture(**self.arguments, on_output=lambda *row: receipts.append(row))
        self.assertEqual([(row[0], row[1]) for row in receipts], [('image_jpeg', 'DATA_WRITTEN')])
        image, = self.root.rglob('*.jpg')
        before = image.read_bytes()
        receipts.clear()
        self.writer.write_capture(**self.arguments, on_output=lambda *row: receipts.append(row))
        self.assertEqual([(row[0], row[1]) for row in receipts],
                         [('image_jpeg', 'ALREADY_COMMITTED'), ('image_fact', 'DATA_WRITTEN')])
        self.assertEqual(image.read_bytes(), before)
        receipts.clear()
        self.writer.write_capture(**self.arguments, on_output=lambda *row: receipts.append(row))
        self.assertEqual([(row[0], row[1]) for row in receipts],
                         [('image_jpeg', 'ALREADY_COMMITTED'), ('image_fact', 'ALREADY_COMMITTED')])
        with self.writer.fact_path.open(encoding='utf-8-sig', newline='') as handle:
            row, = csv.DictReader(handle)
        self.assertEqual(row['spot_image_capture_id'], self.arguments['capture_id'])
        self.assertEqual(self.writer.written_count, 1)

    def test_actual_partial_outputs_metadata_refusal_and_retry_commit_the_same_original_once(self):
        self.writer.bind_destination_probe_generation(1)
        trace = PersistenceTraceWriter(self.root / 'trace', 'original-image-producer', config_generation=0)
        publisher = ImageOutputPublisher(trace, threading.Lock(), threading.Event(), 'original-image-scope')
        source = publisher.open_source()
        destinations = (('image_fact', str(self.writer.fact_path)), ('image_jpeg', str(self.writer.capture_root)))
        capture_id, generation = self.arguments['capture_id'], self.writer.config_generation
        intent = publisher.intent(capture_id, generation, destinations)
        intent.claim(capture_id, generation, destinations)
        publisher.accept(intent)
        envelope = {'contract_version': 'SPOT_IMAGE_CAPTURE_ENVELOPE_V1',
            'capture_id': capture_id, 'captured_at': self.arguments['captured_at'],
            'image_sha256': hashlib.sha256(self.body).hexdigest(), 'source_url': self.arguments['source_url'],
            'source': self.arguments['source'], 'image_age_ms': 0., 'link_checked_at': None,
            'observation_snapshot': None}
        original_hash = self.canonical(envelope)
        attempt = publisher.attempt(intent, original_hash)
        with patch.object(self.writer, '_append_fact', side_effect=OSError('only the fact append failed')):
            with self.assertRaises(OSError):
                self.writer.write_capture(**self.arguments, on_output=attempt.data)
        attempt.data('image_fact', 'RECOVERY_PENDING')
        partial = attempt.finish()
        with patch.object(trace, 'append', return_value=None):
            self.assertFalse(publisher.publish(partial))
        self.assertEqual(publisher.snapshot()['reported_output_count'], 0)
        with self.assertRaises(ValueError):
            publisher.attempt(intent, original_hash)
        image, = self.root.rglob('*.jpg')
        original_image_identity = (image.stat().st_ino, image.stat().st_size, image.stat().st_mtime_ns)
        with patch.object(self.writer, 'write_capture', side_effect=AssertionError('metadata retry wrote data again')):
            self.assertTrue(publisher.publish(partial))
            trace.flush(force=True)
            publisher.acknowledge()
        counts = publisher.snapshot()['current_state_counts']
        self.assertEqual(counts['image_jpeg']['COMMITTED'], 1)
        self.assertEqual(counts['image_fact']['RECOVERY_PENDING'], 1)
        self.assertFalse(publisher.snapshot()['all_outputs_committed'])

        retry = publisher.attempt(intent, original_hash)
        self.writer.write_capture(**self.arguments, on_output=retry.data)
        self.assertTrue(publisher.publish(retry.finish()))
        self.assertEqual((image.stat().st_ino, image.stat().st_size, image.stat().st_mtime_ns), original_image_identity)
        self.assertEqual(publisher.snapshot()['reported_output_count'], 2)
        self.assertEqual(publisher.snapshot()['current_state_counts']['image_jpeg']['COMMITTED'], 1)
        self.assertFalse(publisher.snapshot()['output_sources_settled'])
        source.close()
        self.assertFalse(publisher.snapshot()['output_sources_settled'])
        trace.flush(force=True)
        publisher.acknowledge()
        state = publisher.snapshot()
        self.assertTrue(state['output_sources_settled'] and state['all_outputs_committed'])
        self.assertEqual(state['expected_output_count'], 2)
        for counts in state['current_state_counts'].values():
            self.assertEqual(counts['COMMITTED'], 1)
            self.assertEqual(sum(counts.values()), 1)

        stored = [json.loads(line) for path in sorted(trace.root.rglob('*.trace.jsonl'))
                  for line in path.read_text(encoding='utf-8').splitlines() if line]
        self.assertEqual(len(stored), 4)
        headers = [row for row in stored if 'kind' not in row]
        self.assertEqual([row['segment_id'] for row in headers], [1, 2])
        self.assertTrue(all(row['producer_instance_id'] == 'original-image-producer' for row in headers))
        records = [row for row in stored if row.get('kind') == 'image_output_result']
        self.assertEqual(len(records), 2)
        self.assertEqual([record['outputs']['image_jpeg']['data_result'] for record in records],
                         ['DATA_WRITTEN', 'ALREADY_COMMITTED'])
        self.assertEqual([record['outputs']['image_fact']['data_result'] for record in records],
                         ['RECOVERY_PENDING', 'DATA_WRITTEN'])
        for record in records:
            self.assertEqual(record['capture_id'], capture_id)
            self.assertEqual(record['scope_id'], 'original-image-scope')
            self.assertEqual(record['config_generation'], generation)
            self.assertEqual(dict(record['destinations']), dict(destinations))
            self.assertEqual(record['source_payload_hash'], original_hash.hex())
        self.assertEqual(records[-1]['outputs']['image_jpeg']['output_payload_hash'], hashlib.sha256(image.read_bytes()).hexdigest())
        with self.writer.fact_path.open(encoding='utf-8-sig', newline='') as handle:
            row, = csv.DictReader(handle)
        self.assertEqual(records[-1]['outputs']['image_fact']['output_payload_hash'], self.canonical({
            'contract_version': 'SPOT_IMAGE_FACT_ROW_CONTENT_V1', 'columns': SPOT_IMAGE_FACT_COLUMNS,
            'values': [row[column] for column in SPOT_IMAGE_FACT_COLUMNS]}).hex())
        self.assertEqual(row['spot_image_capture_id'], capture_id)
        self.assertEqual(len(list(self.root.rglob('*.jpg'))), 1)
        self.assertEqual(self.writer.written_count, 1)

    def test_two_actual_captures_share_a_trace_segment_without_sharing_output_identity(self):
        self.writer.bind_destination_probe_generation(1)
        trace = PersistenceTraceWriter(self.root / 'trace', 'two-original-captures', config_generation=0)
        publisher = ImageOutputPublisher(trace, threading.Lock(), threading.Event(), 'same-original-scope')
        source = publisher.open_source()
        destinations = (('image_fact', str(self.writer.fact_path)), ('image_jpeg', str(self.writer.capture_root)))
        originals = {}
        for digit in ('a', 'b'):
            arguments = {**self.arguments, 'capture_id': 'spotimg_20261105T000000000000Z_' + digit * 32}
            source_hash = image_source_payload_digest(
                capture_id=arguments['capture_id'], captured_at=arguments['captured_at'],
                image_digest=hashlib.sha256(self.body).digest(), source_url=arguments['source_url'],
                source=arguments['source'], image_age_ms=0., link_checked_at=None, observation_snapshot=None)
            intent = publisher.intent(arguments['capture_id'], 1, destinations)
            intent.claim(arguments['capture_id'], 1, destinations)
            publisher.accept(intent)
            attempt = publisher.attempt(intent, source_hash)
            self.writer.write_capture(**arguments, on_output=attempt.data)
            self.assertTrue(publisher.publish(attempt.finish()))
            originals[arguments['capture_id']] = source_hash.hex()
        self.assertEqual(trace.snapshot()['pending_segments'], 1)
        self.assertEqual(publisher.snapshot()['pending_output_evidence_count'], 2)
        self.assertEqual(publisher.snapshot()['committed_output_count'], 0)
        source.close()
        self.assertFalse(publisher.snapshot()['output_sources_settled'])
        trace.flush(force=True)
        publisher.acknowledge()
        state = publisher.snapshot()
        self.assertTrue(state['all_outputs_committed'] and state['output_sources_settled'])
        self.assertEqual(state['expected_output_count'], 4)
        for counts in state['current_state_counts'].values():
            self.assertEqual(counts['COMMITTED'], 2)
            self.assertEqual(sum(counts.values()), 2)

        segment, = trace.root.rglob('*.trace.jsonl')
        header, *records = [json.loads(line) for line in segment.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(header['segment_id'], 1)
        self.assertEqual(len(records), 2)
        self.assertEqual({record['capture_id'] for record in records}, set(originals))
        with self.writer.fact_path.open(encoding='utf-8-sig', newline='') as handle:
            rows = {row['spot_image_capture_id']: row for row in csv.DictReader(handle)}
        self.assertEqual(len(rows), 2)
        self.assertEqual(set(rows), set(originals))
        images = {path.stem: path for path in self.root.rglob('*.jpg')}
        self.assertEqual(set(images), set(originals))
        for record in records:
            capture_id = record['capture_id']
            self.assertEqual(record['source_payload_hash'], originals[capture_id])
            self.assertEqual(dict(record['destinations']), dict(destinations))
            self.assertEqual(record['config_generation'], 1)
            self.assertEqual(record['outputs']['image_jpeg']['output_payload_hash'],
                             hashlib.sha256(images[capture_id].read_bytes()).hexdigest())
            self.assertEqual(record['outputs']['image_fact']['output_payload_hash'], self.canonical({
                'contract_version': 'SPOT_IMAGE_FACT_ROW_CONTENT_V1', 'columns': SPOT_IMAGE_FACT_COLUMNS,
                'values': [rows[capture_id][column] for column in SPOT_IMAGE_FACT_COLUMNS]}).hex())
        self.assertNotEqual(*originals.values())
        self.assertEqual(self.writer.written_count, 2)

    def test_short_temporary_jpeg_write_cannot_emit_successful_output_receipts(self):
        write = Path.write_bytes
        receipts = []

        def short(path, data):
            return write(path, data[:-1]) if str(path).endswith('.jpg.tmp') else write(path, data)

        with patch.object(Path, 'write_bytes', short):
            with self.assertRaises(OSError):
                self.writer.write_capture(**self.arguments, on_output=lambda *row: receipts.append(row))
        self.assertEqual(receipts, [])
        self.assertFalse(list(self.root.rglob('*.jpg')))

    def replace_jpeg_with_same_size(self, path):
        path.replace(self.root / 'preserved-original.jpg')
        path.write_bytes(b'x' * len(self.body))

    def test_new_jpeg_replacement_after_rename_cannot_borrow_original_content_receipt(self):
        replace = Path.replace
        receipts = []

        def replace_after_close(path, target):
            result = replace(path, target)
            if str(path).endswith('.jpg.tmp'):
                self.replace_jpeg_with_same_size(Path(target))
            return result

        with patch.object(Path, 'replace', replace_after_close):
            with self.assertRaisesRegex(RuntimeError, 'closed output identity'):
                self.writer.write_capture(**self.arguments, on_output=lambda *row: receipts.append(row))
        self.assertEqual(receipts, [])
        self.assertEqual((self.root / 'preserved-original.jpg').read_bytes(), self.body)
        self.assertFalse(self.writer.fact_path.exists())

    def test_reused_jpeg_replacement_after_verification_cannot_borrow_original_content_receipt(self):
        self.writer.write_capture(**self.arguments)
        original_fact = self.writer.fact_path.read_bytes()
        reuse = self.writer._reuse_capture_file
        receipts = []

        def replace_after_verification(path, expected):
            result = reuse(path, expected)
            self.assertTrue(result)
            self.replace_jpeg_with_same_size(path)
            return result

        with patch.object(self.writer, '_reuse_capture_file', replace_after_verification):
            with self.assertRaisesRegex(RuntimeError, 'closed output identity'):
                self.writer.write_capture(**self.arguments, on_output=lambda *row: receipts.append(row))
        self.assertEqual(receipts, [])
        self.assertEqual((self.root / 'preserved-original.jpg').read_bytes(), self.body)
        self.assertEqual(self.writer.fact_path.read_bytes(), original_fact)

    def test_fact_replacement_during_output_hash_cannot_receive_old_closed_receipt(self):
        from backend.FacilityData import spot_image_fact as image_module

        digest = image_module.image_fact_payload_digest
        receipts = []

        def replace_after_hash(columns, fact):
            result = digest(columns, fact)
            self.writer.fact_path.replace(self.root / 'preserved-original-fact.csv')
            self.writer.fact_path.write_bytes(b'externally replaced during output hash\n')
            return result

        with patch.object(image_module, 'image_fact_payload_digest', replace_after_hash):
            with self.assertRaisesRegex(RuntimeError, 'changed during output hash'):
                self.writer.write_capture(**self.arguments, on_output=lambda *row: receipts.append(row))
        self.assertEqual([row[0] for row in receipts], ['image_jpeg'])
        self.assertTrue(self.writer._fact_append_is_uncertain())
        with (self.root / 'preserved-original-fact.csv').open(encoding='utf-8-sig', newline='') as handle:
            row, = csv.DictReader(handle)
        self.assertEqual(row['spot_image_capture_id'], self.arguments['capture_id'])


if __name__ == '__main__':
    unittest.main()
