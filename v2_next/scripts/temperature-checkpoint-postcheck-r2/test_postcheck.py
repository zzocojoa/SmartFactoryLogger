"""Exercise the handoff from the actual shipped run to the fresh pair plan."""

from copy import deepcopy
from pathlib import PureWindowsPath
import unittest
from unittest.mock import patch

import postcheck as p


class NativeRunBinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readers = p.bound_readers('a' * 64)
        cls.plans = p.read_contracts(cls.readers)
        cls.shipped = cls.readers['shipped'].read_verified_json(
            cls.readers['shipped'].win_path(p.SHIPPED_ROOT / 'shipped-readback.json'),
            p.SHIPPED_RECEIPT_SHA,
        )

    def test_original_completed_run_checks_its_own_contract_and_admission(self):
        reader = self.readers['shipped']
        plan = self.plans['shipped']
        old = reader.read_verified_json(reader.win_path(reader.MANIFEST), reader.MANIFEST_SHA)
        self.assertEqual(
            reader.terminal_receipt(self.shipped, 'shipped', plan, reader.CONTRACT_SHA),
            [36202260],
        )
        reader.fixture_admission(plan, old)
        reader.controller_handoff(self.shipped, plan, old)
        reader.raw_handoff(self.shipped, plan, old)
        reader.complete_inventories(self.shipped, plan)

    def test_shipped_receipt_cannot_claim_the_fresh_contract(self):
        reader = self.readers['pair']
        with self.assertRaisesRegex(ValueError, 'terminal/collector binding differs'):
            reader.terminal_receipt(self.shipped, 'shipped', self.plans['pair'], reader.CONTRACT_SHA)

    def test_fresh_plan_change_beyond_paths_is_rejected(self):
        reader = self.readers['pair']
        changed = deepcopy(self.plans['pair'])
        changed['cases']['DrainTerminates']['workers'] += 1
        with patch.object(reader, 'read_verified_json', return_value=changed):
            with self.assertRaisesRegex(ValueError, 'differences exceed run and input paths'):
                p.read_contracts(self.readers)

    def test_reused_execution_directory_is_rejected(self):
        reader = self.readers['pair']
        changed = deepcopy(self.plans['pair'])
        changed['works']['pair'] = self.plans['shipped']['works']['pair']
        with patch.object(reader, 'read_verified_json', return_value=changed):
            with self.assertRaisesRegex(ValueError, 'reuses an earlier run directory'):
                p.read_contracts(self.readers)

    def test_failed_pair_is_rejected_before_raw_artifacts_are_revalidated(self):
        reader = self.readers['pair']
        failed = reader.read(reader.win_path(p.SHIPPED_ROOT / 'pair-disk-failure-readback.json'))
        original_read = reader.read_verified_json

        def read_with_failed_receipt(filename, digest):
            if PureWindowsPath(filename).name == 'pair-readback.json':
                return failed
            return original_read(filename, digest)

        with patch.object(reader, 'read_verified_json', side_effect=read_with_failed_receipt):
            with patch.object(p, 'bound_readers', return_value=self.readers):
                with patch.object(reader, 'qualified_overlay') as overlay:
                    with self.assertRaisesRegex(ValueError, 'terminal/collector binding differs'):
                        p.verify_native_inputs('b' * 64, 'a' * 64)
                    overlay.assert_not_called()


if __name__ == '__main__':
    unittest.main()
