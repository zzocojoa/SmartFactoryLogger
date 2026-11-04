"""R04 source identity is the decoded immutable event, separate from output."""
import hashlib
import json
import random
import tracemalloc
import unittest

from backend.FacilityData import fact_source_content as source
from backend.FacilityData.persistence_payload import encode_json_payload


class FactSourceContentTests(unittest.TestCase):
    def assertCanonical(self, value):
        expected = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                              separators=(',', ':')).encode('utf-8')
        self.assertEqual(source.fact_source_payload_digest(value), hashlib.sha256(expected).digest())

    def test_decoded_event_matches_independent_canonical_json_for_full_fields(self):
        atoms = [None, True, False, 0, -7, 1.25, -0.0, 1e100, '', '한😀é\x00', '"\\\n']
        rng = random.Random(8304)

        def tree(depth):
            if not depth or rng.randrange(3) == 0:
                return rng.choice(atoms)
            if rng.randrange(2):
                return [tree(depth - 1) for _ in range(rng.randrange(5))]
            return {str(i): tree(depth - 1) for i in range(rng.randrange(5))}

        values = atoms + [tree(5) for _ in range(200)]
        for length in (2047, 2048, 2049, 4095, 4096, 4097, 8193):
            for character in ('x', 'é', '한', '😀', '\x00', '"\\\n\r\t'):
                values.append({'instrument_info': character * length, 'unknown_future_field': {'v': 1}})
                values.append({character * length: 'value'})
        for index, value in enumerate(values):
            with self.subTest(case=index):
                self.assertCanonical(value)
        self.assertEqual(source.fact_source_payload_digest({'b': 2, 'a': 1}),
                         source.fact_source_payload_digest({'a': 1, 'b': 2}))
        self.assertNotEqual(source.fact_source_payload_digest({'a': 1}),
                            source.fact_source_payload_digest({'a': 1, 'extra': None}))

    def test_original_admission_encoding_keeps_scalar_keys_and_duplicate_key_semantics(self):
        # The queue's unchanged encoding accepts mixed scalar keys and tuples.
        # Hash the exact decoded event seen by the owner, after JSON's key and
        # array normalization, rather than sorting or changing raw admissions.
        raw = {'observation': 's:1', 'payload': {None: 1, 'null': 2, 1: 'first', '1': 'last'},
               'tuple': (1, 'two', {'z': False, 'a': True})}
        before = encode_json_payload(raw)
        decoded = json.loads(before)
        self.assertEqual(decoded['payload'], {'null': 2, '1': 'last'})
        self.assertIsInstance(decoded['tuple'], list)
        self.assertCanonical(decoded)
        self.assertEqual(encode_json_payload(raw), before)
        self.assertEqual(decoded, json.loads(before))

    def test_source_hash_streams_large_escaped_text_inside_existing_scratch_bound(self):
        value = {'observation_key': 'svc:7', 'instrument_info': ('\x00' * 4095 + '😀') * 256}
        expected = hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                             sort_keys=True, separators=(',', ':')).encode('utf-8')).digest()
        tracemalloc.start()
        try:
            actual = source.fact_source_payload_digest(value)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(actual, expected)
        self.assertLessEqual(peak, 262144, 'source identity allocated an aggregate JSON copy')

    def test_invalid_values_preserve_canonical_encoder_error_classes(self):
        cyclic = []
        cyclic.append(cyclic)
        for value in (b'bytes', {1, 2}, object(), float('nan'), float('inf'), '\ud800',
                      {('invalid',): 1}, {'mixed': 1, None: 2}, cyclic):
            with self.subTest(kind=type(value).__name__):
                try:
                    json.dumps(value, sort_keys=True, separators=(',', ':'),
                               ensure_ascii=False, allow_nan=False).encode('utf-8')
                except (TypeError, ValueError) as expected:
                    with self.assertRaises(type(expected)):
                        source.fact_source_payload_digest(value)
                else:
                    self.fail('invalid fixture unexpectedly encoded')


if __name__ == '__main__':
    unittest.main()
