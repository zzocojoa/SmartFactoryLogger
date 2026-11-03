import json
import random
import unittest

from backend.FacilityData.persistence_payload import (
    encode_image_snapshot_payload,
    image_snapshot_encoding_workspace,
    prepare_json_payload,
)


class ImageSnapshotEncodingTests(unittest.TestCase):
    def test_canonical_bytes_match_for_full_values_and_chunk_boundaries(self):
        atoms = [None, True, False, 0, -7, 1.25, -0.0, 1e100, '', 'a"\\\n', '한😀é\x00']
        rng = random.Random(747)

        def tree(depth):
            if not depth or rng.randrange(3) == 0:
                return rng.choice(atoms)
            if rng.randrange(2):
                return [tree(depth - 1) for _ in range(rng.randrange(5))]
            return {str(i): tree(depth - 1) for i in range(rng.randrange(5))}

        shared = ['same', {'nested': '한😀'}]
        values = atoms + [tree(4) for _ in range(200)]
        values += [{None: 'null key'}, {True: 1, False: 2}, {-2.5: 1, 1: 2}, [shared, shared], (1, 'two')]
        for count in (4095, 4096, 4097, 16383, 16384, 16385, 32769):
            for char in ('x', 'é', '한', '😀', '"', '\\', '\x00'):
                values.append({'key': char * count})
                values.append({char * count: 'value'})
        for index, value in enumerate(values):
            with self.subTest(case=index):
                expected = json.dumps(value, sort_keys=True, separators=(',', ':'),
                                      ensure_ascii=False, allow_nan=False).encode('utf-8')
                prepared, _, _, _ = prepare_json_payload(value, 128 * 1024 * 1024, text_copies=2)
                actual = encode_image_snapshot_payload(prepared)
                self.assertIsInstance(actual, bytes)
                self.assertEqual(actual, expected)
                self.assertEqual(json.loads(actual), json.loads(expected))
                self.assertEqual(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                            ensure_ascii=False, allow_nan=False).encode('utf-8'), expected)

    def test_invalid_inputs_preserve_json_failure_classes(self):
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
                        encode_image_snapshot_payload(value)
                else:
                    self.fail('invalid fixture unexpectedly encoded')

    def test_workspace_rejects_invalid_dimensions(self):
        for dimensions in ((-1, 1, 1), (1, -1, 1), (1, 1, 0)):
            with self.subTest(dimensions=dimensions), self.assertRaises(ValueError):
                image_snapshot_encoding_workspace(*dimensions)

    def test_workspace_matches_lean_arbitrary_precision_vectors(self):
        # ImageSnapshotEncodingBudget's evaluated vectors; arithmetic only,
        # including dimensions larger than an actual128MiB admission can accept.
        vectors = [
            (4097,4095,1,28669), (4098,4096,1,28676), (4099,4097,1,28681),
            (4097,4095,2,49144), (4098,4096,2,49156), (4099,4097,2,49164),
            (4097,4095,4,90094), (4098,4096,4,90116), (4099,4097,4,90130),
            (24572,4095,1,69619), (24578,4096,1,69636), (24584,4097,1,69645),
            (0,0,1,0), (1,0,1,2), (0,1,1,5), (2,2,1,14), (17,7,2,104), (31,7,4,202),
            (16385,16383,1,90111), (16386,16384,1,90116), (16387,16385,1,90121),
            (16385,16383,2,147452), (16386,16384,2,147460), (16387,16385,2,147468),
            (16385,16383,4,262134), (16386,16384,4,262148), (16387,16385,4,262162),
            (98300,16383,1,196600), (98306,16384,1,196612), (98312,16385,1,196624),
            (294914,49152,1,589828), (0,1048576,4,8388608), (1048579,1048576,4,8388608),
            (52428802,52428802,1,104939530), (52428802,52428802,4,419430416),
            (4294967296,4294967296,4,34359738368),
            (18446744073709551617,18446744073709551617,4,147573952589676412936),
        ]
        self.assertEqual(len(vectors), 37)
        for byte_bound, characters, width, expected in vectors:
            with self.subTest(dimensions=(byte_bound, characters, width)):
                self.assertEqual(image_snapshot_encoding_workspace(byte_bound, characters, width), expected)
