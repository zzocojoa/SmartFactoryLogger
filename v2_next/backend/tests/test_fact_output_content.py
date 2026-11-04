"""Independent R04 row-hash equivalence and bounded streaming scratch."""
import hashlib
import json
import tracemalloc
import unittest

from backend.FacilityData import fact_output_content as content


class FactOutputContentTests(unittest.TestCase):
    def test_digest_matches_canonical_json_with_ordered_columns_and_final_strings(self):
        columns = ('observation_key', 'instrument_info', 'temperature')
        for length in (0, 1, 4095, 4096, 4097, 8192, 8193):
            for character in ('x', 'é', '汉', '😀', '\x00', '"\\\n\r\t'):
                value = character * length
                row = {'temperature': '450.0', 'instrument_info': value, 'observation_key': 'svc:7',
                       'not_an_output_column': 'ignored'}
                expected = {'contract_version': 'SPOT_OBSERVATION_FACT_ROW_CONTENT_V1',
                            'columns': list(columns), 'values': [row[key] for key in columns]}
                encoded = json.dumps(expected, ensure_ascii=False, allow_nan=False,
                                     sort_keys=True, separators=(',', ':')).encode('utf-8')
                with self.subTest(length=length, character=character):
                    self.assertEqual(content.fact_output_payload_digest(columns, row), hashlib.sha256(encoded).digest())
        self.assertNotEqual(content.fact_output_payload_digest(columns, row),
                            content.fact_output_payload_digest(tuple(reversed(columns)), row))

    def test_digest_does_not_allocate_a_whole_escaped_output_copy(self):
        columns = ('observation_key', 'instrument_info')
        # Force a wide Unicode escaped string in every4096-character chunk.
        row = {'observation_key': 'svc:7', 'instrument_info': ('\x00' * 4095 + '😀') * 256}
        expected = json.dumps({'contract_version': 'SPOT_OBSERVATION_FACT_ROW_CONTENT_V1',
                               'columns': list(columns), 'values': [row[key] for key in columns]},
                              ensure_ascii=False, allow_nan=False, sort_keys=True,
                              separators=(',', ':')).encode('utf-8')
        digest = hashlib.sha256(expected).digest()
        del expected
        tracemalloc.start()
        try:
            actual = content.fact_output_payload_digest(columns, row)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(actual, digest)
        # Existing CSV reservation owns at least two32768-codepoint UCS4 buffers.
        self.assertLessEqual(peak, 2 * 32768 * 4, 'streaming digest retained an aggregate JSON body')

    def test_scratch_and_actual_csv_reservations_match_frozen_lean_vectors(self):
        import ast
        from pathlib import Path
        from backend.FacilityData import persistence_payload as payload
        from backend.FacilityData import spot_observation_fact as fact

        fixture = json.loads(Path(__file__).with_name('fact_output_digest_vectors.json').read_text(encoding='utf-8'))
        self.assertEqual(fixture['schema'], 'sfl-fact-output-digest-lean-vectors-v1')
        self.assertEqual(fixture['model'], 'FactOutputDigestScratch')

        def ast_hash(module, functions=None):
            tree = ast.parse(Path(module.__file__).read_text(encoding='utf-8-sig'))
            if functions is not None:
                nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in functions]
                self.assertEqual(len(nodes), len(functions))
                canonical = '\n'.join(ast.dump(node, include_attributes=False) for node in nodes)
            else:
                canonical = ast.dump(tree, include_attributes=False)
            return hashlib.sha256(canonical.encode()).hexdigest()

        self.assertEqual(ast_hash(content), fixture['source_ast_sha256'])
        self.assertEqual(ast_hash(payload, ['image_snapshot_encoding_workspace']), fixture['workspace_ast_sha256'])
        self.assertEqual(ast_hash(fact, ['_csv_output_reservation']), fixture['csv_reservation_ast_sha256'])
        self.assertEqual((payload._IMAGE_JSON_CHUNK_CHARACTERS, content._FACT_OUTPUT_CHUNK_CHARACTERS), (4096, 2048))
        self.assertEqual(len(fixture['scratch_vectors']), 32)
        self.assertEqual(len(fixture['csv_vectors']), 26)
        self.assertEqual(len(fixture['recipes']), 40)
        calls = 0
        for characters, width, expected in fixture['scratch_vectors']:
            with self.subTest(scratch=(characters, width)):
                self.assertEqual(content._fact_digest_scratch(characters, width), expected)
                calls += 1
        self.assertEqual(content.FACT_OUTPUT_DIGEST_SCRATCH_BYTES, 204828)
        model = {tuple(row[:-1]): row[-1] for row in fixture['csv_vectors']}
        self.assertEqual(len(model), 26)
        seen = set()
        columns = fact.SPOT_OBSERVATION_FACT_COLUMNS
        header = payload.csv_record_sizes(columns)
        for recipe in fixture['recipes']:
            row = {fixture['recipe_column']: chr(recipe['codepoint']) * recipe['characters']}
            profile = payload.csv_record_sizes(row.get(column, '') for column in columns)
            inputs = (profile[0], header[0], max(profile[0] * profile[2] + 2 * profile[1],
                                               header[0] * header[2] + 2 * header[1]), header[1])
            with self.subTest(csv=(recipe['characters'], recipe['codepoint'])):
                self.assertEqual(list(inputs), recipe['profile'])
                self.assertEqual(fact._csv_output_reservation(row), model[inputs])
                seen.add(inputs)
                calls += 1
        self.assertEqual(seen, set(model))
        self.assertEqual(calls, fixture['native_calls'])
        self.assertEqual(calls, 72)

    def test_unpaired_surrogate_is_not_replaced_or_silently_hashed(self):
        for value in ('\ud800', 'x' * 4095 + '\udfff'):
            with self.subTest(value=repr(value)), self.assertRaises(UnicodeEncodeError):
                content.fact_output_payload_digest(('value',), {'value': value})


if __name__ == '__main__':
    unittest.main()
