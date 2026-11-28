"""Native correspondence with the frozen pure current-state Lean model."""
import ast
from collections import Counter
import hashlib
from itertools import repeat
import json
from pathlib import Path
import unittest

from backend.FacilityData import persistence_outcomes as outcomes


class PersistenceOutcomesTests(unittest.TestCase):
    def test_current_state_helpers_match_frozen_lean_vectors(self):
        fixture = json.loads(Path(__file__).with_name('required_sink_current_states_vectors.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['schema'], 'sfl-required-sink-current-states-lean-vectors-v1')
        self.assertEqual(fixture['model'], 'RequiredSinkCurrentStates')
        source = Path(outcomes.__file__).read_text(encoding='utf-8-sig')
        tree = ast.dump(ast.parse(source), include_attributes=False)
        self.assertEqual(hashlib.sha256(tree.encode('utf-8')).hexdigest(), fixture['source_ast_sha256'],
                         'The pure helper changed; recheck model/source correspondence before replacing vectors')
        self.assertEqual(list(outcomes.CURRENT_OUTPUT_STATES), fixture['count_order'])
        seen = Counter()
        vectors = fixture['vectors']
        self.assertEqual(len(vectors), 777)
        self.assertEqual(len(set(vectors)), 777)
        for index, vector in enumerate(vectors):
            with self.subTest(vector=index):
                kind, *parts = vector.split('|')
                seen[kind] += 1
                if kind == 'CLASSIFY':
                    u, d, r, expected = parts
                    self.assertEqual(outcomes.pending_output_state(
                        uncertain=bool(int(u)), data_written=bool(int(d)), recovery_pending=bool(int(r))), expected)
                    continue
                committed, failed = map(int, parts[:2])
                if kind == 'COUNT_REPEAT':
                    pending = repeat(parts[2], int(parts[3]))
                else:
                    self.assertEqual(kind, 'COUNT')
                    pending = iter(parts[2].split(',') if parts[2] else ())
                expected = dict(zip(fixture['count_order'], map(int, parts[-1].split(','))))
                self.assertEqual(outcomes.build_sink_state_counts(committed, failed, pending), expected)
                self.assertEqual(list(pending), [], 'A finite one-pass iterator must be consumed exactly once')
        self.assertEqual(seen, {'CLASSIFY': 8, 'COUNT': 765, 'COUNT_REPEAT': 4})


if __name__ == '__main__':
    unittest.main()
